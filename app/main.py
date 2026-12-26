import threading
from datetime import timedelta
from contextlib import asynccontextmanager
from pathlib import Path

import anthropic
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi import FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from . import answers, autoimport, chat, courts, engine, issues, lawchanges, library, own_cases, proof, research, scraper, statutes, updates  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@asynccontextmanager
async def lifespan(_app):
    autoimport.start_background()
    threading.Thread(target=research.warm_up, daemon=True).start()
    yield


app = FastAPI(title="Justifi Verify", lifespan=lifespan)
# Other host names are refused, so a web page can't reach this app by pointing its own domain at this computer.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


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
    return FileResponse(ROOT / "static" / "index.html", headers={"Cache-Control": "no-cache"})  # else browsers keep an old page after an update


class QuestionIn(BaseModel):
    question: str


@app.post("/api/research")
def research_start(body: QuestionIn):
    q = body.question.strip()
    if len(q) < 15:
        raise HTTPException(400, "Write the question in a full sentence, with the key facts.")
    if len(q) > 6000:
        raise HTTPException(400, "Please shorten the question to under 6,000 characters.")
    if autoimport.enabled() and courts.due(timedelta(minutes=10)):  # alongside the question; it does not wait for this
        threading.Thread(target=courts.run, daemon=True).start()
    return {"id": research.start(q)}


@app.get("/api/research/{job_id}")
def research_status(job_id: str):
    job = research.job(job_id)
    if not job:
        raise HTTPException(404, "That answer is no longer available. Please ask again.")
    return job


@app.post("/api/passages")
def saved_passages(body: QuestionIn):
    return research.passages_only(body.question[:6000])


class ProofIn(BaseModel):
    url: str
    quote: str = ""
    para: str = ""
    text: str = ""
    wait: bool = True


@app.post("/api/proof")
def show_proof(body: ProofIn):
    return proof.make(body.url, body.quote, body.para, body.text[:4000], body.wait)


@app.get("/api/proof/{key}")
def proof_picture(key: str):
    f = proof.image(key)
    if not f:
        raise HTTPException(404, "That picture is no longer available. Open the citation again.")
    return FileResponse(f, media_type="image/png")


@app.get("/api/proof/{doc}/pdf")
def proof_pdf(doc: str):
    f = proof.pdf_file(doc)
    if not f:
        raise HTTPException(404, "There is no court PDF for this judgment.")
    return FileResponse(f, media_type="application/pdf", headers={"X-Content-Type-Options": "nosniff"})


@app.get("/api/proof/{doc}/{number}")
def proof_page(doc: str, number: int):
    page = proof.page_picture(doc, number)
    if not page:
        raise HTTPException(404, "That page is not available.")
    return Response(page, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/answers")
def saved_answers():
    return answers.listing()


@app.get("/api/answers/{answer_id}")
def saved_answer(answer_id: str):
    a = answers.get(answer_id)
    if not a:
        raise HTTPException(404, "That saved answer no longer exists.")
    return research.tidy_saved(a)


@app.post("/api/answers/{answer_id}/chat")
def ask_more(answer_id: str, body: QuestionIn):
    q = body.question.strip()
    if not q:
        raise HTTPException(400, "Type your follow-up question first.")
    if len(q) > 6000:
        raise HTTPException(400, "Please keep the follow-up under 6,000 characters.")
    if not answers.get(answer_id):
        raise HTTPException(404, "That saved answer no longer exists.")
    return {"id": chat.start(answer_id, q)}


@app.delete("/api/answers/{answer_id}")
def remove_answer(answer_id: str):
    answers.remove(answer_id)
    return {"ok": True}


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


@app.get("/api/own-cases")
def own_case_list():
    return own_cases.listing()


@app.post("/api/own-cases")
def add_own_case(file: UploadFile = File(...)):
    try:
        return own_cases.add(file.filename or "", file.file.read(own_cases.MAX_FILE + 1))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/own-cases/{doc_id}")
def remove_own_case(doc_id: str):
    own_cases.remove(doc_id)
    return {"ok": True}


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
    return {"checked": statutes.table(), **lawchanges.listing()}


@app.get("/api/sample")
def sample():
    return {"answer": (ROOT / "samples" / "sample_answer.txt").read_text(encoding="utf-8")}


@app.get("/api/autoimport")
def autoimport_status():
    return autoimport.status()


@app.post("/api/autoimport")
def autoimport_now():
    threading.Thread(target=autoimport.run_once, daemon=True).start()
    return {"ok": True}


@app.get("/api/courts")
def courts_status():
    return courts.status()


@app.post("/api/courts")
def courts_now():
    threading.Thread(target=courts.run, daemon=True).start()
    return {"ok": True}


@app.get("/api/updates")
def updates_overview():
    return updates.overview()


class TopicIn(BaseModel):
    topic: str


@app.post("/api/topics")
def add_topic(body: TopicIn):
    if not 5 <= len(body.topic.strip()) <= 200:
        raise HTTPException(400, "Describe the topic in 5 to 200 characters.")
    topic = issues.add(body.topic.strip())
    threading.Thread(target=autoimport.import_topic, args=(topic,), daemon=True).start()
    return topic


@app.post("/api/updates/{issue_id}")
def updates_check(issue_id: int):
    import httpx
    try:
        return updates.check(issue_id)
    except StopIteration:
        raise HTTPException(404, "No such issue.")
    except (httpx.HTTPError, anthropic.APIError, ValueError) as e:
        raise HTTPException(502, research.explain(e))
