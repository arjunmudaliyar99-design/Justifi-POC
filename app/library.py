"""Source library: real judgment / statute texts, split into numbered paragraphs."""
import io
import re
import uuid
from pathlib import Path

from rapidfuzz import fuzz

from . import store

DATA = Path(__file__).resolve().parent.parent / "data" / "library.json"
REMOVED = DATA.with_name("removed.json")  # links the user deleted, so automatic import leaves them out
_lock = store.lock  # held across load + save, so a parallel import is never lost


def _key() -> tuple:
    st = DATA.stat()
    return str(DATA), st.st_mtime_ns, st.st_size


_cached: tuple = (None, [])  # (file, time and size when read), documents


def _load() -> list[dict]:
    """The file is large, so it is read again only when it has changed. Saved documents are never edited in place."""
    global _cached
    with store.lock:
        if not DATA.exists():
            return []
        key = _key()
        if _cached[0] != key:
            _cached = (key, store.read(DATA, []))
        return list(_cached[1])


def _save(docs: list[dict]) -> None:
    global _cached
    with store.lock:
        store.write(DATA, docs)
        _cached = (_key(), list(docs))


def pdf_to_text(raw: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    try:
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
    except PyPdfError as e:
        raise ValueError("That PDF is damaged or incomplete and could not be read.") from e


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
    doc = {"id": uuid.uuid4().hex[:8], "title": title.strip(), "court": court.strip(), "year": year.strip(),
           "citation": citation.strip(), "issue": issue, "url": url, "paragraphs": split_paragraphs(text, blocks)}
    with _lock:
        _save(_load() + [doc])
    return _summary(doc)


def add_many(items: list[dict]) -> set[str]:
    """Save several fetched documents in one write; returns the links now in the library."""
    docs = [{"id": uuid.uuid4().hex[:8], "title": i["title"].strip(), "court": i["court"].strip(), "year": i["year"].strip(), "citation": "",
             "issue": None, "url": i["url"], "paragraphs": split_paragraphs(i["text"], i["blocks"])} for i in items]
    docs = [d for d in docs if d["paragraphs"]]
    if docs:
        with _lock:
            old = _load()
            have = {d.get("url") for d in old}
            _save(old + [d for d in docs if d["url"] not in have])
    return {d["url"] for d in docs}


def remove(doc_id: str) -> None:
    with _lock:
        docs = _load()
        gone = [d["url"] for d in docs if d["id"] == doc_id and d.get("url")]
        if gone:
            store.write(REMOVED, sorted(_removed() | set(gone)))
        _save([d for d in docs if d["id"] != doc_id])


def _removed() -> set[str]:
    return set(store.read(REMOVED, []))


def was_removed(url: str) -> bool:
    return url in _removed()


def _summary(d: dict) -> dict:
    return {k: d.get(k) for k in ("id", "title", "court", "year", "citation", "issue", "url")} | {"paragraph_count": len(d["paragraphs"])}


def documents() -> list[dict]:
    return _load()


def listing() -> list[dict]:
    return [_summary(d) for d in _load()]


def has_url(url: str) -> bool:
    return any(d.get("url") == url for d in _load())


GENERIC = set("the of and state union india another anr others ors ltd limited pvt private co company corp corporation "
              "mr mrs smt shri dr through its".split())


def _words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", re.sub(r"(?<=\b\w)\.\s?(?=\w\b)", "", s.lower()))  # "S.M.S." -> "sms"


def party_words(name: str) -> list[list[str]]:
    """The distinguishing words of each party: "Arnesh Kumar v. State of Bihar" -> [[arnesh, kumar], [bihar]]."""
    sides = re.split(r"\s+(?:v|vs|versus)\.?\s+", name, maxsplit=1, flags=re.I)
    return [[w for w in _words(side) if w not in GENERIC and not w.isdigit()] for side in sides]


def same_parties(name: str, title: str) -> bool:
    """Every distinguishing word of the cited name is in the title (small spelling slips allowed)."""
    words = [w for side in party_words(name) for w in side]
    in_title = _words(title)
    return bool(words) and all(any(fuzz.ratio(w, t) >= 85 for t in in_title) for w in words)


def find_case(name: str, citation: str = "") -> dict | None:
    best, score = None, 0
    for d in _load():
        if not same_parties(name, d["title"]):
            continue
        s = fuzz.token_set_ratio(" ".join(_words(name)), " ".join(_words(d["title"])))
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
