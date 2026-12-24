"""Verification pipeline: extract claims (AI) -> check them (code) -> rewrite (AI, verified facts only)."""
import logging
import os
from datetime import date
from typing import Literal

import anthropic
import httpx
from pydantic import BaseModel

from . import autoimport, library, statutes

log = logging.getLogger(__name__)

MODEL = os.getenv("JUSTIFI_MODEL", "claude-haiku-5-5")
EFFORT = os.getenv("JUSTIFI_EFFORT", "high")
client = anthropic.Anthropic()


# ---------- Step 1: extraction ----------
class StatuteRef(BaseModel):
    act: str
    section: str
    quoted_as: str


class CaseRef(BaseModel):
    name: str
    citation: str
    proposition: str


class QuoteRef(BaseModel):
    text: str
    attributed_to: str


class Extraction(BaseModel):
    question: str
    event_date: str  # YYYY-MM-DD of the key facts, or "" if not stated
    statutes: list[StatuteRef]
    cases: list[CaseRef]
    quotes: list[QuoteRef]
    non_research_text: list[str]  # marketing / product prompts that don't belong in legal research


EXTRACT_PROMPT = """You audit Indian legal research answers. From the answer below, list EVERY:
- statutory reference (act + section exactly as written, e.g. act "IPC", section "420"),
- case cited (name, citation as written or "", the proposition it is cited for),
- passage presented as a direct quotation from a judgment or statute (exact text, and who it is attributed to),
- sentence that is a product or marketing prompt rather than legal analysis.
Also state the legal question in one line and the date of the key facts if the answer states one (YYYY-MM-DD, else "").
Copy text exactly; do not correct anything.

<answer>
{answer}
</answer>"""


def extract(answer: str) -> Extraction:
    r = client.messages.parse(
        model=MODEL, max_tokens=16000,
        output_config={"effort": EFFORT},
        messages=[{"role": "user", "content": EXTRACT_PROMPT.format(answer=answer)}],
        output_format=Extraction,
    )
    return r.parsed_output


# ---------- Step 2: deterministic checks ----------
def where(m: dict) -> str:
    return f"para {m['para']}" if m.get("para") else "source passage (open link)"

def check(ex: Extraction, today: date) -> dict:
    try:
        ev = date.fromisoformat(ex.event_date) if ex.event_date else None
    except ValueError:
        ev = None

    findings, seen = [], set()
    for s in ex.statutes:
        if statutes.key(s.act, s.section) in seen:
            continue
        seen.add(statutes.key(s.act, s.section))
        r = statutes.check_statute(s.act, s.section, ev, today)
        findings.append({"kind": "statute", "ref": f"{s.act} s.{s.section}", **r})

    for c in ex.cases:
        doc = library.find_case(c.name, c.citation)
        if doc:
            findings.append({"kind": "case", "ref": c.name, "status": "ok", "label": "Found in source library",
                             "detail": f"Matched {doc['title']} {doc['citation']}. Proposition still needs advocate sign-off.",
                             "confirm": False})
        else:
            findings.append({"kind": "case", "ref": c.name, "status": "unverified", "label": "Not verified",
                             "detail": "Judgment not in the source library. Cannot confirm it exists or says this. "
                                       "Add the judgment to the library to check it.", "confirm": True})

    for q in ex.quotes:
        m = library.find_quote(q.text)
        short = (q.text[:90] + "…") if len(q.text) > 90 else q.text
        if m["status"] == "verified":
            findings.append({"kind": "quote", "ref": f"“{short}”", "status": "ok", "label": "Quote verified",
                             "detail": f"Matches {m['doc']}, {where(m)} ({m['score']:.0f}% match).", "link": m.get("link", ""), "confirm": False})
        elif m["status"] == "paraphrased":
            findings.append({"kind": "quote", "ref": f"“{short}”", "status": "outdated", "label": "Paraphrased, not verbatim",
                             "link": m.get("link", ""),
                             "detail": f"Closest text: {m['doc']}, {where(m)} ({m['score']:.0f}% match). "
                                       f"Source reads: “{m['source_text'][:300]}”", "confirm": False})
        else:
            findings.append({"kind": "quote", "ref": f"“{short}”", "status": "unverified", "label": "Quote not found",
                             "detail": "No matching paragraph in the source library. Must not be shown as a verbatim quote.",
                             "confirm": True})

    for t in ex.non_research_text:
        findings.append({"kind": "style", "ref": t[:90], "status": "warning", "label": "Not legal research",
                         "detail": "Product or marketing text inside a research answer. Remove.", "confirm": False})

    counts = {k: sum(f["status"] == k for f in findings) for k in ("ok", "outdated", "unverified", "warning")}
    total = max(len(findings), 1)
    score = round(100 * (counts["ok"] + 0.5 * counts["warning"]) / total)
    blockers = counts["outdated"] + counts["unverified"]
    return {"findings": findings, "counts": counts, "score": score,
            "verdict": "Ready for advocate review" if blockers == 0 else f"{blockers} point{'s' if blockers > 1 else ''} to fix before using this",
            "event_date": ev.isoformat() if ev else None}


# ---------- Step 3: rewrite ----------
class Authority(BaseModel):
    name: str
    status: Literal["verified", "unverified"]
    point: str


class CleanAnswer(BaseModel):
    short_answer: str
    governing_law: list[str]
    authorities: list[Authority]
    application: str
    caveats: list[str]


REWRITE_PROMPT = """Rewrite this Indian legal research answer for a practising advocate.

Rules:
- Use ONLY the facts, statutes and authorities in the original answer and the check results. Add no new case, section, date or quote.
- Where a check says a section is outdated, use the replacement section, and mention the old one in brackets only if the facts may pre-date the change.
- An authority whose check is "Not verified" goes in with status "unverified". Never present unverified text as a quotation.
- Drop marketing or product text entirely.
- Plain, professional English. Short answer first (2-3 sentences). No filler.
- caveats: one line for every open issue in the check results, and any point needing confirmation.

<original_answer>
{answer}
</original_answer>

<check_results>
{checks}
</check_results>"""


def rewrite(answer: str, checks: dict) -> CleanAnswer:
    lines = "\n".join(f"- [{f['label']}] {f['ref']}: {f['detail']}" for f in checks["findings"])
    r = client.messages.parse(
        model=MODEL, max_tokens=16000,
        output_config={"effort": EFFORT},
        messages=[{"role": "user", "content": REWRITE_PROMPT.format(answer=answer, checks=lines)}],
        output_format=CleanAnswer,
    )
    return r.parsed_output


def import_missing_cases(ex: Extraction, limit: int = 3) -> None:
    """Look up cited cases the library lacks. A failed lookup just leaves the case "Not verified"."""
    missing = [c for c in ex.cases if not library.find_case(c.name, c.citation)]
    for c in missing[:limit]:
        try:
            autoimport.import_cited(c.name, c.citation)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Lookup failed for %s: %s", c.name, e)


def run(answer: str, today: date | None = None) -> dict:
    today = today or date.today()
    ex = extract(answer)
    import_missing_cases(ex)
    checks = check(ex, today)
    clean = rewrite(answer, checks)
    return {"question": ex.question, "model": MODEL, **checks, "clean": clean.model_dump()}
