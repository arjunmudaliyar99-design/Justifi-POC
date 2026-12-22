"""Answer any Indian legal question from real sources.

search trusted sites (AI) -> save the judgments (code) -> pick passages (code) -> write (AI) -> check every quote (code)
"""
import json
import logging
import math
import os
import re
import threading
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from urllib.parse import urlparse

import anthropic
import httpx
from rapidfuzz import fuzz
from pydantic import BaseModel, ValidationError

from . import answers, backup, lawchanges, library, scraper, statutes, websearch

log = logging.getLogger(__name__)
MODEL = os.getenv("JUSTIFI_ANSWER_MODEL") or os.getenv("JUSTIFI_MODEL", "claude-haiku-5-5")
EFFORT = os.getenv("JUSTIFI_EFFORT", "high")
client = anthropic.Anthropic()

JUDGMENTS = ["indiankanoon.org"]
OFFICIAL_AND_NEWS = ["sci.gov.in", "indiacode.nic.in", "ibbi.gov.in", "livelaw.in", "scconline.com", "verdictum.in",
                     "latestlaws.com", "barandbench.com"]
MAX_NEW = 12         # judgments fetched per question
MAX_PASSAGES = 45
PER_DOC = 7
PASSAGE_CHARS = 1800


# ---------- 1. Find sources ----------
FIND_PROMPT = """Today is {today}. Find the sources an Indian advocate needs to answer this question:

<question>
{question}
</question>

Search for: the controlling Supreme Court judgments, the relevant High Court judgments (of the State concerned, if any),
the statutory sections, the State rules, prescribed rates and time limits that apply, and any recent judgment or amendment that changes the position. Use a different query for each legal point.
Then list the most useful results, best first, at most 8, one per line, exactly like this:
PICK | <url copied from the results> | <case name as "A v. B", or the section and Act> | <the point it decides>
Then check whether any Act or section involved has been repealed, replaced, amended or newly brought into force, and as of when.
Search for this specifically. For each change the results clearly state, add one line:
LAW | <url copied from the results> | <old law, what replaced or changed it, and the date in force, in under 40 words>
Only use pages from the search results. Prefer the judgment itself over an article about it."""


def is_primary(url: str) -> bool:
    """Courts, statutes and judgment databases are saved and quoted. News sites are only linked."""
    try:
        scraper._check_url(url)
        return True
    except ValueError:
        return False


def parse_picks(text: str, hits: list[dict]) -> list[dict]:
    found = {h["url"]: h for h in hits}
    out = []
    for line in text.splitlines():
        parts = [p.strip().strip("<>") for p in line.split("|")]
        if len(parts) >= 4 and parts[0].endswith("PICK") and parts[1] in found:
            out.append({"url": parts[1], "name": parts[2], "why": parts[3], "title": found[parts[1]]["title"]})
    return out


def parse_law(text: str, hits: list[dict]) -> list[dict]:
    found = {h["url"]: h["title"] for h in hits}
    rows = [[p.strip().strip("<>") for p in line.split("|", 2)] for line in text.splitlines()]
    return [{"url": p[1], "title": found[p[1]], "text": p[2]} for p in rows
            if len(p) == 3 and p[0].endswith("LAW") and p[1] in found and p[2]]


def discover(question: str) -> tuple[list[dict], list[dict]]:
    """(sources to read, recent changes in the law reported by the results)"""
    prompt = FIND_PROMPT.format(today=date.today().isoformat(), question=question)
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(websearch.run, prompt, d, 6) for d in (JUDGMENTS, OFFICIAL_AND_NEWS)]
        found = [j.result() for j in jobs]
    lists = [parse_picks(text, hits) for hits, text in found]
    law = [x for hits, text in found for x in parse_law(text, hits)]
    return [p for pair in zip(*(li + [None] * (8 - len(li)) for li in lists)) for p in pair if p], law


FILL_PROMPT = """Find the original text of the sources below on indiankanoon.org, for this question:

<question>
{question}
</question>
{cases}
1. Each case listed above: search its name and find the judgment itself.
2. The leading Supreme Court judgment on each legal point, if it is not listed.
3. The page with the text of each statutory section the question turns on, above all the sections that fix the offence, the
   punishment, the penalty, the amount or the time limit (search "Section <n> in <Act>").
Then list what you found, at most 8, one per line, exactly like this:
PICK | <url copied from the results> | <case name as "A v. B", or the section and Act> | <the point it decides>
Only use pages from the search results."""


def fill_gaps(question: str, picks: list[dict]) -> list[dict]:
    """Second look: judgments known only from a news article, leading cases missed, and the sections themselves."""
    names = {p["name"] for p in picks
             if not is_primary(p["url"]) and len(library.party_words(p["name"])) == 2 and not library.find_case(p["name"])}
    cases = "\nCases reported by news sites:\n" + "\n".join(f"- {n}" for n in sorted(names)) + "\n" if names else ""
    try:
        hits, text = websearch.run(FILL_PROMPT.format(question=question, cases=cases), JUDGMENTS, 6)
    except (ValueError, anthropic.APIError) as e:
        log.warning("Second search failed: %s", e)
        return []
    return parse_picks(text, hits)


# ---------- 2. Save them ----------
def pdf_title(url: str, name: str, text: str) -> str:
    """Court PDFs carry no title: read the parties from the first page, else use the search's case name
    if the judgment itself names those parties, else a plain label."""
    head = " ".join(text[:3000].split())
    m = (re.search(r"PETITIONER:\s*(.{3,150}?)\s*RESPONDENT:\s*(.{3,150}?)\s*DATE OF JUDGMENT", head)
         or re.search(r"(?:OF (?:19|20)\d{2}[)\]]*|(?:ORIGINAL|APPELLATE) JURISDICTION)\s+((?:(?!OF (?:19|20)\d{2}).){3,150}?)(?:\s+[.…]+\s*|\s+)(?:APPELLANT|PETITIONER)\W*S?\W*"
                      r"\s*(?:VERSUS|VS\.?|V\.)\s+(.{3,150}?)(?:\s+[.…]+\s*|\s+)RESPONDENT", head, re.I))
    if m:
        return f"{m.group(1).strip()} v. {m.group(2).strip()}"
    name = re.split(r"\s*[\[(,]\s*(?:19|20)\d{2}|\s+(?:19|20)\d{2}\s", name)[0].strip(" ,")
    if len(library.party_words(name)) == 2 and library.same_parties(name, text[:15000]):
        return name
    file = url.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    m = re.search(r"\d{2}-[A-Z][a-z]{2}-\d{4}", file)
    return f"Supreme Court judgment, {m.group(0)}" if m and "sci.gov.in" in url else file


def gather(picks: list[dict]) -> list[str]:
    """Import the picked judgments; return the links now in the library."""
    wanted = {}
    for p in picks:
        if is_primary(p["url"]):
            m = re.match(r"https://indiankanoon\.org/doc(?:fragment)?/(\d+)", p["url"])
            wanted.setdefault(f"{scraper.IK}/doc/{m.group(1)}/" if m else p["url"], p)

    def one(item):
        url, p = item
        try:
            if library.has_url(url):
                return url
            if library.was_removed(url) or not scraper.allowed(url):
                return None
            d = scraper.fetch(url, retry=False)
            if len(d["text"].strip()) < 200:
                return None
            title = d["title"]
            if url.lower().endswith(".pdf"):
                title = pdf_title(url, p["name"], d["text"])
            library.add(title, d["court"] or ("Supreme Court of India" if "sci.gov.in" in url else ""), d["year"], "",
                        d["text"], url=url, blocks=d.get("blocks"))
            return url
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Could not import %s: %s", url, e)
            return None

    with ThreadPoolExecutor(4) as pool:
        return [u for u in pool.map(one, list(wanted.items())[:MAX_NEW]) if u]


# ---------- 3. Pick passages ----------
STOP = set("the of and to in a is that for by on with as be was it or an this which are not under at from has have been any such "
           "what who when how can does do court section act".split())


def _terms(text: str) -> list[str]:
    return [w[:-1] if len(w) > 4 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP]


def retrieve(query: str, docs: list[dict], must: list[str] = ()) -> list[dict]:
    """Best passages by BM25. Every document in `must` (just found for this question) gets at least two."""
    rows = [(d, p, Counter(_terms(p["text"]))) for d in docs for p in d["paragraphs"]]
    if not rows:
        return []
    df = Counter(t for _, _, c in rows for t in c)
    avg = sum(sum(c.values()) for _, _, c in rows) / len(rows) or 1
    q = set(_terms(query))

    def score(c):
        n = sum(c.values())
        return sum(math.log(1 + (len(rows) - df[t] + .5) / (df[t] + .5)) * c[t] * 2.2 / (c[t] + 1.2 * (.25 + .75 * n / avg))
                   for t in q if t in c)

    ranked = sorted(((score(c), i) for i, (_, _, c) in enumerate(rows)), reverse=True)
    chosen, per_doc = [], Counter()
    for floor in (True, False):
        for s, i in ranked:
            url = rows[i][0].get("url") or rows[i][0]["title"]
            limit = 2 if floor else PER_DOC
            if s <= 0 or i in chosen or per_doc[url] >= limit or (floor and url not in must) or len(chosen) >= MAX_PASSAGES:
                continue
            chosen.append(i)
            per_doc[url] += 1
    chosen.sort(key=lambda i: -next(s for s, j in ranked if j == i))
    out = []
    for k, i in enumerate(chosen, 1):
        d, p, _ = rows[i]
        url = d.get("url", "")
        out.append({"id": f"P{k}", "doc": d["title"], "court": d.get("court", ""), "n": p["n"],
                    "url": f"{url}#{p['anchor']}" if url and p.get("anchor") else url, "text": p["text"][:PASSAGE_CHARS]})
    return out


# ---------- 4. Write ----------
class Point(BaseModel):
    text: str
    sources: list[str]


class Authority(BaseModel):
    passage: str
    proposition: str
    quote: str


class Draft(BaseModel):
    short_answer: str
    law: list[Point]
    authorities: list[Authority]
    application: list[Point]
    risks: list[Point]
    next_steps: list[str]
    plain_summary: list[str]
    gaps: list[str]


WRITE_PROMPT = """You are a senior Indian legal researcher writing for a practising advocate. Today is {today}.
Answer the question using the numbered passages below, which come from real judgments and statutes.

<question>
{question}
</question>

<passages>
{passages}
</passages>

<replaced_sections>
{laws}
</replaced_sections>

Rules:
- Name a case only if it appears in the passages, either as the source or because a passage discusses it.
- Put the passage ids (e.g. "P3") that support each point in `sources`. If no passage supports a point that is needed,
  such as the wording of a well-known section, leave `sources` empty: it will be shown as needing confirmation.
- quote: copy one or two sentences exactly from that passage, character for character. No ellipsis, no edits. "" if none fits.
- Cite each authority for what it actually decides. Say so if a passage only records a party's argument, or if the case
  was on a different statute or on different facts. Leave out authorities that do not help.
- Use the law in force on the dates in the question. Where a section was replaced, lead with the current one.
  Reported changes come from legal news or official sites: apply them, give the date, and say the advocate should confirm the text.
- Punishments, penalty amounts, interest rates and time limits: state the figure only if a passage or the lists above give it for
  that very section. Otherwise say that the section's text must be checked, and list it in gaps. Never merge two sections' punishments.
- Answer every part of the question, and take a clear view on the likely outcome.

Fields:
- short_answer: 2 to 4 sentences that answer the question directly.
- law: the governing sections and tests, one point each.
- authorities: 3 to 8, strongest first, preferring the Supreme Court and the High Court concerned.
- application: the reasoning on these facts, step by step.
- risks: the best arguments for the other side and what would change the outcome.
- next_steps: concrete actions, with the forum and any deadline.
- plain_summary: 3 to 5 short lines a client with no legal training can follow.
- gaps: what the passages did not settle, so the advocate knows what to check.
Do not write passage ids inside the text. No filler, no marketing, no offers to find an advocate."""


class WriteFailed(ValueError):
    pass


def write_prompt(question: str, passages: list[dict], recent: list[dict] = ()) -> str:
    shown = "\n\n".join(f"[{p['id']}] {p['doc']}{' (' + p['court'] + ')' if p['court'] else ''}\n{p['text']}" for p in passages)
    laws = "\n".join(f"{r['old']} -> {r['new']} from {r['from']}" for r in statutes.table())
    if recent:
        laws += "\n\nReported for this question by the sites searched:\n" + "\n".join(x["text"] for x in recent)
    laws += "\n\nReported recently, not yet confirmed (say so if you rely on one):\n" + "\n".join(
        f"{r['old']} -> {r['new']} from {r['from']}" for r in lawchanges.listing()["found"])
    return WRITE_PROMPT.format(today=date.today().isoformat(), question=question, passages=shown, laws=laws)


def write(question: str, passages: list[dict], recent: list[dict] = ()) -> Draft:
    try:
        with client.messages.stream(
                model=MODEL, max_tokens=48000, output_config={"effort": EFFORT}, output_format=Draft,
                messages=[{"role": "user", "content": write_prompt(question, passages, recent)}]) as stream:
            r = stream.get_final_message()
    except ValidationError as e:
        raise WriteFailed("The answer came back incomplete. Please try again.") from e
    if r.stop_reason != "end_turn" or r.parsed_output is None:
        raise WriteFailed(f"The answer could not be completed ({r.stop_reason}). Please try again.")
    return r.parsed_output


# ---------- 5. Check ----------
def in_sources(name: str, passages: list[dict]) -> bool:
    """One passage names both parties. Abbreviations ("CBI", "V.P.") and names the site cut short ("Andhra ...") still count."""
    sides = [[w for w in side if len(w) > 3] or side for side in library.party_words(name)]
    for p in passages:
        words = set(library._words(p["doc"] + " " + p["text"]))
        initials = "".join(w[0] for w in library._words(p["doc"]) if w not in ("of", "and", "the"))
        hit = [[w in words or any(fuzz.ratio(w, x) >= 88 for x in words) for w in side] for side in sides]
        if all(sum(h) * 2 >= len(h) if len(h) > 2 else all(h) or "".join(side) in initials for h, side in zip(hit, sides)):
            return True
    return False


CASE = re.compile(r"((?:[A-Z][\w.&'()-]*\s+(?:of\s+|and\s+|the\s+)?){1,7})v(?:s)?\.?\s+((?:(?:of|and|the)\s+)?(?:[A-Z][\w.&'()-]*(?:\s+(?:of|and|the)(?=\s+[A-Z]))?\s?){1,7})")


def _flat(s: str) -> str:
    s = s.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "–": "-", "—": "-"}))
    return " ".join(s.split()).lower()


def assemble(d: Draft, passages: list[dict]) -> dict:
    """Turn the draft into the final answer. Anything that can't be traced to a passage is removed or marked."""
    by_id = {p["id"]: p for p in passages}

    def ref(p):
        return {"doc": p["doc"], "court": p["court"], "para": p["n"], "url": p["url"]}

    def points(items):
        out = []
        for x in items:
            refs = {(by_id[s]["doc"], by_id[s]["url"]): ref(by_id[s]) for s in x.sources if s in by_id}
            out.append({"text": x.text, "sources": list(refs.values())})
        return out

    auths = []
    for a in d.authorities:
        p = by_id.get(a.passage)
        if p:
            q = a.quote.strip().strip('"“”')
            auths.append(ref(p) | {"proposition": a.proposition, "quote": q if q and _flat(q) in _flat(p["text"]) else ""})

    prose = "\n".join([d.short_answer, *(x.text for x in d.law + d.application + d.risks), *(a["proposition"] for a in auths),
                       *d.next_steps, *d.plain_summary])
    seen, warnings = set(), []
    for m in CASE.finditer(prose):
        name = " ".join(m.group(0).split()).strip(" .,;")
        name = re.sub(r"^(?:(?:See|In|Under|Following|Per|The|And|But|While|As)\s+)+", "", name)
        words = [w for side in library.party_words(name) for w in side]
        if name in seen or not words:
            continue
        seen.add(name)
        if not in_sources(name, passages):
            warnings.append(f"{name} is mentioned but is not in the sources found. Check it before relying on it.")
    return {"short_answer": d.short_answer, "law": points(d.law), "authorities": auths, "application": points(d.application),
            "risks": points(d.risks), "next_steps": d.next_steps, "plain_summary": d.plain_summary, "gaps": d.gaps,
            "warnings": warnings}


# ---------- Run ----------
def answer(question: str, progress=lambda stage: None) -> dict:
    try:
        return full_answer(question, progress)
    except anthropic.APIError:
        if not backup.enabled():
            raise
        log.warning("Claude API unavailable: using the backup models")
        return draft_answer(question, progress)


DRAFT_RULES = """

Extra rules, because no web search was done and the passages may miss leading cases or whole sections:
- Never say that the law has no provision, that a court has no power, or that something is barred, only because the passages do not
  mention it. Say "the saved sources do not settle this" in short_answer, and list what to look up in gaps.
- If the saved sources do not settle a part of the question, short_answer must say so before anything else.
- Say "cannot", "exclusive" or "mandatory" only where a passage says so on that exact point."""


def draft_answer(question: str, progress=lambda stage: None) -> dict:
    """No web search: a free model writes from the sources already saved. Marked as a draft."""
    passages = retrieve(question, library.documents())
    if not passages:
        raise WriteFailed("Nothing in the source library matches this question. Try rewording it.")
    progress("write")
    draft, model = backup.write(write_prompt(question, passages) + DRAFT_RULES, Draft)
    return assemble(draft, passages) | {"question": question, "model": model, "draft": True, "law_changes": [], "further_reading": [],
                                        "judgments_read": len({p["doc"] for p in passages})}


def full_answer(question: str, progress=lambda stage: None) -> dict:
    progress("search")
    picks, recent = discover(question)
    picks = fill_gaps(question, picks) + picks
    progress("read")
    urls = gather(picks)
    passages = retrieve(question + " " + " ".join(p["why"] for p in picks), library.documents(), must=urls)
    if not passages:
        raise WriteFailed("No usable sources were found for this question. Try rewording it.")
    progress("write")
    result = assemble(write(question, passages, recent), passages)
    reading = [{"title": p["title"], "url": p["url"]} for p in picks if not is_primary(p["url"])]
    return result | {"question": question, "model": MODEL, "judgments_read": len({p["doc"] for p in passages}),
                     "law_changes": recent, "further_reading": reading[:6]}


def passages_only(question: str) -> list[dict]:
    """The closest saved passages, without AI: used when an answer can't be written."""
    seen, out = Counter(), []
    for p in retrieve(question, library.documents()):
        seen[p["doc"]] += 1
        if seen[p["doc"]] <= 2:
            out.append(p)
    return out[:8]


_jobs: dict[str, dict] = {}


def start(question: str) -> str:
    job_id = uuid.uuid4().hex
    job = _jobs[job_id] = {"status": "running", "stage": "search"}
    for old in list(_jobs)[:-50]:
        del _jobs[old]

    def work():
        try:
            result = answer(question, lambda s: job.update(stage=s))
            try:
                answers.save(result)
            except OSError:  # still show the answer if it could not be saved
                log.exception("Could not save the answer")
            job.update(result=result, status="done")
        except Exception as e:
            log.exception("Research failed")
            job.update(status="failed", error=explain(e))

    threading.Thread(target=work, daemon=True).start()
    return job_id


def job(job_id: str) -> dict | None:
    return _jobs.get(job_id)


def explain(e: Exception) -> str:
    """A short message for the page; the full error is in the log."""
    if isinstance(e, anthropic.AuthenticationError):
        return "The Claude API key was rejected. Check ANTHROPIC_API_KEY in .env."
    if isinstance(e, anthropic.RateLimitError):
        return "Rate limited by the Claude API. Wait a minute and retry."
    if isinstance(e, anthropic.APIStatusError) and "credit balance" in e.message:
        return "The Claude API account is out of credit. Add credit at platform.claude.com, then try again."
    if isinstance(e, anthropic.APIStatusError):
        return f"Claude API error {e.status_code}: {e.message}"
    if isinstance(e, anthropic.APIConnectionError):
        return "Could not reach the Claude API. Check the internet connection."
    if isinstance(e, httpx.HTTPStatusError):
        return f"{e.request.url.host} refused the request ({e.response.status_code})."
    if isinstance(e, httpx.HTTPError):
        return "Could not reach the source site."
    if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError):
        return str(e)
    return "Something went wrong. Please try again."
