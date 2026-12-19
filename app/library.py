"""Source library: real judgment / statute texts, split into numbered paragraphs."""
import io
import json
import re
import uuid
from pathlib import Path

from rapidfuzz import fuzz

DATA = Path(__file__).resolve().parent.parent / "data" / "library.json"


def _load() -> list[dict]:
    if DATA.exists():
        return json.loads(DATA.read_text(encoding="utf-8"))
    return []


def _save(docs: list[dict]) -> None:
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(docs, ensure_ascii=False, indent=1), encoding="utf-8")


def pdf_to_text(raw: bytes) -> str:
    from pypdf import PdfReader
    return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)


def split_paragraphs(text: str = "", blocks: list[dict] | None = None) -> list[dict]:
    """Passages with honest labels.

    `n`      = the judgment's own paragraph number, only when the passage itself starts with it ("12. ..."),
               otherwise "" (we never invent a paragraph number).
    `anchor` = the source page's element id (e.g. Indian Kanoon "p_12"), so the passage can be opened exactly.
    """
    if blocks is None:
        blocks = [{"anchor": "", "text": b} for b in re.split(r"\n\s*\n|\n\s*(?=\d{1,3}\.\s)", text.replace("\r", ""))]
    paras, last = [], None
    for b in blocks:
        t = " ".join(b["text"].split())
        if len(t) < 40:
            continue
        m = re.match(r"(\d{1,3})\.\s", t)
        n = ""
        if m and (last is None or 0 < int(m.group(1)) - last <= 5):
            last = int(m.group(1))
            n = str(last)
        paras.append({"n": n, "anchor": b.get("anchor", ""), "text": t})
    return paras


def add(title: str, court: str, year: str, citation: str, text: str, issue: int | None = None, url: str = "",
        blocks: list[dict] | None = None) -> dict:
    docs = _load()
    doc = {"id": uuid.uuid4().hex[:8], "title": title.strip(), "court": court.strip(), "year": year.strip(),
           "citation": citation.strip(), "issue": issue, "url": url, "paragraphs": split_paragraphs(text, blocks)}
    docs.append(doc)
    _save(docs)
    return _summary(doc)


def remove(doc_id: str) -> None:
    _save([d for d in _load() if d["id"] != doc_id])


def _summary(d: dict) -> dict:
    return {k: d.get(k) for k in ("id", "title", "court", "year", "citation", "issue", "url")} | {"paragraph_count": len(d["paragraphs"])}


def listing() -> list[dict]:
    return [_summary(d) for d in _load()]


def has_url(url: str) -> bool:
    return any(d.get("url") == url for d in _load())


def find_case(name: str, citation: str = "") -> dict | None:
    best, score = None, 0
    for d in _load():
        s = fuzz.token_set_ratio(name.lower(), d["title"].lower())
        if citation and d["citation"] and fuzz.ratio(citation.lower(), d["citation"].lower()) > 85:
            s = 100
        if s > score:
            best, score = d, s
    return best if score >= 80 else None


def find_quote(quote: str) -> dict:
    """Best-matching paragraph for a quote. verified >= 92, paraphrased >= 70."""
    q = " ".join(quote.split()).strip('"“” ')
    best = {"score": 0}
    for d in _load():
        for p in d["paragraphs"]:
            s = fuzz.partial_ratio(q.lower(), p["text"].lower()) if len(q) < len(p["text"]) else fuzz.ratio(q.lower(), p["text"].lower())
            if s > best["score"]:
                link = f'{d["url"]}#{p["anchor"]}' if d.get("url") and p.get("anchor") else d.get("url", "")
                best = {"score": s, "doc": d["title"], "citation": d["citation"], "para": p["n"], "link": link,
                        "source_text": p["text"]}
    if best["score"] >= 92:
        best["status"] = "verified"
    elif best["score"] >= 70:
        best["status"] = "paraphrased"
    else:
        best = {"status": "not_found", "score": best["score"]}
    return best
