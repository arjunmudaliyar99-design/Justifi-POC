"""Indian Kanoon's official API: search, full text, and the court's own copy. Needs INDIANKANOON_API_TOKEN in .env."""
import base64
import binascii
import functools
import os
import re

import httpx

from . import scraper

BASE = "https://api.indiankanoon.org"


def enabled() -> bool:
    return bool(os.getenv("INDIANKANOON_API_TOKEN", "").strip())


def _headers() -> dict:
    return {"Authorization": "Token " + os.getenv("INDIANKANOON_API_TOKEN", "").strip(), "Accept": "application/json"}


@functools.cache  # one shared connection: a new one for each call is slow
def _client() -> httpx.Client:
    return httpx.Client(base_url=BASE, timeout=20)


def _post(path: str, **params) -> dict:
    r = _client().post(path, params=params, headers=_headers())
    r.raise_for_status()
    return r.json()


def _plain(s: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", "", s or "").split())


def search(query: str) -> list[dict]:
    return [{"tid": str(d["tid"]), "title": _plain(d.get("title")), "court": d.get("docsource", ""),
             "date": d.get("publishdate", ""), "cited_by": d.get("numcitedby") or 0}
            for d in _post("/search/", formInput=query, pagenum=0).get("docs", [])]


def document(tid: str) -> dict:
    j = _post(f"/doc/{int(tid)}/")
    if not j.get("doc"):
        raise ValueError("Indian Kanoon returned no text for this document.")
    d = scraper.parse(j["doc"], "")
    title = _plain(j.get("title")) or d["title"]
    return d | {"title": title, "court": j.get("docsource") or d["court"], "year": (j.get("publishdate") or d["year"])[:4]}


def court_copy(tid: str) -> bytes | None:
    """The PDF issued by the court, or None when Indian Kanoon has none (some originals are only web pages)."""
    j = _post(f"/origdoc/{int(tid)}/")
    if "pdf" not in (j.get("Content-Type") or "") or not j.get("doc"):
        return None
    try:
        return base64.b64decode(j["doc"])
    except binascii.Error:
        return None
