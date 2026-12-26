"""The firm's own past case files. Kept apart from the judgments, and never sent to a search service.

Only the few passages that fit a question go to Claude, which writes the answer.
"""
import hashlib
import io
import json
import re
import time
import unicodedata
import uuid
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from . import library, store

DATA = Path(__file__).resolve().parent.parent / "data" / "own_cases.json"
LABEL = "Your own past case"
MAX_FILE = 25_000_000
MAX_XML = 30_000_000
MAX_TEXT = 5_000_000  # letters; about 2,000 full pages
MAX_PAGES = 1500
MIN_TEXT = 60  # letters; less than this is not a case file we can use
USED = 4  # passages given to one answer
WORDS_IN_COMMON = 5
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"  # a second copy of the same text


def is_own(url: str) -> bool:
    return (url or "").startswith("own:")


def _title(name: str) -> str:
    stem = re.split(r"[\\/]", name)[-1].rsplit(".", 1)[0]
    clean = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in stem)
    return " ".join(clean.split())[:120] or "Case file"


def _limit(size: int) -> None:
    if size > MAX_TEXT:
        raise ValueError("That file holds too much text. Split it into smaller files.")


def _cells(row):
    """The row's own cells. A table inside a cell is read as part of that cell, once."""
    for e in row:
        if e.tag == W + "tc":
            yield e
        else:
            yield from _cells(e)


def _line(node) -> str:
    out = []

    def walk(e):
        if e.tag == FALLBACK:
            return
        if e.tag == W + "t":
            out.append(e.text or "")
        elif e.tag in (W + "tab", W + "br", W + "cr", W + "p"):
            out.append(" ")
        for c in e:
            walk(c)
    walk(node)
    return " ".join("".join(out).split())


def _word_lines(raw: bytes) -> list[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z, z.open("word/document.xml") as f:
            xml = f.read(MAX_XML + 1)
        if len(xml) > MAX_XML:
            raise ValueError("That Word file is too large to read.")
        if b"\0" in xml or b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:  # never in a real Word file; used to attack readers
            raise ValueError("That Word file is damaged and could not be read.")
        body = ElementTree.fromstring(xml).find(W + "body")
        lines = []

        def blocks(parent):
            for e in parent:
                if e.tag == W + "p":
                    lines.append(_line(e))
                elif e.tag == W + "tr":
                    lines.append(" | ".join(t for c in _cells(e) if (t := _line(c))))
                else:
                    blocks(e)
        blocks(body if body is not None else [])
        _limit(sum(map(len, lines)))
        return lines
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, RuntimeError, NotImplementedError, EOFError, OSError, RecursionError) as e:
        raise ValueError("That Word file is damaged and could not be read.") from e


def _pdf_pages(raw: bytes) -> list[str]:
    import pypdfium2 as pdfium

    from . import proof

    def read(doc):
        if len(doc) > MAX_PAGES:
            raise ValueError(f"That PDF has more than {MAX_PAGES} pages. Split it into smaller files.")
        out, size = [], 0
        for i in range(len(doc)):
            page = doc[i].get_textpage()
            size += page.count_chars()
            _limit(size)
            out.append(page.get_text_range())
            page.close()
        return out
    try:
        return proof._in_pdf_thread(read, raw)
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise ValueError("That PDF is locked with a password. Save a copy without the password and add that.") from e
        raise ValueError("That PDF is damaged and could not be read.") from e


def _blocks(lines: list[str], enough: int) -> list[dict]:
    """Join lines into paragraphs, so that no short line is lost."""
    out, now = [], ""
    for line in (" ".join(x.split()) for x in lines):
        if not line:
            continue
        if now and len(now) >= 40 and (len(now) >= enough and now[-1] in ".:;|?" or len(now) > 1500 or re.match(r"\d{1,3}\.\s", line)):
            out.append(now)
            now = ""
        now = f"{now} {line}" if now else line
    if now and len(now) < 40 and out:
        out[-1] += " " + now
    elif now:
        out.append(now)
    return [{"anchor": f"c{i}", "text": t} for i, t in enumerate(out)]


def add(name: str, raw: bytes) -> dict:
    """Read and save one file. ValueError carries a message for the reader."""
    from . import proof
    if len(raw) > MAX_FILE:
        raise ValueError(f"That file is too large. The limit is {MAX_FILE // 1_000_000} MB.")
    kind, note = name.lower().rsplit(".", 1)[-1], ""
    if kind == "doc":
        raise ValueError("That is an old Word file (.doc). Open it in Word, save it as .docx, and add that.")
    if kind == "docx":
        if raw.startswith(b"\xd0\xcf\x11\xe0"):
            raise ValueError("That Word file is locked with a password. Save a copy without the password and add that.")
        lines = _word_lines(raw)
        blocks = _blocks([x if x[-1:] in ".:;|?" else x + " " for x in lines], 40)
        if sum(c.isalnum() for b in blocks for c in b["text"]) < MIN_TEXT:
            raise ValueError("There is no text to read in that Word file.")
    elif kind == "pdf":
        pages = _pdf_pages(raw)
        empty = sum(sum(c.isalnum() for c in p) < 20 for p in pages)
        blocks = _blocks([x for p in pages for x in p.splitlines()], 300)
        if sum(c.isalnum() for b in blocks for c in b["text"]) < MIN_TEXT:
            raise ValueError("That PDF is a scan: it holds pictures of pages, not text. Scans can't be read yet.")
        if empty:
            note = f"{empty} of {len(pages)} pages have no text (they may be scans) and were not read."
    else:
        raise ValueError("Choose a PDF or Word (.docx) file.")
    doc = {"id": uuid.uuid4().hex[:12], "title": _title(name), "court": LABEL, "kind": kind, "note": note,
           "hash": hashlib.sha256(raw).hexdigest(), "paragraphs": library.split_paragraphs(blocks=blocks)}
    doc["url"] = "own:" + doc["id"]
    with store.lock:
        docs = documents()
        same = next((d for d in docs if d["hash"] == doc["hash"]), None)
        if same:
            raise ValueError(f"That file is already added, as “{same['title']}”.")
        proof._keep(proof._pdf_file(doc["url"]), raw if kind == "pdf" else b"")  # so the proof shows the real page
        store.write(DATA, docs + [doc])
    return _summary(doc)


def documents() -> list[dict]:
    return store.read(DATA, [])


def _summary(d: dict) -> dict:
    return {k: d[k] for k in ("id", "title", "kind", "note")}


def listing() -> list[dict]:
    return [_summary(d) for d in reversed(documents())]


def _delete(f: Path) -> None:
    for left in range(20, -1, -1):
        try:
            return f.unlink(missing_ok=True)
        except PermissionError:  # Windows: another program has the file open for a moment
            if not left:
                raise
            time.sleep(0.05)


def remove(doc_id: str) -> None:
    """Delete the case with its PDF and the page pictures made from it. The entry goes last, so a failed removal can be repeated."""
    from . import proof
    with store.lock:
        for f in proof.DIR.glob("*.json"):
            try:
                made = json.loads(f.read_text(encoding="utf-8"))
            except ValueError:  # not one of ours, or half-written
                continue
            if made.get("own") == doc_id:
                for p in made["pages"]:
                    _delete(proof.DIR / (p["image"].rsplit("/", 1)[-1] + ".png"))
                _delete(f)
        _delete(proof._pdf_file("own:" + doc_id))
        docs = documents()
        if any(d["id"] == doc_id for d in docs):
            store.write(DATA, [d for d in docs if d["id"] != doc_id])


def relevant(query: str) -> list[dict]:
    """The passages that fit the question best; none if no file is really about it."""
    from . import research
    asked = set(research._terms(query))
    return [p for p in research.retrieve(query, documents()) if len(asked & set(research._terms(p["text"]))) >= WORDS_IN_COMMON][:USED]
