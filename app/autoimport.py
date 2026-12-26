"""Automatic import: judgments reach the source library without anyone pasting a link.

1. Scheduled: once a day, each followed topic's missing landmark cases and newest judgments (capped per topic).
2. On demand: a case cited in an answer being verified, only when parties and year match exactly one judgment.

Pages the site's robots.txt blocks, and judgments the user removed, are never imported.
Turn the scheduled run off with JUSTIFI_AUTO_IMPORT=off in .env.
"""
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import anthropic
import httpx

from . import courts, feeds, issues, lawchanges, library, research, scraper, store, updates

STATE = Path(__file__).resolve().parent.parent / "data" / "autoimport.json"
MAX_PER_ISSUE = 3       # per run; the rest follow on later runs
EVERY = timedelta(hours=24)
MIN_CHARS = 2000        # shorter pages are adjournments or login pages, not judgments

log = logging.getLogger(__name__)
_run_lock = threading.Lock()


def enabled() -> bool:
    return os.getenv("JUSTIFI_AUTO_IMPORT", "on").strip().lower() not in ("off", "0", "false", "no")


def _load() -> dict:
    empty = {"last_run": None, "added": [], "errors": [], "skipped": [], "landmarks_tried": []}
    return empty | store.read(STATE, {})


def _save(s: dict) -> None:
    store.write(STATE, s)


def status() -> dict:
    s = _load()
    return {"enabled": enabled(), "running": _run_lock.locked(), "last_run": s["last_run"],
            "added": s["added"], "errors": s["errors"]}


def due() -> bool:
    last = _load()["last_run"]
    return not last or datetime.now() - datetime.fromisoformat(last) >= EVERY


def _wanted(url: str) -> bool:
    return not library.has_url(url) and not library.was_removed(url) and scraper.allowed(url)


def _import(hit: dict, issue: int | None, **fetch_opts) -> dict | None:
    """Fetch one judgment into the library; None if the page holds no usable judgment."""
    d = scraper.fetch(hit["url"], **fetch_opts)
    if len(d["text"]) < MIN_CHARS:
        return None
    return library.add(d["title"], d["court"], d["year"], "", d["text"], issue=issue, url=hit["url"], blocks=d.get("blocks"))


def run_once() -> None:
    """One pass over every issue. Problems are recorded in status(), never raised."""
    if not _run_lock.acquire(blocking=False):
        return
    try:
        s = _load() | {"added": [], "errors": []}
        try:
            lawchanges.refresh()
        except Exception as e:
            log.exception("Law change check failed")
            s["errors"].append(f"Law changes: {research.explain(e)}")
        feed = None
        for issue in issues.every():
            try:
                feed = _run_issue(issue, s, feed)
            except Exception as e:  # one bad issue must not stop the others
                log.exception("Import failed for topic %s", issue["id"])
                reason = research.explain(e)
                if reason not in s["errors"]:
                    s["errors"].append(reason)
                if isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 429:
                    s["errors"].append("Stopped early: the source site is rate-limiting us.")
                    break
        s["last_run"] = datetime.now().isoformat(timespec="seconds")
        _save(s)
    finally:
        _run_lock.release()


def _run_issue(issue: dict, s: dict, feed: list[dict] | None = None) -> list[dict] | None:
    """Returns the feed items if they were needed, so the next topic can reuse them."""
    hits = []
    titles = [d["title"].lower() for d in library.listing()]
    for case in issue["cases"]:
        if case["name"] not in s["landmarks_tried"] and not any(all(w in t for w in case["must"]) for t in titles):
            try:
                hit = scraper.find_judgment(case)
            except anthropic.APIError:  # not looked for yet: try again on a later run
                break
            s["landmarks_tried"].append(case["name"])
            if hit:
                hits.append(hit)
    try:
        hits += updates.check(issue["id"])["results"]
    except anthropic.APIError:  # no search without the Claude API: use the courts' free feeds
        if feed is None:
            feed = feeds.latest()
        hits += feeds.matching(issue["topic"], feed)

    added = 0
    for hit in hits:
        if added == MAX_PER_ISSUE:
            break
        if hit["url"] in s["skipped"] or not _wanted(hit["url"]):
            continue
        doc = _import(hit, issue["id"])
        if doc:
            s["added"].append(doc["title"])
            added += 1
        else:
            s["skipped"].append(hit["url"])
    return feed


def import_topic(topic: dict) -> None:
    """Fill a newly added topic straight away instead of waiting for the daily run."""
    try:
        _run_issue(topic, _load())
    except Exception:  # the daily run tries again and reports any problem
        log.exception("First check failed for topic %s", topic["id"])


def import_cited(name: str, citation: str) -> dict | None:
    """Import a cited case only if exactly one judgment matches both parties and the year. No guessing."""
    parties = library.party_words(name)
    m = re.search(r"\b(?:19|20)\d{2}\b", f"{citation} {name}")
    if len(parties) < 2 or not all(parties) or not m:
        return None
    # Law reports often come out the year after the judgment.
    years = {m.group(0), str(int(m.group(0)) - 1)}
    query = " ".join(w for side in parties for w in side)
    hits = [h for h in scraper.search(query, court="judgments", retry=False)
            if library.same_parties(name, h["title"]) and years & set(re.findall(r"\b(?:19|20)\d{2}\b", h["title"]))]
    if len(hits) != 1 or not _wanted(hits[0]["url"]):
        return None
    return _import(hits[0], None, retry=False)


def start_background() -> None:
    def loop():
        while True:
            if courts.due():
                courts.run()
            if due():
                run_once()
            time.sleep(60)
    if enabled():
        threading.Thread(target=loop, name="autoimport", daemon=True).start()
