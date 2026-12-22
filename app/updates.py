"""Latest-judgments feed per issue: newest results from all courts, with NEW flags and last-checked time."""
import re
from datetime import datetime
from pathlib import Path

from . import issues, library, scraper, store

STATE = Path(__file__).resolve().parent.parent / "data" / "updates.json"


def _load() -> dict:
    return store.read(STATE, {})


def _save(s: dict) -> None:
    store.write(STATE, s)


def overview() -> list[dict]:
    state, lib = _load(), library.listing()
    have = {d["url"] for d in lib}
    out = []
    for i in issues.every():
        st = state.get(str(i["id"]), {})
        out.append({"id": i["id"], "title": i["title"], "topic": i["topic"],
                    "in_library": sum(d.get("issue") == i["id"] for d in lib),
                    "last_checked": st.get("last_checked"),
                    "results": [r | {"imported": r["url"] in have} for r in st.get("results", [])]})
    return out


def _decided(r: dict) -> datetime:
    """Judgment date from a title like "A vs B on 8 December, 2026"."""
    m = re.search(r"on (\d{1,2} \w+, \d{4})", r["title"])
    try:
        return datetime.strptime(m.group(1), "%d %B, %Y") if m else datetime.min
    except ValueError:
        return datetime.min


def check(issue_id: int) -> dict:
    issue = issues.get(issue_id)
    results = sorted(scraper.search(issue["topic"], court="judgments", recent=True), key=_decided, reverse=True)[:10]
    state = _load()  # after the slow search, so a check running alongside isn't overwritten
    st = state.get(str(issue_id), {"seen": []})
    first_run = not st.get("last_checked")
    for r in results:
        r["new"] = (not first_run) and r["doc_id"] not in st["seen"]
    st["seen"] = sorted(set(st["seen"]) | {r["doc_id"] for r in results})
    st["results"] = results
    st["last_checked"] = datetime.now().isoformat(timespec="minutes")
    state[str(issue_id)] = st
    _save(state)
    return next(o for o in overview() if o["id"] == issue_id) | {"first_run": first_run}
