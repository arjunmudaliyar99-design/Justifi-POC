"""New judgments from the courts' own websites: free, official, and no AI is used.

Only lists the courts publish openly are read, slowly, and only where robots.txt allows it.
Pages behind a captcha or a login are never touched.
"""
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

from . import library, scraper, store

SUPREME = "https://www.sci.gov.in/"
LANDMARK = "https://www.sci.gov.in/landmark-judgment-summaries/"  # the few the Supreme Court itself marks as important
DELHI = "https://delhihighcourt.nic.in/web/judgement/fetch-data"
STATE = Path(__file__).resolve().parent.parent / "data" / "courts.json"
EACH_TIME = 8  # judgments read from each court in one check; the rest follow next time
EVERY = timedelta(hours=1)
USED = 3  # passages given to one answer, besides those that rank high in the whole library
WORDS_IN_COMMON = 6
MIN_CHARS = 2000  # shorter files are formal orders or scans
SMALL = {"Of", "And", "The", "Vs", "Through", "On", "In", "By"}

log = logging.getLogger(__name__)
_running = threading.Lock()


def _name(text: str) -> str:
    """Capitals to normal writing: "RAM VS. STATE OF X" becomes "Ram vs State of X"."""
    words = [w[:1].upper() + w[1:].lower() if w.isalpha() or w[-1:] in ".," else w.title() for w in text.split()]
    words = ["vs" if w in ("Vs", "Vs.") else w.lower() if i and w in SMALL else w for i, w in enumerate(words)]
    return re.sub(r"\.{2,}$", "", " ".join(words))


def _item(parties: str, day: datetime, url: str, court: str) -> dict:
    return {"title": f"{_name(parties)} on {day.day} {day:%B}, {day.year}", "url": url, "court": court, "year": str(day.year)}


def is_court(url: str) -> bool:
    return bool(re.match(r"https://(www\.|api\.)?sci\.gov\.in/|https://delhihighcourt\.nic\.in/", url or ""))


def supreme() -> list[dict]:
    """Judgments (not daily orders) on the Supreme Court's home page, newest first, then its landmark judgments."""
    return list({i["url"]: i for page in (SUPREME, LANDMARK) for i in _supreme(page)}.values())


def _supreme(page: str) -> list[dict]:
    out = {}
    for a in BeautifulSoup(scraper._polite_get(page, retry=False).text, "html.parser").select('a[href*="/view-pdf/"]'):
        q = httpx.URL(a["href"]).params
        no, day = q.get("diary_no", ""), q.get("order_date", "")
        row = a.find_parent("tr")
        name = row.select("td")[2] if row and len(row.select("td")) > 2 else a
        parties = re.split(r"\s+-\s+", next(name.stripped_strings, "") if row else name.get_text(" ", strip=True))[0]
        if q.get("type") != "j" or not no.isdigit() or not re.fullmatch(r"\d{4}-\d\d-\d\d", day) or " VS" not in parties.upper():
            continue
        url = f"https://www.sci.gov.in/sci-get-pdf/?diary_no={no}&order_date={day}&type=j&from=latest_judgements_order"
        out.setdefault(url, _item(parties, datetime.fromisoformat(day), url, "Supreme Court of India"))
    return list(out.values())


def delhi() -> list[dict]:
    """The Delhi High Court's list of new judgments, newest first."""
    out = {}
    for row in BeautifulSoup(scraper._polite_get(DELHI, retry=False).text, "html.parser").select("tbody tr"):
        cells, a = [c.get_text(" ", strip=True) for c in row.select("td")], row.select_one("a[href]")
        if len(cells) < 5 or not a or not a["href"].startswith("https://delhihighcourt.nic.in/app/showFileJudgment/"):
            continue
        try:
            day = datetime.strptime(cells[2], "%d %b %Y")
        except ValueError:
            continue
        out.setdefault(a["href"], _item(f"{cells[3]} VS. {cells[4]}", day, a["href"], "Delhi High Court"))
    return list(out.values())


def _load() -> dict:
    return {"last_run": None, "added": [], "errors": [], "skipped": []} | store.read(STATE, {})


def status() -> dict:
    s = _load()
    return {"running": _running.locked(), "last_run": s["last_run"], "added": s["added"], "errors": s["errors"]}


def due(after: timedelta = EVERY) -> bool:
    last = _load()["last_run"]
    return not last or datetime.now() - datetime.fromisoformat(last) >= after


def relevant(query: str, docs: list[dict], have: list[dict]) -> list[dict]:
    """The court-website passages that fit the question best, so a large library does not bury them."""
    from . import research
    asked, seen = set(research._terms(query)), {p["text"] for p in have}
    got = research.retrieve(query, [d for d in docs if is_court(d.get("url", ""))])
    return [p for p in got if p["text"] not in seen and len(asked & set(research._terms(p["text"]))) >= WORDS_IN_COMMON][:USED]


def _read(name: str, listed, skipped: set[str]) -> tuple[list[dict], list[str], str]:
    """One court: the judgments to save, the files that can't be used, and what went wrong."""
    good, bad = [], []
    try:
        items = listed()
        if not items:
            return [], [], f"{name}: the list of new judgments was not found. The website may have changed."
        titles = [d["title"] for d in library.listing()]
        new = [i for i in items if i["url"] not in skipped and not library.has_url(i["url"]) and not library.was_removed(i["url"])
               and not any(t.endswith(i["title"].rsplit(" on ", 1)[1]) and library.same_parties(i["title"].rsplit(" on ", 1)[0], t) for t in titles)]
        for i in new[:EACH_TIME]:
            if not scraper.allowed(i["url"]):
                return good, bad, f"{name}: the website does not allow automatic reading."
            try:
                text = scraper.fetch(i["url"], retry=False)["text"]
            except ValueError:
                text = ""
            if len(text) < MIN_CHARS:
                bad.append(i["url"])
            else:
                good.append(i | {"text": text, "blocks": None})
    except httpx.HTTPError as e:
        log.warning("%s: %s", name, type(e).__name__)
        return good, bad, f"{name}: the website did not answer. It is tried again at the next check."
    return good, bad, ""


def run() -> None:
    """Check both courts side by side. Problems are recorded in status(), never raised."""
    if not _running.acquire(blocking=False):
        return
    try:
        s = _load() | {"added": [], "errors": []}
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(_read, *c, set(s["skipped"])) for c in (("Supreme Court", supreme), ("Delhi High Court", delhi))]
        for job in jobs:
            try:
                good, bad, problem = job.result()
                saved = library.add_many(good) if good else set()
            except Exception:
                log.exception("Court check failed")
                s["errors"].append("One court could not be checked. It is tried again at the next check.")
                continue
            s["added"] += [i["title"] for i in good if i["url"] in saved]
            s["skipped"] += bad
            if problem:
                s["errors"].append(problem)
        s["last_run"] = datetime.now().isoformat(timespec="seconds")
        store.write(STATE, s)
    finally:
        _running.release()
