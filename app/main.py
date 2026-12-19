from pathlib import Path

import anthropic
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from fastapi import FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import engine, library, scraper, statutes, updates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
app = FastAPI(title="Justifi Verify")
@app.middleware("http")
async def same_origin_only(request, call_next):
    """CSRF guard: changes must come from this app's own page (custom header forces a CORS preflight,
    which we never allow), so another website can't add or delete library entries."""
    from fastapi.responses import JSONResponse
    if request.method in ("POST", "PUT", "DELETE") and request.headers.get("x-justifi") != "1":
        return JSONResponse({"detail": "Request blocked: must come from the Justifi Verify page."}, status_code=403)
    return await call_next(request)


app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


class VerifyIn(BaseModel):
    answer: str


@app.get("/")
def home():
    return FileResponse(ROOT / "static" / "index.html")


@app.post("/api/verify")
def verify(body: VerifyIn):
    if len(body.answer.strip()) < 50:
        raise HTTPException(400, "Paste a full research answer (at least a paragraph).")
    try:
        return engine.run(body.answer)
    except anthropic.AuthenticationError:
        raise HTTPException(401, "The Claude API key was rejected. Check ANTHROPIC_API_KEY in .env.")
    except anthropic.RateLimitError:
        raise HTTPException(429, "Rate limited by the Claude API. Wait a minute and retry.")
    except anthropic.APIStatusError as e:
        raise HTTPException(502, f"Claude API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        raise HTTPException(503, "Could not reach the Claude API. Check the internet connection.")


@app.get("/api/library")
def get_library():
    return library.listing()


@app.post("/api/library")
async def add_source(title: str = Form(...), court: str = Form(""), year: str = Form(""),
                     citation: str = Form(""), text: str = Form(""), file: UploadFile | None = File(None)):
    if file and file.filename:
        raw = await file.read()
        text = library.pdf_to_text(raw) if file.filename.lower().endswith(".pdf") else raw.decode("utf-8", "ignore")
    if len(text.strip()) < 100:
        raise HTTPException(400, "No usable text. Upload a text-based PDF or paste the judgment text.")
    return library.add(title, court, year, citation, text)


class UrlIn(BaseModel):
    url: str
    citation: str = ""
    issue: int | None = None


@app.post("/api/library/url")
def add_from_url(body: UrlIn):
    import httpx
    try:
        d = scraper.fetch(body.url.strip())
    except ValueError as e:
        raise HTTPException(400, str(e))
    except httpx.HTTPError as e:
        raise HTTPException(502, f"Could not fetch that page: {e}")
    if len(d["text"].strip()) < 300:
        raise HTTPException(422, "Fetched the page but found no judgment text (it may need a login or captcha).")
    if library.has_url(body.url.strip()):
        raise HTTPException(409, "That judgment is already in the library.")
    return library.add(d["title"], d["court"], d["year"], body.citation, d["text"], issue=body.issue, url=body.url.strip(), blocks=d.get("blocks"))


@app.delete("/api/library/{doc_id}")
def delete_source(doc_id: str):
    library.remove(doc_id)
    return {"ok": True}


@app.get("/api/laws")
def laws():
    return statutes.table()


@app.get("/api/sample")
def sample():
    return {"answer": (ROOT / "samples" / "sample_answer.txt").read_text(encoding="utf-8")}


@app.get("/api/updates")
def updates_overview():
    return updates.overview()


@app.post("/api/updates/{issue_id}")
def updates_check(issue_id: int):
    import httpx
    try:
        return updates.check(issue_id)
    except StopIteration:
        raise HTTPException(404, "No such issue.")
    except httpx.HTTPStatusError as e:
        code = e.response.status_code
        raise HTTPException(503 if code == 429 else 502,
                            "The source site is rate-limiting us. Try again in a minute." if code == 429 else f"Source site error {code}.")
    except httpx.HTTPError:
        raise HTTPException(503, "Could not reach the source site.")
