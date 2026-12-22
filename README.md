# Justifi Research (POC)

Answers any Indian legal question from real sources (retrieval-augmented generation):
1. **Search** court and legal sites with Claude's web search. Links come only from real results.
2. **Read** the judgments and statutes into the source library. News sites are linked, not copied.
3. **Retrieve** the best passages (BM25) and **write** the answer from them.
4. **Check** in code: quotes must match the source word for word, or they are dropped. Points with no source are marked.

Automatic, once a day while the app runs: new judgments for followed topics, and law changes. Each run uses API credit;
set `JUSTIFI_AUTO_IMPORT=off` in `.env` to stop it. `JUSTIFI_ANSWER_MODEL` sets a stronger model for writing answers.
Indian Kanoon's own search page blocks automated tools, so the app does not use it.

Written answers are saved in `data/answers.json` (not in git) and reopen without using the API. If the Claude API is
unavailable (for example, out of credit) and `OPENROUTER_API_KEY` is set in `.env`, a free OpenRouter model drafts the answer from
saved sources only; it is marked as a draft and never replaces a full saved answer. `JUSTIFI_BACKUP_MODELS` changes the models. Free models may
keep what they are sent: enter no client details. If they fail too, the closest saved passages are shown. Without the Claude API, the
daily import takes new judgments on your topics from Indian Kanoon's RSS feeds; law changes and landmark cases wait for Claude.

Screens: **Ask a question** · **Source library** · **Latest updates** · **Law changes** · **Check an AI answer**.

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
Open http://127.0.0.1:8000 → type a question → **Get answer** (2 to 4 minutes).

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
| `app/research.py` | Answer pipeline: search, read, retrieve, write, check |
| `app/websearch.py` | Web search limited to named legal sites |
| `app/autoimport.py`, `app/lawchanges.py` | Daily import and law-change search |
| `app/engine.py` | Pipeline: extract → check → rewrite; scoring |
| `app/statutes.py` | Law-change table, procedural vs substantive date rule |
| `app/library.py` | Source library, passage splitting, quote matching |
| `app/scraper.py` | Fetch one judgment by URL, rate-limited, follows robots.txt |
| `app/issues.py` | Starter topics, plus any the user adds |
| `app/updates.py` | Latest-judgments feed with NEW flags |
| `app/main.py` | FastAPI routes |
| `static/index.html` | The whole UI |
| `scripts/import_issues.py` | One-off import of the issue judgments |
| `data/library.json` | The saved judgments |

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
