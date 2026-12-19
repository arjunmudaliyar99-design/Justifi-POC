"""Fetch one public judgment by URL and return (title, text).

Supports Indian Kanoon document pages and direct PDF links (e.g. sci.gov.in, High Court sites).
One request per user action; no captcha bypass. For bulk ingestion use a licensed API.
"""
import re

import httpx
from bs4 import BeautifulSoup

from .library import pdf_to_text

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; LegalResearchPOC/0.1)"}

# Only public court / judgment sources. Blocks fetches to internal or arbitrary hosts (SSRF).
ALLOWED_HOSTS = ("indiankanoon.org", "sci.gov.in", "ecourts.gov.in", "nic.in", "gov.in", "indiacode.nic.in", "egazette.gov.in")


def _check_url(url: str) -> None:
    from urllib.parse import urlparse
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" and not (u.scheme == "http" and host.endswith("gov.in")):
        raise ValueError("Use an https:// link.")
    if not any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS):
        raise ValueError("Only court and judgment sites can be imported (Indian Kanoon, sci.gov.in, *.gov.in, *.nic.in).")


def fetch(url: str) -> dict:
    if not re.match(r"^https?://", url):
        raise ValueError("Enter a full link starting with http:// or https://")
    _check_url(url)
    r = _polite_get(url)
    ctype = r.headers.get("content-type", "")

    if "pdf" in ctype or url.lower().endswith(".pdf"):
        text = pdf_to_text(r.content)
        title = url.rsplit("/", 1)[-1].replace(".pdf", "")
        return {"title": title, "court": "", "year": "", "text": text}

    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer"]):
        tag.decompose()

    title = (soup.select_one(".doc_title") or soup.title)
    title = title.get_text(" ", strip=True) if title else url
    title = re.sub(r"\s*-\s*Indian Kanoon.*$", "", title)

    body = soup.select_one(".judgments") or soup.select_one("article") or soup.body
    # Keep paragraph breaks so judgment numbering survives.
    els = body.find_all(["p", "pre", "blockquote", "h2", "h3"])
    blocks = [{"anchor": el.get("id") or "", "text": el.get_text(" ", strip=True)} for el in els]
    blocks = [b for b in blocks if b["text"]] or [{"anchor": "", "text": body.get_text("\n")}]
    text = "\n\n".join(b["text"] for b in blocks)

    court = (soup.select_one(".docsource_main") or None)
    court = court.get_text(" ", strip=True) if court else ""
    year = re.search(r"\b(19|20)\d{2}\b", title)
    return {"title": title, "court": court, "year": year.group(0) if year else "", "text": text, "blocks": blocks}


# ---------- Search (Indian Kanoon) ----------
import time

IK = "https://indiankanoon.org"
_last = [0.0]


def _polite_get(url: str, **kw) -> httpx.Response:
    """At most one request every 4 seconds; on 429, wait and retry up to twice."""
    _check_url(url)
    for attempt in range(3):
        wait = 4 - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        r = httpx.get(url, headers=HEADERS, timeout=30, follow_redirects=False, **kw)
        hops = 0
        while r.is_redirect and hops < 5:
            nxt = str(r.next_request.url)
            _check_url(nxt)
            r = httpx.get(nxt, headers=HEADERS, timeout=30, follow_redirects=False)
            hops += 1
        if r.status_code == 429 and attempt < 2:
            time.sleep(int(r.headers.get("retry-after", 0) or 0) or 45)
            continue
        r.raise_for_status()
        return r


def search(query: str, court: str | None = "supremecourt", recent: bool = False) -> list[dict]:
    """Return [{doc_id, title, url, source}] from one Indian Kanoon results page."""
    q = query + (f" doctypes: {court}" if court else "") + (" sortby: mostrecent" if recent else "")
    soup = BeautifulSoup(_polite_get(f"{IK}/search/", params={"formInput": q}).text, "html.parser")
    out, seen = [], set()
    for a in soup.select("a[href]"):
        m = re.match(r"^/docfragment/(\d+)/", a["href"])
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        box = a.find_parent(class_="result") or a.parent
        src = box.select_one(".docsource") if box else None
        out.append({"doc_id": m.group(1), "title": a.get_text(" ", strip=True),
                    "url": f"{IK}/doc/{m.group(1)}/", "source": src.get_text(" ", strip=True) if src else ""})
    return out


def find_judgment(case: dict) -> dict | None:
    """Pick the result whose title has every `must` word and (if given) the exact date. No guessing."""
    q = " ".join(case["must"])
    for res in search(q, court=case.get("court", "supremecourt")):
        t = res["title"].lower()
        if all(w in t for w in case["must"]) and (not case.get("date") or case["date"].lower() in t):
            return res
    return None
