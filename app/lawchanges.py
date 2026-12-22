"""New amendments, replaced sections and commencement dates, found by web search.

Found entries are leads: each has its source link and stays marked "confirm". The hand-checked table is in statutes.py.
"""
from datetime import date, datetime
from pathlib import Path

from . import store, websearch

STATE = Path(__file__).resolve().parent.parent / "data" / "lawchanges.json"
SITES = ["indiacode.nic.in", "egazette.gov.in", "prsindia.org", "pib.gov.in", "livelaw.in", "scconline.com",
         "verdictum.in", "barandbench.com", "latestlaws.com"]
KEEP = 100

PROMPT = """Today is {today}. Search for changes to Indian statute law in the last 12 months, or notified to start in the next 12:
Acts or sections replaced, amended or struck down, and commencement notifications. Cover central Acts and major State Acts
across criminal, civil procedure, commercial, insolvency, consumer, property and tenancy, labour, tax, family, motor vehicles
and data protection law. Use a different query for each group.
Then list each change the results clearly support, newest first, at most 15, one per line, exactly like this:
CHANGE | <url copied from the results> | <Act and section affected> | <what it is now, in under 20 words> | <date in force, YYYY-MM-DD> | <subject>
Leave out Bills not yet passed, and anything whose date in force the results do not state."""


def refresh() -> None:
    hits, text = websearch.run(PROMPT.format(today=date.today().isoformat()), SITES, max_uses=8)
    links = {h["url"] for h in hits}
    state = store.read(STATE, {"found": []})
    known = {(r["old"].lower(), r["from"]) for r in state["found"]}
    new = []
    for line in text.splitlines():
        p = [x.strip().strip("<>") for x in line.split("|")]
        if len(p) != 6 or not p[0].endswith("CHANGE") or p[1] not in links:
            continue
        try:
            date.fromisoformat(p[4])
        except ValueError:
            continue
        if (p[2].lower(), p[4]) not in known:
            known.add((p[2].lower(), p[4]))
            new.append({"url": p[1], "old": p[2], "new": p[3], "from": p[4], "topic": p[5], "confirm": True,
                        "found_on": date.today().isoformat()})
    found = sorted(new + state["found"], key=lambda r: r["from"], reverse=True)[:KEEP]
    store.write(STATE, {"found": found, "last_checked": datetime.now().isoformat(timespec="seconds")})


def listing() -> dict:
    return {"last_checked": None} | store.read(STATE, {"found": []})
