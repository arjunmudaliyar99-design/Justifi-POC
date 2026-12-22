"""New judgments from Indian Kanoon's public RSS feeds: free, and works without the Claude API."""
import html
import logging
import re

import httpx
from bs4 import BeautifulSoup

from . import scraper

COURTS = ["supremecourt", "bombay", "kolkata", "kolkata_app", "delhi"]
NEED = 3  # different topic words a judgment's title and opening lines must contain
COMMON = {"act", "section", "court", "high", "supreme", "state", "india", "case", "order"}

log = logging.getLogger(__name__)


def latest(courts: list[str] = COURTS) -> list[dict]:
    out = {}
    for court in courts:
        url = f"{scraper.IK}/feeds/latest/{court}/"
        try:
            page = scraper._polite_get(url, retry=False).text
        except httpx.HTTPError:
            log.warning("Feed unavailable: %s", url)
            continue
        for item in re.findall(r"<item>(.*?)</item>", page, re.S):
            def field(tag):
                m = re.search(rf"<{tag}>(.*?)</{tag}>", item, re.S)
                return BeautifulSoup(html.unescape(html.unescape(m.group(1))), "html.parser").get_text(" ", strip=True) if m else ""
            m = re.search(r"https://indiankanoon\.org/doc/(\d+)/", item)
            if m:
                out.setdefault(m.group(1), {"doc_id": m.group(1), "title": field("title"), "url": m.group(0), "source": "",
                                            "text": field("description")})
    return list(out.values())


def _words(text: str) -> set[str]:
    return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2} - COMMON


def matching(topic: str, items: list[dict]) -> list[dict]:
    """Items sharing at least NEED topic words, closest first."""
    want = _words(topic)
    scored = [(len(want & _words(i["title"] + " " + i["text"])), i) for i in items]
    return [i for n, i in sorted(scored, key=lambda x: -x[0]) if n >= NEED]
