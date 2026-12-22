"""Offline tests for automatic import: the source site is faked, the library is a temp file."""
import os

os.environ.setdefault("ANTHROPIC_API_KEY", "test-not-used")

import httpx  # noqa: E402
import pytest  # noqa: E402

from app import autoimport, issues, library, scraper, updates  # noqa: E402

IK = "https://indiankanoon.org"


def result(doc_id, title):
    return {"doc_id": doc_id, "title": title, "url": f"{IK}/doc/{doc_id}/", "source": "Supreme Court of India"}


@pytest.fixture
def site(monkeypatch, tmp_path):
    """A fake source site plus empty data files. Tests set .results / .blocked / .text."""
    class Site:
        results, blocked, fetched, text = [], set(), [], "The court considered the matter at length. " * 100
        search_error = None

        def search(self, q, court=None, recent=False, **kw):
            if self.search_error:
                raise self.search_error
            return [dict(r) for r in self.results]

        def fetch(self, url, **kw):
            self.fetched.append(url)
            r = next(r for r in self.results if r["url"] == url)
            return {"title": r["title"], "court": r["source"], "year": "2026", "text": self.text}

    s = Site()
    s.results, s.blocked, s.fetched = [], set(), []
    monkeypatch.setattr(scraper, "search", s.search)
    monkeypatch.setattr(scraper, "fetch", s.fetch)
    monkeypatch.setattr(scraper, "allowed", lambda url: url not in s.blocked)
    monkeypatch.setattr(library, "DATA", tmp_path / "library.json")
    monkeypatch.setattr(library, "REMOVED", tmp_path / "removed.json")
    monkeypatch.setattr(updates, "STATE", tmp_path / "updates.json")
    monkeypatch.setattr(autoimport, "STATE", tmp_path / "autoimport.json")
    monkeypatch.setattr(autoimport.lawchanges, "refresh", lambda: None)
    monkeypatch.setattr(issues, "CUSTOM", tmp_path / "topics.json")
    monkeypatch.setattr(issues, "ISSUES", [{"id": 1, "title": "Test issue", "topic": "bail", "cases": []}])
    return s


# ---------- Scheduled run ----------
def test_run_imports_new_judgments_under_their_issue(site):
    site.results = [result("1", "Asha Rao vs State Of Goa on 2 July, 2026")]
    autoimport.run_once()
    assert [(d["title"], d["issue"]) for d in library.listing()] == [("Asha Rao vs State Of Goa on 2 July, 2026", 1)]


def test_second_run_does_not_duplicate(site):
    site.results = [result("1", "Asha Rao vs State Of Goa on 2 July, 2026")]
    autoimport.run_once()
    autoimport.run_once()
    assert len(library.listing()) == 1


def test_run_is_capped_per_issue(site):
    site.results = [result(str(i), f"Case{i} Rao vs State Of Goa on 2 July, 2026") for i in range(8)]
    autoimport.run_once()
    assert len(library.listing()) == autoimport.MAX_PER_ISSUE


def test_pages_blocked_by_robots_are_never_fetched(site):
    site.results = [result("1", "Asha Rao vs State Of Goa on 2 July, 2026")]
    site.blocked = {f"{IK}/doc/1/"}
    autoimport.run_once()
    assert site.fetched == [] and library.listing() == []


def test_judgment_the_user_removed_stays_removed(site):
    site.results = [result("1", "Asha Rao vs State Of Goa on 2 July, 2026")]
    autoimport.run_once()
    library.remove(library.listing()[0]["id"])
    autoimport.run_once()
    assert library.listing() == []


def test_near_empty_page_is_skipped_and_not_refetched(site):
    site.results = [result("1", "Asha Rao vs State Of Goa on 2 July, 2026")]
    site.text = "Adjourned."
    autoimport.run_once()
    autoimport.run_once()
    assert library.listing() == [] and len(site.fetched) == 1


def test_site_error_is_reported_not_raised(site):
    site.search_error = httpx.ConnectError("down")
    autoimport.run_once()
    st = autoimport.status()
    assert st["errors"] and st["last_run"] and not st["running"]


def test_due_only_after_interval(site):
    assert autoimport.due()
    autoimport.run_once()
    assert not autoimport.due()


# ---------- Cases cited in an answer ----------
def test_cited_case_is_imported_on_exact_match(site):
    site.results = [result("1", "Asha Rao vs State Of Goa on 2 July, 2014")]
    autoimport.import_cited("Asha Rao v. State of Goa", "(2014) 8 SCC 1")
    assert library.find_case("Asha Rao v. State of Goa")


@pytest.mark.parametrize("title", [
    "Asha Rao vs State Of Kerala on 2 July, 2014",   # other party differs
    "Nisha Rao vs State Of Goa on 2 July, 2014",     # first party differs
    "Asha Rao vs State Of Goa on 2 July, 2009",      # year differs
])
def test_cited_case_not_imported_when_anything_differs(site, title):
    site.results = [result("1", title)]
    autoimport.import_cited("Asha Rao v. State of Goa", "(2014) 8 SCC 1")
    assert library.listing() == []


def test_cited_case_not_imported_when_ambiguous(site):
    site.results = [result("1", "Asha Rao vs State Of Goa on 2 July, 2014"),
                    result("2", "Asha Rao vs State Of Goa on 9 May, 2014")]
    autoimport.import_cited("Asha Rao v. State of Goa", "(2014) 8 SCC 1")
    assert library.listing() == []


def test_cited_case_without_a_year_is_not_guessed(site):
    site.results = [result("1", "Asha Rao vs State Of Goa on 2 July, 2014")]
    autoimport.import_cited("Asha Rao v. State of Goa", "")
    assert library.listing() == []


# ---------- Matching ----------
@pytest.mark.parametrize("name", ["Ram Kumar v. State of Bihar", "Arnesh Kumar v. State of Kerala"])
def test_similar_party_names_do_not_match_a_real_case(name):
    assert library.find_case(name) is None


@pytest.mark.parametrize("name", ["Arnesh Kumar v. State of Bihar", "Arnesh Kumar vs. State of Bihar and Another",
                                  "SMS Pharmaceuticals Ltd. v. Neeta Bhalla", "Vidya Drolia v. Durga Trading Corp."])
def test_real_cases_still_match(name):
    assert library.find_case(name)


# ---------- robots.txt ----------
def test_robots_rules_for_all_agents_are_followed(monkeypatch):
    txt = "User-Agent: *\nDisallow: /doc/42/\n\nUser-agent:Baiduspider\nDisallow: /search/\n"
    monkeypatch.setattr(scraper, "_robots", {})
    monkeypatch.setattr(scraper, "_polite_get", lambda url, **kw: httpx.Response(200, text=txt))
    assert not scraper.allowed(f"{IK}/doc/42/")
    assert scraper.allowed(f"{IK}/doc/43/") and scraper.allowed(f"{IK}/search/?formInput=x")


# ---------- API ----------
def test_status_endpoint_reports_last_run(site):
    from fastapi.testclient import TestClient
    from app.main import app
    autoimport.run_once()
    j = TestClient(app).get("/api/autoimport").json()
    assert j["last_run"] and j["running"] is False
