"""Find the judgments and sections for a question in Indian Kanoon, Vaquill and the saved library. No web search."""
import logging
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

import anthropic
import httpx
from pydantic import BaseModel

from . import kanoon, library, vaquill

log = logging.getLogger(__name__)
MODEL = os.getenv("JUSTIFI_ANSWER_MODEL") or os.getenv("JUSTIFI_MODEL", "claude-haiku-5-5")
client = anthropic.Anthropic()
MAX_JUDGMENTS = 12
IK = "https://indiankanoon.org/doc/{}/"
HighCourt = Literal["", "allahabad", "andhra", "bombay", "chattisgarh", "chennai", "delhi", "gauhati", "gujarat", "himachal_pradesh", "jammu",
                    "jharkhand", "karnataka", "kerala", "kolkata", "madhyapradesh", "orissa", "patna", "punjab", "rajasthan", "telangana",
                    "uttaranchal"]


class Plan(BaseModel):
    searches: list[str]
    sections: list[str]
    cases: list[str]
    plain: str
    high_court: HighCourt = ""


PROMPT = """You plan legal research for an Indian advocate. Do not answer the question. Say what to look up in a judgment database.

<question>
{question}
</question>

- searches: 4 keyword searches, 3 to 7 words each, in the words a judge would use. Each one covers a different part of the question,
  including the other side's best argument. Put an exact legal phrase in double quotes only when judges always use it.
- sections: up to 5 provisions that decide the question, written like "section 24 Maharashtra Rent Control Act". Give the law in force
  now and, if the facts fall under an older law, that one too.
- cases: up to 6 leading judgments on these points, Supreme Court first, written like "Arnesh Kumar v. State of Bihar".
  They will be looked up, so include only ones you are confident exist.
- plain: the legal question in one sentence.
- high_court: the High Court for the State in the question, or "" if no State is given or it does not matter.
Leave out the names, addresses and other private details of the people in the question. The searches go to outside services."""


def plan(question: str) -> Plan:
    r = client.messages.parse(model=MODEL, max_tokens=8000, output_config={"effort": "low"}, output_format=Plan,
                              messages=[{"role": "user", "content": PROMPT.format(question=question)}])
    if r.parsed_output is None:
        raise ValueError("The question could not be read. Please reword it and try again.")
    return r.parsed_output


def _names(name: str) -> str:
    return " ".join(w for side in library.party_words(name) for w in side)


def _same(name: str, year: str, h: dict) -> bool:
    return library.same_parties(name, h["title"]) and (not year or not h["date"] or h["date"][:4] == year)


def _section_hit(section: str, hits: list[dict]) -> dict | None:
    n = re.search(r"\b\d+[A-Z]*\b", section)
    return next((h for h in hits if not n or re.search(rf"\b{n.group(0)}\b", h["title"])), None)


def find(p: Plan) -> dict:
    """{urls: library links to use, passages: extra Vaquill passages, notes: what could not be searched}."""
    notes, failed = [], set()
    if not kanoon.enabled():
        notes.append("Indian Kanoon was not searched, because its key is not set.")
    if not vaquill.enabled():
        notes.append("Vaquill was not searched, because its key is not set.")

    def ask(job):
        name, module, query = job
        if not module.enabled():
            return []
        try:
            return module.search(query)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.warning("%s search failed: %s", name, type(e).__name__)
            failed.add(name)
            return []

    k = lambda q: ("Indian Kanoon", kanoon, q)  # noqa: E731
    searches, sections, cases = p.searches[:4], p.sections[:5], [c for c in p.cases[:6] if _names(c)]
    courts = f"supremecourt,{p.high_court}" if p.high_court else "judgments"
    jobs = [k(f"{s} doctypes: {courts}") for s in searches] + [k(f"{s} doctypes: laws") for s in sections] \
        + [k(f"title: {_names(c)}") for c in cases]
    have = {d.get("url") for d in library.documents()}
    pool, reading = ThreadPoolExecutor(12), {}

    def read(tid):
        try:
            return kanoon.document(tid)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Could not read document %s: %s", tid, type(e).__name__)

    def choose():
        """The best documents so far; any we do not have yet start loading at once."""
        order = list(acts) + sorted((t for t in score if t not in acts), key=lambda t: -score[t])[:MAX_JUDGMENTS]
        order = [t for t in order if not library.was_removed(IK.format(t))]
        for t in order:
            if IK.format(t) not in have and t not in reading:
                reading[t] = pool.submit(read, t)
        return order

    with pool:
        second = pool.submit(ask, ("Vaquill", vaquill, p.plain))
        got = list(pool.map(ask, jobs))
        a, b = len(searches), len(searches) + len(sections)
        score, info = {}, {}

        def add(h, points):
            info[h["tid"]] = h
            score[h["tid"]] = score.get(h["tid"], 0) + points

        for hits in got[:a]:
            for rank, h in enumerate(hits):
                add(h, 1 / (rank + 3) + math.log1p(h["cited_by"]) / 60)
        for name, hits in zip(cases, got[b:]):
            best = max((h for h in hits if _same(name, "", h)), key=lambda h: h["cited_by"], default=None)
            if best:
                add(best, 1)
        acts = {h["tid"]: h for s, hits in zip(sections, got[a:b]) if (h := _section_hit(s, hits))}
        choose()

        extra = [v for v in second.result() if v["text"] and v["title"]]
        new = [v for v in extra if not any(_same(v["title"], v["date"][:4], h) for h in info.values())][:4]
        for v, hits in zip(new, pool.map(ask, [k(f"title: {_names(v['title'])}") for v in new])):
            match = next((h for h in hits if _same(v["title"], v["date"][:4], h)), None)
            if match:
                add(match, .5)
        order = choose()
        fresh = [(t, d) for t in order if t in reading and (d := reading[t].result())]
    added = library.add_many([{"title": d["title"], "court": d["court"], "year": d["year"], "text": d["text"],
                               "blocks": d["blocks"], "url": IK.format(t)} for t, d in fresh])
    urls = [IK.format(t) for t in order if IK.format(t) in have | added]
    used = [info[t] for t in order if t in info and IK.format(t) in urls]
    passages = [{"doc": v["title"], "court": v["court"], "n": "", "url": v["url"], "text": v["text"]}
                for v in extra if not any(_same(v["title"], v["date"][:4], h) for h in used)][:4]
    notes += [f"{n} could not be searched completely for this answer." for n in sorted(failed)]
    return {"urls": urls, "passages": passages, "notes": notes}
