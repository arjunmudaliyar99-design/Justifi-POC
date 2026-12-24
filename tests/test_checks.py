"""Offline tests: no API key, no internet. Run:  .venv\\Scripts\\python -m pytest -q

They cover every deterministic check the app's accuracy depends on.
"""
import os
from datetime import date

os.environ.setdefault("ANTHROPIC_API_KEY", "test-not-used")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import engine, library, scraper, statutes  # noqa: E402
from app.engine import CaseRef, Extraction, QuoteRef, StatuteRef  # noqa: E402
from app.main import app  # noqa: E402

TODAY = date(2026, 12, 19)
ARNESH_QUOTE = ("Our endeavour in this judgment is to ensure that police officers do not arrest accused "
                "unnecessarily and Magistrate do not authorise detention casually and mechanically.")


# ---------- Law-change table ----------
@pytest.mark.parametrize("act,sec,event,expected", [
    ("IPC", "498A", date(2025, 3, 14), "outdated"),          # new offence -> BNS
    ("IPC", "498A", date(2023, 9, 10), "ok"),                # old offence -> IPC still applies
    ("Indian Penal Code, 1860", "406", None, "outdated"),    # long act name normalised
    ("CrPC", "438", date(2023, 9, 10), "warning"),           # procedural: depends on filing date
    ("CrPC", "438", date(2025, 3, 14), "outdated"),
    ("Code of Criminal Procedure, 1973", "41A", None, "outdated"),
    ("MV Act", "149", date(2023, 1, 1), "outdated"),
    ("DPDP Act", "8", None, "warning"),                      # not yet in force
    ("NI Act", "138", None, "ok"),                           # no change on record
])
def test_statutes(act, sec, event, expected):
    assert statutes.check_statute(act, sec, event, TODAY)["status"] == expected


def test_act_name_variants_are_one_act():
    assert statutes.key("MOFA", "11") == statutes.key("Maharashtra Ownership Flats Act, 1963", "Section 11")


def test_replacement_sections_are_right():
    r = statutes.check_statute("CrPC", "482", date(2025, 1, 1), TODAY)
    assert "BNSS s.528" in r["detail"]


# ---------- Library ----------
def test_library_has_all_11_issues():
    issues = {d["issue"] for d in library.listing()}
    assert issues >= set(range(1, 12))


def test_real_quote_verified_with_exact_link():
    m = library.find_quote(ARNESH_QUOTE)
    assert m["status"] == "verified"
    assert m["link"].startswith("https://indiankanoon.org/doc/2982624/#")


def test_invented_quote_not_found():
    m = library.find_quote("No arrest shall be made in a 498A case without the prior approval of the "
                           "Superintendent of Police in every circumstance.")
    assert m["status"] == "not_found"


def test_case_lookup():
    assert library.find_case("Arnesh Kumar v. State of Bihar")
    assert library.find_case("Mobilox Innovations v. Kirusa Software")
    assert library.find_case("Mehta Towers CHS v. Shah Builders") is None


def test_no_invented_paragraph_numbers():
    text = "\n\n".join([
        "Intro text that is long enough to count as a passage of a judgment here.",
        "1. First numbered paragraph of the judgment, long enough to count as a passage.",
        "2. Second numbered paragraph of the judgment, long enough to count as a passage.",
        "Unnumbered continuation of paragraph two, long enough to count as a passage.",
    ])
    labels = [p["n"] for p in library.split_paragraphs(text)]
    assert labels == ["", "1", "2", ""]


# ---------- Whole check step (no AI) ----------
def test_check_step_on_planted_errors():
    ex = Extraction(
        question="q", event_date="2025-03-14",
        statutes=[StatuteRef(act="IPC", section="498A", quoted_as=""),
                  StatuteRef(act="Indian Penal Code", section="498A", quoted_as=""),  # duplicate
                  StatuteRef(act="CrPC", section="438", quoted_as="")],
        cases=[CaseRef(name="Arnesh Kumar v. State of Bihar", citation="(2014) 8 SCC 273", proposition=""),
               CaseRef(name="Fake v. Nobody", citation="", proposition="")],
        quotes=[QuoteRef(text=ARNESH_QUOTE, attributed_to="SC")],
        non_research_text=["Let me find the top advocates for you!"])
    r = engine.check(ex, TODAY)
    st = [f["status"] for f in r["findings"]]
    assert st == ["outdated", "outdated", "ok", "unverified", "ok", "warning"]
    assert r["verdict"] == "3 points to fix before using this"


# ---------- Security ----------
@pytest.mark.parametrize("url,ok", [
    ("https://indiankanoon.org/doc/1/", True),
    ("https://main.sci.gov.in/a.pdf", True),
    ("http://127.0.0.1:8000/", False),
    ("http://169.254.169.254/latest/", False),
    ("https://indiankanoon.org.evil.com/", False),
    ("https://example.com/a.pdf", False),
])
def test_scraper_allowlist(url, ok):
    if ok:
        scraper._check_url(url)
    else:
        with pytest.raises(ValueError):
            scraper._check_url(url)


def test_writes_need_app_header():
    c = TestClient(app)
    assert c.delete("/api/library/nope").status_code == 403
    assert c.post("/api/library", data={"title": "x", "text": "y"}).status_code == 403
    assert c.get("/api/library").status_code == 200
    assert c.post("/api/verify", json={"answer": "short"}, headers={"X-Justifi": "1"}).status_code == 400
