"""Show where a citation comes from: the court's page with the words highlighted, or the exact paragraph.

A highlight is drawn only where the very same words are found. Nothing is guessed.
"""
import hashlib
import io
import json
import logging
import re
import threading
from pathlib import Path

import httpx
import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageDraw

from . import kanoon, library, scraper

log = logging.getLogger(__name__)
DIR = Path(__file__).resolve().parent.parent / "data" / "proof"  # pictures already made
YELLOW = (255, 225, 90)
SCALE = 1.8
_pdf = threading.Lock()  # PDFium is not thread-safe


def _letters(s: str) -> tuple[str, list[int]]:
    """Letters and digits only, with their positions, so line breaks and punctuation do not matter."""
    at = [i for i, c in enumerate(s) if c.isalnum()]
    return "".join(s[i].lower()[:1] for i in at), at


def _span(text: str, words: str) -> tuple[int, int] | None:
    flat, at = _letters(text)
    want, _ = _letters(words)
    i = flat.find(want) if len(want) >= 12 else -1
    return (at[i], at[i + len(want) - 1] + 1) if i >= 0 else None


def _open(raw: bytes):
    return pdfium.PdfDocument(raw[max(0, raw.find(b"%PDF", 0, 1024)):])


def locate(raw: bytes, words: str) -> list[dict]:
    """[{page, rects}] for the exact words, one entry per page they run over. [] if they are not there."""
    with _pdf:
        doc = _open(raw)
        texts = [doc[i].get_textpage() for i in range(len(doc))]
        chars = [t.get_text_range() for t in texts]
        span = _span("".join(chars), words)
        out, start = [], 0
        for i, s in enumerate(chars):
            if span and span[0] < start + len(s) and span[1] > start:
                a, b = max(span[0] - start, 0), min(span[1] - start, len(s))
                n = texts[i].count_rects(a, b - a)
                out.append({"page": i + 1, "rects": [texts[i].get_rect(k) for k in range(n)]})
            start += len(s)
        return out


def _draw(raw: bytes, hit: dict) -> tuple[bytes, float]:
    """The page as PNG with the words marked, and how far down the first mark is (0 to 1)."""
    with _pdf:
        page = _open(raw)[hit["page"] - 1]
        height = page.get_height()
        img = page.render(scale=SCALE).to_pil().convert("RGB")
    marks = Image.new("RGB", img.size, "white")
    d = ImageDraw.Draw(marks)
    for left, bottom, right, top in hit["rects"]:
        d.rectangle([left * SCALE - 2, (height - top) * SCALE - 2, right * SCALE + 2, (height - bottom) * SCALE + 2], fill=YELLOW)
    buf = io.BytesIO()
    ImageChops.multiply(img, marks).save(buf, "PNG", optimize=True)
    top = max((r[3] for r in hit["rects"]), default=height)
    return buf.getvalue(), min(max((height - top) / height, 0), 1)


def _download(url: str) -> bytes:
    return scraper._polite_get(url).content


def _court_pdf(url: str) -> bytes | None:
    """The court's PDF for a library document, kept on disk after the first time."""
    ik = re.match(r"https://indiankanoon\.org/doc/(\d+)/", url)
    if not ik and not url.lower().split("?")[0].endswith(".pdf"):
        return None
    f = DIR / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".pdf")
    if f.exists():
        return f.read_bytes() or None  # an empty file means: there is no court copy
    raw = kanoon.court_copy(ik.group(1)) if ik else _download(url)
    if raw and b"%PDF" not in raw[:1024]:
        raw = None
    DIR.mkdir(parents=True, exist_ok=True)
    f.write_bytes(raw or b"")
    return raw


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


def make(url: str, quote: str = "", para: str = "", text: str = "") -> dict:
    if url.startswith("vaquill:"):
        parts = _parts("", text, "", quote or text)
        return {"kind": "text", "label": "Text from Vaquill", "source_url": "", "parts": parts} if parts else _none("")
    base, _, anchor = url.partition("#")
    doc = next((d for d in library.documents() if d.get("url") == base), None)
    if not base or not doc:  # only sources we already hold: this must not fetch arbitrary links
        return _none(url)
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
        return json.loads(saved.read_text(encoding="utf-8")) | {"source_url": url}
    try:
        raw = _court_pdf(base)
        hits = locate(raw, words) if raw else []
        if hits:
            with _pdf:
                of = len(_open(raw))
            pages = []
            for h in hits[:3]:
                png, top = _draw(raw, h)
                name = f"{key}-{h['page']}"
                (DIR / f"{name}.png").write_bytes(png)
                pages.append({"page": h["page"], "of": of, "image": f"/api/proof/{name}", "top": top})
            out = {"kind": "pdf", "label": "Court copy", "pages": pages}
            saved.write_text(json.dumps(out), encoding="utf-8")
            return out | {"source_url": url}
    except (httpx.HTTPError, ValueError, OSError, pdfium.PdfiumError) as e:
        log.warning("No court copy for %s: %s", base, type(e).__name__)
    if at is None:
        return _none(url)
    parts = _parts(ps[at - 1]["text"] if at else "", ps[at]["text"], ps[at + 1]["text"] if at + 1 < len(ps) else "", words)
    label = "Text from Indian Kanoon" if "indiankanoon.org" in base else "Text taken from the court PDF"
    return {"kind": "text", "label": label, "source_url": url, "parts": parts}


def image(key: str) -> Path | None:
    f = DIR / f"{key}.png"
    return f if re.fullmatch(r"[0-9a-f]{32}-\d{1,4}", key) and f.exists() else None
