"""Show where a citation comes from: the court's page with the words highlighted, or the exact paragraph.

A highlight is drawn only where the very same words are found. Nothing is guessed.
"""
import hashlib
import io
import json
import logging
import re
import threading
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

import httpx
import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageDraw

from . import kanoon, library, own_cases, scraper

log = logging.getLogger(__name__)
DIR = Path(__file__).resolve().parent.parent / "data" / "proof"  # pictures already made
YELLOW = (255, 225, 90)
SCALE = 1.8
PAGE_TEXT = 400_000  # characters of a web page shown at once; only a few judgments are longer
_pdf = ThreadPoolExecutor(1, "pdf")
_fetching: dict[str, threading.Lock] = defaultdict(threading.Lock)  # one download per document


def _letters(s: str) -> tuple[str, list[int]]:
    """Letters and digits only, with their positions, so line breaks and punctuation do not matter."""
    at = [i for i, c in enumerate(s) if c.isalnum()]
    return "".join(s[i].lower()[:1] for i in at), at


def _span(text: str, words: str) -> tuple[int, int] | None:
    flat, at = _letters(text)
    want, _ = _letters(words)
    i = flat.find(want) if len(want) >= 12 else -1
    return (at[i], at[i + len(want) - 1] + 1) if i >= 0 else None


def _start(raw: bytes) -> bytes:
    return raw[max(0, raw.find(b"%PDF", 0, 1024)):]


def _in_pdf_thread(work, raw: bytes, *args):
    """PDFium is not thread-safe, even when its objects are freed, so everything it does happens on one thread."""
    def run():
        doc = pdfium.PdfDocument(_start(raw))
        try:
            return work(doc, *args)
        finally:
            doc.close()  # also closes its pages
    return _pdf.submit(run).result()


def _locate(doc, words: str) -> list[dict]:
    texts = []
    try:
        for i in range(len(doc)):
            texts.append(doc[i].get_textpage())
        chars = [t.get_text_range() for t in texts]
        span = _span("".join(chars), words)
        out, start = [], 0
        for i, s in enumerate(chars):
            if span and span[0] < start + len(s) and span[1] > start:
                a, b = max(span[0] - start, 0), min(span[1] - start, len(s))
                n = texts[i].count_rects(a, b - a)
                out.append({"page": i + 1, "of": len(doc), "rects": [texts[i].get_rect(k) for k in range(n)]})
            start += len(s)
        return out
    finally:
        for t in texts:
            t.close()


def locate(raw: bytes, words: str) -> list[dict]:
    """[{page, of, rects}] for the exact words, one entry per page they run over. [] if they are not there."""
    return _in_pdf_thread(_locate, raw, words)


def _render(doc, number: int):
    page = doc[number - 1]
    bitmap = page.render(scale=SCALE)
    try:
        return bitmap.to_pil().convert("RGB").copy(), page.get_height()
    finally:
        bitmap.close()
        page.close()


def _draw(raw: bytes, hit: dict) -> tuple[bytes, float]:
    """The page as PNG with the words marked, and how far down the first mark is (0 to 1)."""
    img, height = _in_pdf_thread(_render, raw, hit["page"])
    marks = Image.new("RGB", img.size, "white")
    d = ImageDraw.Draw(marks)
    for left, bottom, right, top in hit["rects"]:
        d.rectangle([left * SCALE - 2, (height - top) * SCALE - 2, right * SCALE + 2, (height - bottom) * SCALE + 2], fill=YELLOW)
    buf = io.BytesIO()
    ImageChops.multiply(img, marks).save(buf, "PNG")
    top = max((r[3] for r in hit["rects"]), default=height)
    return buf.getvalue(), min(max((height - top) / height, 0), 1)


def _download(url: str) -> bytes:
    return scraper._polite_get(url, retry=False).content


def _keep(f: Path, data: bytes) -> None:
    """Write in full or not at all, so a stopped app never leaves half a file."""
    DIR.mkdir(parents=True, exist_ok=True)
    part = f.with_name(uuid.uuid4().hex[:8])  # shorter than the real name: Windows refuses paths over 260 characters
    part.write_bytes(data)
    part.replace(f)


def _pdf_file(url: str) -> Path:
    return DIR / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".pdf")


def _court_pdf(url: str) -> bytes | None:
    """The court's PDF for a library document, kept on disk after the first time."""
    if own_cases.is_own(url):  # saved when it was added; there is nowhere to fetch it from
        f = _pdf_file(url)
        return f.read_bytes() or None if f.exists() else None
    ik = re.match(r"https://indiankanoon\.org/doc/(\d+)/", url)
    if not ik and not url.lower().split("?")[0].endswith((".pdf", "/sci-get-pdf/")):
        return None
    f = _pdf_file(url)
    with _fetching[url]:
        if f.exists():
            return f.read_bytes() or None  # an empty file means: there is no court copy
        raw = kanoon.court_copy(ik.group(1)) if ik else _download(url)
        if raw and b"%PDF" not in raw[:1024]:
            raw = None
        _keep(f, raw or b"")
        return raw


def _shapes(doc) -> list[float]:
    return [round(h / w, 3) for w, h in (doc.get_page_size(i) for i in range(len(doc)))]


@lru_cache(256)
def _book(f: Path) -> dict:
    """What the page needs to lay out every page of a court PDF before it has their pictures."""
    return {"doc": f.stem, "shapes": _in_pdf_thread(_shapes, f.read_bytes())}


def pdf_file(doc: str) -> Path | None:
    f = DIR / f"{doc}.pdf"
    return f if re.fullmatch(r"[0-9a-f]{32}", doc) and f.exists() and f.stat().st_size else None


def page_picture(doc: str, number: int) -> bytes | None:
    f = pdf_file(doc)
    if not f or not 1 <= number <= len(_book(f)["shapes"]):
        return None
    img, _ = _in_pdf_thread(_render, f.read_bytes(), number)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def _around(ps: list[dict], at: int, words: str) -> dict:
    """The rest of the web page before and after the marked words, nearest paragraphs first if it is very long."""
    texts, lo, hi = [p["text"] for p in ps], at, at + 1
    room = PAGE_TEXT
    while room > 0 and (lo > 0 or hi < len(texts)):
        if lo > 0:
            lo -= 1
            room -= len(texts[lo])
        if hi < len(texts):
            room -= len(texts[hi])
            hi += 1
    a, b = (0, len(texts[at])) if words == texts[at] else _span(texts[at], words)
    return {"before": texts[lo:at], "hit": [texts[at][:a], texts[at][a:b], texts[at][b:]], "after": texts[at + 1:hi],
            "passage": at + 1, "passages": len(texts), "cut": lo > 0 or hi < len(texts)}


def _none(url: str) -> dict:
    return {"kind": "none", "label": "The exact words could not be located automatically. Open the source to check them.",
            "source_url": url}


def _parts(before: str, text: str, after: str, words: str) -> list[dict] | None:
    span = _span(text, words)
    if not span:
        return None
    a, b = span
    if words == text:
        a, b = 0, len(text)
    out = [(before + "\n\n" if before else "") + text[:a], text[a:b], text[b:] + ("\n\n" + after if after else "")]
    return [{"text": t, "mark": k == 1} for k, t in enumerate(out) if t]


def make(url: str, quote: str = "", para: str = "", text: str = "", wait: bool = True) -> dict:
    """wait=False answers at once from what is saved; `pending` then says a court copy may still be fetched."""
    if url.startswith("vaquill:"):
        parts = _parts("", text, "", quote or text)
        return {"kind": "text", "label": "Text from Vaquill", "source_url": "", "parts": parts} if parts else _none("")
    base, _, anchor = url.partition("#")
    own = own_cases.is_own(base)
    doc = next((d for d in (own_cases if own else library).documents() if d.get("url") == base), None)
    if not base or not doc:  # only sources we already hold: this must not fetch arbitrary links
        return _none("" if own else url)
    if own:
        url = ""
    ps = doc["paragraphs"]
    near = [i for i, p in enumerate(ps) if (anchor and p.get("anchor") == anchor) or (not anchor and para and p["n"] == str(para))]
    if quote:
        at = next((i for i in near + list(range(len(ps))) if _span(ps[i]["text"], quote)), None)
        words = quote
    else:
        at = next((i for i in near if text and _span(ps[i]["text"], text)), near[0] if near else None)
        if at is None and text:
            at = next((i for i, p in enumerate(ps) if _span(p["text"], text)), None)
        words = ps[at]["text"] if at is not None else ""
    if not words or (at is None and not quote):
        return _none(url)

    key = hashlib.sha256(json.dumps([base, words]).encode()).hexdigest()[:32]
    saved = DIR / f"{key}.json"
    if saved.exists():
        out = json.loads(saved.read_text(encoding="utf-8")) | {"source_url": url}
        f = pdf_file(_pdf_file(base).stem)
        return out | (_book(f) if f else {})
    pending = not wait and not own and not _pdf_file(base).exists()
    try:
        raw = None if pending else _court_pdf(base)
        hits = locate(raw, words) if raw else []
        if hits:
            pages = []
            for h in hits[:3]:
                png, top = _draw(raw, h)
                name = f"{key}-{h['page']}"
                _keep(DIR / f"{name}.png", png)
                pages.append({"page": h["page"], "of": h["of"], "image": f"/api/proof/{name}", "top": top})
            out = {"kind": "pdf", "label": own_cases.LABEL if own else "Court copy", "pages": pages} | ({"own": doc["id"]} if own else {})
            _keep(saved, json.dumps(out).encode())
            if own and not any(d["id"] == doc["id"] for d in own_cases.documents()):  # removed while the picture was being made
                own_cases.remove(doc["id"])
                return _none("")
            return out | {"source_url": url} | _book(_pdf_file(base))
    except (httpx.HTTPError, ValueError, OSError, pdfium.PdfiumError) as e:
        log.warning("No court copy for %s: %s", base, type(e).__name__)
    if at is None:
        return _none(url) | ({"pending": True} if pending else {})
    parts = _parts(ps[at - 1]["text"] if at else "", ps[at]["text"], ps[at + 1]["text"] if at + 1 < len(ps) else "", words)
    label = own_cases.LABEL if own else "Text from Indian Kanoon" if "indiankanoon.org" in base else "Text taken from the court PDF"
    return {"kind": "text", "label": label, "source_url": url, "parts": parts} | _around(ps, at, words) | ({"pending": True} if pending else {})


def warm(result: dict) -> None:
    """Prepare the court pages of the main authorities, so they open at once."""
    def one(a):
        try:
            make(a["url"], a.get("quote", ""), str(a.get("para") or ""), a.get("text", ""))
        except Exception:  # only a head start: the page asks again on click
            log.exception("Could not prepare a court page")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(one, result.get("authorities", [])))


def image(key: str) -> Path | None:
    f = DIR / f"{key}.png"
    return f if re.fullmatch(r"[0-9a-f]{32}-\d{1,4}", key) and f.exists() else None
