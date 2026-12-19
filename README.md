# Justifi Verify (POC)

Checks an AI-generated Indian legal research answer in three steps:
1. **Extract** every section, case and quote (Claude Haiku 5.5, structured output).
2. **Check** them in code, not AI: law-change table (IPC→BNS, CrPC→BNSS…, with dates), a source library of real
   judgments (quotes fuzzy-matched to the exact passage), and marketing text.
3. **Rewrite** into a clean answer that uses only what was checked; anything unverified is labelled, never quoted.

Screens: **Verify an answer** · **Source library** (import by link, upload PDF, paste) · **Latest updates**
(newest judgments per issue) · **Law changes**.

## Setup (first time, Windows)
```powershell
git clone https://github.com/arjunmudaliyar99-design/Justifi-POC.git
cd Justifi-POC
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env        # then open .env and paste your Anthropic API key
```
Python 3.11+. Get a key at console.anthropic.com → API keys. **Never commit `.env`.**

## Run
```powershell
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```
Open http://127.0.0.1:8000 → **Load sample** → **Run check**.

## Test
```powershell
.venv\Scripts\python -m pytest -q              # offline, no key
.venv\Scripts\python -m scripts.live_check     # live, uses the API
```
Full handover, troubleshooting and how to extend: **HANDOVER.md**.

Model and effort live in `.env` (`JUSTIFI_MODEL`, default `claude-haiku-5-5`; `JUSTIFI_EFFORT`, default `high`).

## Code map
| File | What it does |
|---|---|
| `app/engine.py` | Pipeline: extract → check → rewrite; scoring |
| `app/statutes.py` | Law-change table, procedural vs substantive date rule |
| `app/library.py` | Source library, passage splitting, quote matching |
| `app/scraper.py` | Fetch one judgment by URL; Indian Kanoon search (rate-limited) |
| `app/issues.py` | The 11 issues: judgments to import + update-feed topics |
| `app/updates.py` | Latest-judgments feed with NEW flags |
| `app/main.py` | FastAPI routes |
| `static/index.html` | The whole UI |
| `scripts/import_issues.py` | One-off import of the issue judgments |
| `data/library.json` | 19 judgments already imported (ready to use) |

## Rules that matter for accuracy
- **Substantive vs procedural:** IPC follows the offence date; CrPC/Evidence follow the filing date
  (BNSS s.531 savings), so pre-July-2024 facts get "Depends on filing date", not a green tick.
- **No invented paragraph numbers:** Indian Kanoon strips most judgments' own numbering. A quote shows "para N"
  only when the passage itself starts with N; otherwise an "Open source" link to the exact passage (`#p_12`).
- **No guessing on import:** a judgment is imported only when party names *and* the exact judgment date match.
- "Found in library" proves a judgment exists, not that it supports the proposition: that needs an advocate.

## Limits
- Law-change table covers priority sections only; rows marked "confirm" need checking on India Code / eGazette.
- Scraping: one request per 4 s with back-off. Indian Kanoon throttles (HTTP 429) on bulk use and its terms
  restrict scraping: production should use a licensed API (Indian Kanoon API / eCourtsIndia).
- Latest updates is never real-time; always read "last checked".
