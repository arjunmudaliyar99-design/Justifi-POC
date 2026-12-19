# Handover: Justifi Verify POC → Rajalingam

From: Arjun · Date: 19 Dec 2026 · Client meeting: Mon 21 Dec 2026, 10:00 IST (Rohit Patt, Sandipan Basu)

## 1. What this is
A working proof of concept for the recommendation in the Justifi POC handover: **don't fine-tune first; add a
verification layer on top of Justifi's RAG output.** It takes an AI research answer and returns:
- a findings list (outdated law, unverified cases, misquoted text, marketing text),
- a trust score and verdict,
- a clean rewritten answer that uses only checked material.

Setup and run: see `README.md` (Windows) or §11 (Mac/Linux). Takes about 5 minutes.
Fresh-clone test on 19 Dec: clone → install → run worked first time with only the README.

## 2. Status
| Area | State |
|---|---|
| Verify pipeline (extract → check → rewrite) | Working, tested live |
| Automated tests | 24 offline tests (`pytest`) + live end-to-end check (`scripts/live_check.py`), all passing |
| Law-change table (14 rows) | Working. MV Act s.150 and DPDP commencement marked **confirm** |
| Source library | 19 judgments, all 11 issues covered (see §4) |
| Import by link / PDF / paste | Working, tested |
| Latest updates (newest judgments per issue) | Working, tested |
| **Run of Justifi's 11 original answers** | **Not done**: the PDF (`Legal_Research_Compilation_11_Issues.pdf`) was not available. Do this first (§5) |
| Case tracking by CNR (eCourts) | Not built. eCourts has captchas and no API; needs a licensed source |

## 3. Test results so far (Playwright, end to end, 19 Dec)
- **Sample 1** (`samples/sample_answer.txt`, 2025 facts, 8 planted errors): all 8 caught, 0 false alarms.
- **Sample 2** (`samples/sample_answer_2.txt`, 2023 facts): IPC correctly accepted; CrPC flagged
  "Depends on filing date"; real Arnesh Kumar quote verified with a link to the exact passage.
- **MOFA answer:** real case and quote verified; invented case "Mehta Towers v. Shah Builders" flagged.
- Library (duplicates, bad links, paste, remove), Updates (11 issues, saved state, no false NEW), error handling: all pass.

Bugs found and fixed during testing (worth knowing):
1. CrPC was marked "still governs" for 2023 facts. Wrong: procedure follows the filing date. Fixed.
2. Early "para 43" references were page-block numbers, not judgment paragraphs. Now: real number or exact-passage link only.
3. Search with the date in the query returned nothing; now matches the date locally.
4. Same Act under two names counted twice (MOFA). Fixed with name normalisation.

## 4. Library contents
| Issue | Judgments (SC unless stated) |
|---|---|
| 1 | Siddharam Satlingappa Mhetre (2010) |
| 2 | Bina Devi Binani (Cal HC, 2015) · Santimoyee Roy (Cal HC, 2026) |
| 3 | Kashish Park Realty (Bom HC, 2020) · Bhupesh Gajanan Sankhe (Bom HC, 2024) · Darshan Mandir CHS (Bom HC, 2026) |
| 4 | S.M.S. Pharmaceuticals v. Neeta Bhalla (2005) |
| 5 | Satyawati Tondon (2010) |
| 6 | Vidya Drolia (2020) · SBI General v. Krish Spinning (2024) |
| 7 | Swaran Singh (2004) |
| 8 | K.S. Puttaswamy (2017) |
| 9 | Mobilox v. Kirusa (2017) |
| 10 | IMA v. V.P. Shantha (1995) · Jacob Mathew (2005) · Pioneer Urban Land (2019) |
| 11 | Arnesh Kumar (2014) · Satender Kumar Antil (2022) · Shivangi Bansal (2025, date not pinned: confirm final judgment) |

Not found by the importer (no exact title match, so not guessed): Mohammed Ibrahim v. State of Bihar,
Ashoke Mal Bafna v. Upper India Steel, Standard Chartered v. Noble Kumar. Add by link if needed.
Issues 2 and 3 are High Court decisions, not landmarks: an advocate should confirm they are the right authorities.

## 5. Your next steps, in order
1. **Run the 11 original answers.** Paste each answer from Justifi's PDF into Verify. Record findings per issue.
2. **Compare with your 42 corrections.** For each correction: did the tool catch it (yes / no / partly)? For each tool
   flag: is it right? This gives the tool's real catch rate and false-alarm rate against an expert review: the
   number to show Justifi.
3. **Close gaps found in step 2.** Typical fixes: add a row to `REPLACED` / `COMMENCEMENT` in `app/statutes.py`
   (e.g. DPDP s.6(9)→6(10) citation point); import missing judgments by link.
4. **Clear the "confirm" rows** against India Code / eGazette.
5. **Before Monday:** click "Check now" on Latest updates for the issues you'll show.

## 6. Demo script (10 minutes)
1. Verify → Load sample → Run check. Show score 19 and the 6 blockers; open Findings; show the clean answer.
2. Paste sample 2: show "Correct for these facts" vs "Depends on filing date" (the precision point).
3. Click "Open source" on the verified quote: lands on the exact sentence in the judgment.
4. Latest updates → Check now on one issue: newest judgments, including SC daily orders.
5. Close with limits (README "Limits") and the ask: access to their RAG output, model/fallback details, scope, budget.

## 7. What not to say
- Not "fully verified" or "100% accurate": it is exact for what it checks, and labels everything else as unverified.
- Not real-time: updates and case data lag; always show "last checked".
- Scraping is a POC convenience; production needs a licensed API and a legal check of terms of use.

## 8. How to test it yourself
Run both after any change. Both pass as of 19 Dec (24/24 offline; 2/2 live).

```powershell
.venv\Scripts\python -m pytest -q              # offline, no key, ~15 s: every deterministic check + security
.venv\Scripts\python -m scripts.live_check     # live, uses the API (a few cents): both samples end to end
```
Then click through the app: Verify (Load sample → Run check), Library (import a link), Latest updates
(Check now on one issue), Law changes. Expected results are in §3.

**One accuracy caveat to keep in mind when you measure the catch rate:** step 1 (finding the sections, cases and
quotes in an answer) is done by the AI model. Everything after that is exact code. If the model misses a citation,
that citation is never checked: it is a miss, not a false "verified". When you compare against your 42
corrections, note whether each miss happened at extraction (model didn't list it) or at checking (table/library
gap). `live_check` can occasionally vary on reruns for the same reason: rerun once before debugging.

## 9. How to extend
| To… | Do this |
|---|---|
| Add a law change | Add a row to `REPLACED` (or `COMMENCEMENT`) in `app/statutes.py`; add a test in `tests/test_checks.py` |
| Add a procedural act | Add it to `PROCEDURAL` in `app/statutes.py` (follows filing date, not offence date) |
| Add a judgment | Library → Import from link (court sites only), or add to `app/issues.py` and run `python -m scripts.import_issues` |
| Allow another court site | Add the domain to `ALLOWED_HOSTS` in `app/scraper.py` |
| Change model / effort | `.env`: `JUSTIFI_MODEL`, `JUSTIFI_EFFORT` (e.g. `claude-sonnet-5-5` if Haiku misses citations) |
| Change prompts | `EXTRACT_PROMPT`, `REWRITE_PROMPT` in `app/engine.py`, then run `live_check` |

## 10. Troubleshooting
| Symptom | Fix |
|---|---|
| "The Claude API key was rejected" | Key missing or wrong in `.env`. Must be an API key (`sk-ant-api…`). Restart the server after editing `.env` |
| `address already in use` / port 8000 busy | Another server is running: close it, or use `--port 8001` |
| Page doesn't load at `localhost:8000` | Use `http://127.0.0.1:8000` (server listens on IPv4 only) |
| "The source site is rate-limiting us" | Indian Kanoon throttles bulk use (HTTP 429). Wait a minute; don't loop imports |
| "Only court and judgment sites can be imported" | By design (security). Add the domain to `ALLOWED_HOSTS` if it is a genuine court site |
| "Request blocked: must come from the Justifi Verify page" | You called a write API without the `X-Justifi: 1` header (security guard). Use the UI, or add the header |
| Code changes don't show | The server doesn't auto-reload: stop it (Ctrl+C) and start again, or add `--reload` |

## 11. Setup on Mac / Linux
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env            # add your key
.venv/bin/python -m uvicorn app.main:app --port 8000
.venv/bin/python -m pytest -q
```

## 12. Access and secrets
- **API key:** not in the repo. Create your own at console.anthropic.com and put it in `.env`
  (see `.env.example`), or get one from Arjun directly, never over a public channel.
- Model: Claude Haiku 5.5 at effort `high` (cheapest; accuracy comes mainly from code checks). Change in `.env`.
- Data: `data/library.json` (judgments) and `data/updates.json` (feed state) are committed so you start ready.
