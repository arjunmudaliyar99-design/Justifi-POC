"""Latest-judgments feed per issue: newest results from all courts, with NEW flags and last-checked time."""
import json
from datetime import datetime
from pathlib import Path

from . import issues, library, scraper

STATE = Path(__file__).resolve().parent.parent / "data" / "updates.json"


def _load() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def _save(s: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")


def overview() -> list[dict]:
    state, lib = _load(), library.listing()
    out = []
    for i in issues.ISSUES:
        st = state.get(str(i["id"]), {})
        out.append({"id": i["id"], "title": i["title"], "topic": i["topic"],
                    "in_library": sum(d.get("issue") == i["id"] for d in lib),
                    "last_checked": st.get("last_checked"),
                    "results": [r | {"imported": library.has_url(r["url"])} for r in st.get("results", [])]})
    return out


def check(issue_id: int) -> dict:
    issue = issues.get(issue_id)
    state = _load()
    st = state.get(str(issue_id), {"seen": []})
    first_run = not st.get("last_checked")
    results = scraper.search(issue["topic"], court="judgments", recent=True)[:10]
    for r in results:
        r["new"] = (not first_run) and r["doc_id"] not in st["seen"]
    st["seen"] = sorted(set(st["seen"]) | {r["doc_id"] for r in results})
    st["results"] = results
    st["last_checked"] = datetime.now().isoformat(timespec="minutes")
    state[str(issue_id)] = st
    _save(state)
    return next(o for o in overview() if o["id"] == issue_id) | {"first_run": first_run}
