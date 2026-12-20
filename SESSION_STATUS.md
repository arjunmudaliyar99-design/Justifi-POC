# Session status: Justifi POC (for continuing on another machine)

Last updated: 20 Dec 2026 · Owner: Arjun · Taking over: Rajalingam · Client meeting: **Mon 21 Dec 2026, 10:00 IST**
(Rohit Patt, Sandipan Basu). Read this first, then `HANDOVER.md` (detail) and `README.md` (setup).

## 1. Background (where this started)
- Input: *Justifi POC handover.pdf* (18–19 Dec discussion). Justifi's own AI/RAG produced research answers to
  11 Indian legal issues; Rajalingam's review found 6 publication blockers, 4 major and 1 minor fix, 42 corrections
  (stale law, missing SC authority, paraphrased "verbatim" quotes).
- Recommendation agreed: **don't fine-tune first; add a verification layer on top of their RAG**, prove it with
  a measured before/after.

## 2. What was built: "Justifi Verify" (Python / FastAPI / single-page UI)
Repo: https://github.com/arjunmudaliyar99-design/Justifi-POC (public, branch `main`, 3 commits + this file)

Pipeline: **Extract** citations with Claude Haiku 5.5 (effort high) → **Check** in plain code → **Rewrite** clean
answer from checked material only.

| Screen | Does |
|---|---|
| Verify an answer | Findings (outdated / unverified / warning / ok), trust score, clean rewritten answer |
| Source library | 19 real judgments; import by link (court sites only), PDF upload or paste |
| Latest updates | 10 newest judgments per issue from Indian Kanoon, NEW flags, last-checked time, one-click import |
| Law changes | 14-row table: IPC→BNS, CrPC→BNSS, Evidence→BSA, MV Act s.149→150, DPDP commencement |

Key accuracy rules: IPC follows offence date; CrPC/Evidence follow filing date ("Depends on filing date");
no invented paragraph numbers (real number or exact-passage link); import only on exact party names + date.

## 3. Verified state (all tested 19 Dec)
- Fresh clone from GitHub → setup from README only → works first time.
- `pytest`: **24/24 pass** (offline). `scripts/live_check.py`: **both samples pass** (live API).
- Playwright on all screens: sample 1 caught 8/8 planted errors, 0 false alarms; sample 2 correct on dates.
- Security review fixed: scraper host allowlist + redirect checks (SSRF); `X-Justifi` header on writes (CSRF).

Library by issue: 1 Siddharam Mhetre · 2 Bina Devi Binani, Santimoyee Roy (Cal HC) · 3 Kashish Park, Bhupesh
Sankhe, Darshan Mandir (Bom HC) · 4 SMS Pharma v. Neeta Bhalla · 5 Satyawati Tondon · 6 Vidya Drolia, SBI General
v. Krish Spinning · 7 Swaran Singh · 8 Puttaswamy · 9 Mobilox · 10 IMA v. Shantha, Jacob Mathew, Pioneer Urban ·
11 Arnesh Kumar, Satender Kumar Antil, Shivangi Bansal.

## 4. Open items (priority order)
1. **Run Justifi's 11 original answers** through Verify and compare with Rajalingam's 42 corrections (catch rate,
   misses, wrong flags). Blocked on the PDF `Legal_Research_Compilation_11_Issues.pdf`: it was never on Arjun's
   laptop. Rajalingam's revised doc (claude.ai artifact WNrCuLWKk2EbdxAMpcsGn9) is not shared with Arjun's account.
2. Confirm the two "confirm" rows (MV Act s.150 date, DPDP commencement 13 May 2027) on India Code / eGazette.
3. Advocate sign-off: issue 2 & 3 judgments (HC decisions, not landmarks); Shivangi Bansal is the final judgment.
4. Not imported (no exact match): Mohammed Ibrahim v. State of Bihar, Ashoke Mal Bafna, Standard Chartered v. Noble Kumar.
5. Before the meeting: click "Check now" on Latest updates for the issues you will demo.
6. Not built: CNR case tracking (eCourts has captchas, no API; needs a licensed source).

## 5. People, access, decisions
- Rajalingam (GitHub `RajalingamMuthiah`) invited as collaborator; handover WhatsApp sent; API key sent separately.
- GitHub on Arjun's laptop: default account `Arjun-Baro` (read-only on this repo); pushes use
  `arjunmudaliyar99-design` (`gh auth switch --hostname github.com --user arjunmudaliyar99-design`).
- **API key is never committed.** Put it in `.env` (copy `.env.example`). The key pasted in the chat on 19 Dec
  should be revoked in the Anthropic Console if not already done.
- Repo kept **public** by Arjun's choice (it is client work: switch to private if Justifi asks).
- Model choice: cheapest (Haiku 5.5) by Arjun's request; accuracy rests mainly on code checks. Change in `.env`.
- Scraping Indian Kanoon throttles (429) and its terms restrict scraping: POC only; production needs a licensed API.

## 6. Continue on another laptop
```powershell
git clone https://github.com/arjunmudaliyar99-design/Justifi-POC.git
cd Justifi-POC
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env        # add the API key
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m uvicorn app.main:app --port 8000   # open http://127.0.0.1:8000
```
To resume with Claude: open the cloned folder in Claude Code and say
"Read SESSION_STATUS.md and HANDOVER.md, then continue with open item 1."

## 7. Don't say to the client
"100% accurate", "fully verified" or "real-time". Say: exact for what it checks, flags everything else as
unverified, update data can lag ("last checked" shown).
