"""Offline tests for the answer writer: search and Claude are faked, checks are real."""
import os

os.environ.setdefault("ANTHROPIC_API_KEY", "test-not-used")

import pytest  # noqa: E402

from app import issues, research, scraper, updates, websearch  # noqa: E402

IK = "https://indiankanoon.org"
P1 = {"id": "P1", "doc": "Asha Rao vs State Of Goa on 2 July, 2014", "court": "Supreme Court of India", "n": "12",
      "url": f"{IK}/doc/1/#p_12", "text": "12. The insurer shall first pay the award and may then recover it from the owner."}


def draft(**kw):
    base = dict(short_answer="Yes.", law=[], authorities=[], application=[], risks=[], next_steps=[], plain_summary=[], gaps=[])
    return research.Draft(**(base | kw))


def test_exact_quote_is_kept_with_its_link():
    d = draft(authorities=[research.Authority(passage="P1", proposition="Pay first", quote="shall first pay the award")])
    a = research.assemble(d, [P1])["authorities"][0]
    assert a["quote"] == "shall first pay the award" and a["url"] == P1["url"] and a["para"] == "12"


def test_altered_quote_is_dropped():
    d = draft(authorities=[research.Authority(passage="P1", proposition="Pay first", quote="shall never pay the award")])
    assert research.assemble(d, [P1])["authorities"][0]["quote"] == ""


def test_authority_without_a_real_passage_is_removed():
    d = draft(authorities=[research.Authority(passage="P9", proposition="Invented", quote="x")])
    assert research.assemble(d, [P1])["authorities"] == []


def test_point_without_a_real_source_is_marked():
    d = draft(law=[research.Point(text="Backed", sources=["P1"]), research.Point(text="Unbacked", sources=["P9"])])
    law = research.assemble(d, [P1])["law"]
    assert law[0]["sources"] and law[1]["sources"] == []


def test_case_named_in_text_but_not_in_sources_is_flagged():
    d = draft(short_answer="See Asha Rao v. State of Goa and Invented Person v. Union of India.")
    w = research.assemble(d, [P1])["warnings"]
    assert len(w) == 1 and "Invented Person" in w[0]


def test_retrieval_puts_the_relevant_passage_first():
    docs = [{"title": "A vs B", "court": "", "url": "u", "paragraphs": [
        {"n": "1", "anchor": "", "text": "The tenant did not deposit rent within one month of the summons."},
        {"n": "2", "anchor": "p_2", "text": "The insurer must pay the claimants although the driver had no licence."}]}]
    top = research.retrieve("driver without licence insurer liability", docs)[0]
    assert top["n"] == "2" and top["url"] == "u#p_2" and top["id"] == "P1"


def test_search_uses_web_search_and_normalises_links(monkeypatch):
    monkeypatch.setattr(websearch, "run", lambda prompt, domains, **kw: ([
        {"title": "A vs B on 3 July, 2017", "url": f"{IK}/docfragment/77/?formInput=lmv"},
        {"title": "A vs B on 3 July, 2017", "url": f"{IK}/doc/77/"},
        {"title": "Search", "url": f"{IK}/search/?formInput=x"}], ""))
    assert [r["url"] for r in scraper.search("x")] == [f"{IK}/doc/77/"]


def test_updates_are_newest_first(monkeypatch, tmp_path):
    monkeypatch.setattr(updates, "STATE", tmp_path / "u.json")
    r = lambda i, t: {"doc_id": i, "title": t, "url": f"{IK}/doc/{i}/", "source": ""}  # noqa: E731
    monkeypatch.setattr(scraper, "search", lambda *a, **k: [r("1", "A vs B on 3 July, 2017"), r("2", "C vs D on 8 December, 2026")])
    assert [x["doc_id"] for x in updates.check(1)["results"]] == ["2", "1"]


def test_any_topic_can_be_followed(monkeypatch, tmp_path):
    monkeypatch.setattr(issues, "CUSTOM", tmp_path / "topics.json")
    t = issues.add("RERA refund delay in possession")
    assert issues.get(t["id"])["topic"] == "RERA refund delay in possession"
    assert t["id"] not in [i["id"] for i in issues.ISSUES]


def test_question_too_short_is_rejected():
    from fastapi.testclient import TestClient
    from app.main import app
    assert TestClient(app).post("/api/research", json={"question": "hi"}, headers={"X-Justifi": "1"}).status_code == 400


def _p(doc, text=""):
    return {"doc": doc, "text": text}


@pytest.mark.parametrize("name,doc", [
    ("Satender Kumar Antil v CBI", "SATENDER KUMAR ANTIL v. CENTRAL BUREAU OF INVESTIGATION AND ANR."),
    ("Indian Medical Association v V.P. Shantha", "Indian Medical Association vs V.P. Shantha & Ors on 13 November, 1995"),
    ("Transmission Corporation of Andhra Pradesh v Equipment Conductors and Cables",
     "Transmission Corporation Of Andhra ... vs Equipment Conductors And Cables ... on 23 October, 2018"),
])
def test_case_in_the_sources_is_recognised(name, doc):
    assert research.in_sources(name, [_p(doc)])


@pytest.mark.parametrize("name", ["Arnesh Kumar v. State of Kerala", "Ram Gopal v. State of Bihar"])
def test_case_not_in_the_sources_is_not_recognised(name):
    assert not research.in_sources(name, [_p("Arnesh Kumar vs State Of Bihar on 2 July, 2014"), _p("Other", "Kerala Ram Gopal")])


def test_empty_credit_balance_has_a_clear_message():
    import httpx
    r = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    e = research.anthropic.APIStatusError("Your credit balance is too low to access the Anthropic API.", response=r, body=None)
    assert research.explain(e).startswith("The Claude API account is out of credit")
