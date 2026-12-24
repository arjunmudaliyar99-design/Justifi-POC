# Visual Proof Implementation Plan

> Executed in one session, task by task, tests first.

**Goal:** Show highlighted proof beside answers written from Indian Kanoon, Vaquill and the saved library.

**Architecture:** Two small API clients feed the existing library, passage picker and quote check. A proof module turns a citation
into a highlighted page image, or the exact paragraph. The page shows it in a side panel.

**Tech stack:** FastAPI, httpx, pypdfium2, Pillow, anthropic, plain HTML/JS.

**Spec:** `docs/superpowers/specs/2026-12-24-visual-proof-design.md`

## Global constraints
- Keys only in `.env`: `INDIANKANOON_API_TOKEN`, `VAQUILL_API_KEY`. Never logged or returned.
- No web search for answers. If a database fails, continue with the rest and say so in limitations.
- Never guess a highlight. Never call Kanoon or Vaquill text a court copy.
- Credits shown: "Powered by IKanoon", "Legal data by Vaquill AI" (linked).
- Saved answers keep their wording.

## Review focus
- A quote that crosses two PDF pages: both pages are shown.
- A PDF with stray bytes before `%PDF`: still opens.
- A citation with no quote (law and application points): the cited paragraph is shown, or an honest "not located".
- A link that is not in our library: refused, so the proof route cannot fetch arbitrary pages.
- A narrow screen: the panel covers the page and can be closed with the keyboard.

## Tasks
1. **Proof** (`app/proof.py`, `tests/test_proof.py`)
   - `locate(pdf: bytes, text: str) -> list[dict]`: `[{page, rects}]`, `[]` when the exact words are absent.
   - `make(url, quote="", para="", text="") -> dict`: `kind` is `pdf`, `text` or `none`; with `label`, `source_url`, and
     `pages: [{page, of, image, top}]` or `parts: [{text, mark}]`.
   - `image(key: str) -> Path | None`. Routes: `POST /api/proof`, `GET /api/proof/{key}`.
2. **Databases** (`app/kanoon.py`, `app/vaquill.py`, `tests/test_sources.py`)
   - `kanoon.search(query) -> list[dict]` (`tid, title, court, date, cited_by`), `kanoon.document(tid) -> dict` (as `scraper.fetch`),
     `kanoon.court_copy(tid) -> bytes | None`; `vaquill.search(query) -> list[dict]` (`title, court, date, text, url`).
3. **Research flow** (`app/research.py`, `tests/test_research.py`)
   - `plan(question) -> Plan` (search phrases, sections, leading cases); `find(plan) -> (docs, extra passages, notes)`;
     `tidy(text, passages)` removes internal wording. Early text is sent to the page while the answer is written.
4. **Page** (`static/index.html`): Layman Summary, Headnotes / Synopsis, Judgment (Application to Facts), Risks, Next steps,
   Limitations, sources; proof panel with previous / next, Escape to close, and full-source link.
5. **Compare** old and new on the same 5 questions: quote match, authorities, coverage, time, cost.
6. **Verify**: all tests, every screen in a browser at desktop and phone widths, then restart.
