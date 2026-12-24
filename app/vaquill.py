"""Vaquill's search over Indian judgments. Needs VAQUILL_API_KEY in .env. Results are shown with a credit to Vaquill."""
import os

import httpx

BASE = "https://api.vaquill.ai"


def enabled() -> bool:
    return bool(os.getenv("VAQUILL_API_KEY", "").strip())


def _headers() -> dict:
    return {"Authorization": "Bearer " + os.getenv("VAQUILL_API_KEY", "").strip()}


def _client() -> httpx.Client:
    return httpx.Client(base_url=BASE, headers=_headers(), timeout=20)


def search(query: str, limit: int = 8) -> list[dict]:
    with _client() as c:
        r = c.get("/api/v1/in/cases/search", params={"q": query[:500], "limit": limit})
    r.raise_for_status()
    return [{"title": d.get("title") or "", "court": (d.get("court") or {}).get("name", ""), "date": d.get("decisionDate") or "",
             "text": " ".join((d.get("snippet") or "").split()), "url": f"vaquill:{d['caseId']}"}
            for d in r.json().get("data") or [] if d.get("caseId")]
