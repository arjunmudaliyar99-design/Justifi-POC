"""Live end-to-end test: calls Claude, so it needs ANTHROPIC_API_KEY in .env and costs a few cents.

Run:  .venv\\Scripts\\python -m scripts.live_check

Runs both sample answers through the full pipeline and checks every finding is what it should be.
Use it after any change to prompts, the model, or the checks. Exit code 0 = pass.
"""
import sys
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from app import engine  # noqa: E402

CASES = {
    "sample_answer.txt": {  # 2025 facts, 8 planted errors
        "expect": Counter({"outdated": 5, "ok": 1, "unverified": 1, "warning": 1}),
        "verdict": "6 issue(s) block publication",
    },
    "sample_answer_2.txt": {  # 2023 facts, correct law for its date, real quote
        "expect": Counter({"ok": 3, "warning": 1}),
        "verdict": "Ready for advocate review",
    },
}

failed = 0
for name, want in CASES.items():
    r = engine.run((ROOT / "samples" / name).read_text(encoding="utf-8"))
    got = Counter(f["status"] for f in r["findings"])
    ok = got == want["expect"] and r["verdict"] == want["verdict"]
    failed += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}: score {r['score']}, {r['verdict']}")
    for f in r["findings"]:
        print(f"      [{f['status']:<10}] {f['ref'][:60]}  ->  {f['label']}")
    if not ok:
        print(f"      expected {dict(want['expect'])} / '{want['verdict']}', got {dict(got)}")

print("\nALL PASS" if not failed else f"\n{failed} FAILED (AI extraction can vary: rerun once before debugging)")
sys.exit(1 if failed else 0)
