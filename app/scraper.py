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


PART = 1500  # characters; a longer section is split between sub-sections


def _split(head: str, parts: list[str], anchor: str) -> list[dict]:
    """Join parts into blocks of about PART characters, each starting with the heading."""
    out, text = [], head
    for part in parts:
        if len(text) > len(head) and len(text) + len(part) > PART:
            out.append({"anchor": anchor, "text": text})
            text = head
        text = f"{text} {part}".strip()
    return out + [{"anchor": anchor, "text": text}]


def _act_blocks(body) -> list[dict]:
    """Act pages keep the wording in <section> and <span>, not <p>. Each block starts with the section's own heading."""
    out = []
    for sec in body.select("section.akn-section"):
        h = sec.find(["h2", "h3"])
        head = h.get_text(" ", strip=True) if h else ""
        parts = [x.get_text(" ", strip=True) for x in sec.children
                 if x is not h and x.get_text(strip=True)] if h in list(sec.children) else [sec.get_text(" ", strip=True)]
        for x in sec.next_siblings:  # some Acts put the wording after the heading's <section>, not inside it
            if getattr(x, "name", None) and ("akn-section" in (x.get("class") or []) or x.select_one("section.akn-section")):
                break
            if getattr(x, "name", None) in ("section", "span", "p", "table") and x.get_text(strip=True):
                parts.append(x.get_text(" ", strip=True))
        out += _split(head, parts, sec.get("id") or "")
    if not out:  # a page showing one sub-section only
        title = body.select_one(".doc_title")
        out = [{"anchor": x.get("id") or "", "text": f"{title.get_text(' ', strip=True) if title else ''} {x.get_text(' ', strip=True)}".strip()}
               for x in body.select("section[class^=akn-]") if not x.find_parent("section")]
    if out:
        for box in body.select(".akn-attachment, table"):
            if box.find_parent(class_=["akn-attachment", "akn-section"]) or box.find_parent("table"):
                continue
            h = box.find(["h1", "h2", "h3"])
            parts = [x.get_text(" ", strip=True) for x in box.select("tr, .akn-p, p")
                     if not x.find_parent("tr") and not x.find_parent("p") and not x.find_parent(class_="akn-p")]
            out += _split(h.get_text(" ", strip=True) if h else "Schedule:", [x for x in parts if x], "")
    return out


def fetch(url: str, retry: bool = True) -> dict:
    if not re.match(r"^https?://", url):
        raise ValueError("Enter a full link starting with http:// or https://")
    _check_url(url)
    r = _polite_get(url, retry=retry)
    ctype = r.headers.get("content-type", "")

    if "pdf" in ctype or url.lower().endswith(".pdf"):
        text = pdf_to_text(r.content)
        title = url.rsplit("/", 1)[-1].replace(".pdf", "")
        return {"title": title, "court": "", "year": "", "text": text}

    return parse(r.text, url)


def parse(html: str, url: str) -> dict:
    """Title, court, year and paragraphs of an Indian Kanoon page (or the same HTML from its API)."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "header", "footer"]):
        tag.decompose()

    title = (soup.select_one(".doc_title") or soup.title)
    title = title.get_text(" ", strip=True) if title else url
    title = re.sub(r"\s*-\s*Indian Kanoon.*$", "", title)

    body = soup.select_one(".judgments") or soup.select_one("article") or soup.body or soup
    # Keep paragraph breaks so judgment numbering survives.
    blocks = _act_blocks(body) or [{"anchor": el.get("id") or "", "text": el.get_text(" ", strip=True)}
                                   for el in body.find_all(["p", "pre", "blockquote", "h2", "h3"])]
    blocks = [b for b in blocks if b["text"]] or [{"anchor": "", "text": body.get_text("\n")}]
    text = "\n\n".join(b["text"] for b in blocks)

    court = (soup.select_one(".docsource_main") or None)
    court = court.get_text(" ", strip=True) if court else ""
    year = re.search(r"\b(19|20)\d{2}\b", title)
    return {"title": title, "court": court, "year": year.group(0) if year else "", "text": text, "blocks": blocks}


# ---------- Polite requests and search ----------
import threading
import time
from urllib.robotparser import RobotFileParser

IK = "https://indiankanoon.org"
_last: dict[str, float] = {}  # per site
_slot = threading.Lock()  # the background importer and the page share one request rate
_robots: dict[str, RobotFileParser] = {}


def allowed(url: str) -> bool:
    """Whether the site's robots.txt lets automated tools open this page."""
    root = "/".join(url.split("/")[:3])
    if root not in _robots:
        rp = RobotFileParser()
        try:
            rp.parse(_polite_get(f"{root}/robots.txt").text.splitlines())
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 404:
                raise
            rp.parse([])  # no robots.txt: no restrictions
        _robots[root] = rp
    return _robots[root].can_fetch("LegalResearchPOC", url)


def _polite_get(url: str, retry: bool = True, **kw) -> httpx.Response:
    """At most one request every 4 seconds per site; on 429, wait and retry up to twice."""
    _check_url(url)
    for attempt in range(3):
        host = url.split("/")[2]
        with _slot:  # book the site's next free slot, then wait outside the lock
            at = max(time.time(), _last.get(host, 0) + 4)
            _last[host] = at
        time.sleep(max(0, at - time.time()))
        r = httpx.get(url, headers=HEADERS, timeout=30, follow_redirects=False, **kw)
        hops = 0
        while r.is_redirect and hops < 5:
            nxt = str(r.next_request.url)
            _check_url(nxt)
            r = httpx.get(nxt, headers=HEADERS, timeout=30, follow_redirects=False)
            hops += 1
        if r.status_code == 429 and retry and attempt < 2:
            time.sleep(int(r.headers.get("retry-after", 0) or 0) or 45)
            continue
        r.raise_for_status()
        return r


def search(query: str, court: str | None = "supremecourt", recent: bool = False, retry: bool = True) -> list[dict]:
    """Judgments on Indian Kanoon as [{doc_id, title, url, source}], found through web search.

    The site's own search page asks visitors to prove they are human, so the app does not use it.
    """
    from . import websearch
    where = {"supremecourt": " Supreme Court of India", "highcourts": " High Court"}.get(court or "", "")
    want = f"the newest judgments, {time.localtime().tm_year} first," if recent else "the judgment(s)"
    hits, _ = websearch.run(f"Search for {want} matching:{where} {query}\nRun the searches, then reply only: done.",
                            ["indiankanoon.org"], max_uses=2)
    out = {}
    for h in hits:
        m = re.match(r"^https://indiankanoon\.org/doc(?:fragment)?/(\d+)/", h["url"])
        if m:
            title = re.sub(r"\s*-\s*Indian Kanoon.*$", "", h["title"])
            out.setdefault(m.group(1), {"doc_id": m.group(1), "title": title, "url": f"{IK}/doc/{m.group(1)}/", "source": ""})
    return list(out.values())


def find_judgment(case: dict) -> dict | None:
    """Pick the result whose title has every `must` word and (if given) the exact date. No guessing."""
    q = " ".join(case["must"])
    for res in search(q, court=case.get("court", "supremecourt")):
        t = res["title"].lower()
        if all(w in t for w in case["must"]) and (not case.get("date") or case["date"].lower() in t):
            return res
    return None
