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


def test_picks_outside_the_search_results_are_ignored():
    hits = [{"title": "A vs B", "url": f"{IK}/doc/1/", "source": ""}]
    text = f"PICK | {IK}/doc/1/ | A v. B | controlling\nPICK | {IK}/doc/999/ | Made v. Up | invented"
    assert [p["url"] for p in research.parse_picks(text, hits)] == [f"{IK}/doc/1/"]


def test_news_sites_are_linked_not_imported():
    assert research.is_primary("https://api.sci.gov.in/x.pdf") and research.is_primary(f"{IK}/doc/1/")
    assert not research.is_primary("https://www.livelaw.in/x") and not research.is_primary("https://evilsci.gov.in.example.com/")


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


@pytest.mark.parametrize("name,text,expected", [
    ("Imperia Structures Ltd. v. Anil Patni (2020) 10 SCC 783", "M/s Imperia Structures Ltd. ...Appellant Versus Anil Patni ...Respondents", "Imperia Structures Ltd. v. Anil Patni"),
    ("Someone Else v. Anil Patni", "M/s Imperia Structures Ltd. ...Appellant Versus Anil Patni", "Supreme Court judgment, 02-Nov-2020"),
])
def test_court_pdf_gets_a_readable_name_only_if_the_judgment_confirms_it(name, text, expected):
    assert research.pdf_title("https://api.sci.gov.in/x/9796_2019_34_1502_24555_Judgement_02-Nov-2020.pdf", name, text) == expected


@pytest.mark.parametrize("text,expected", [
    ("SUPREME COURT OF INDIA CASE NO.: Appeal (civil) 648 of 2008 PETITIONER: Oriental Insurance Co. Limited RESPONDENT: Prithvi Raj DATE OF JUDGMENT: 24/01/2008",
     "Oriental Insurance Co. Limited v. Prithvi Raj"),
    ("CIVIL APPEAL NO. 9821 OF 2016 (Arising out of S.L.P.(C) No. 7874 of 2016) GUJARAT MARITIME BOARD ... APPELLANT (S) VERSUS L&T INFRASTRUCTURE LTD. AND ANOTHER ... RESPONDENT (S) J U D G M E N T",
     "GUJARAT MARITIME BOARD v. L&T INFRASTRUCTURE LTD. AND ANOTHER"),
    ("CIVIL APPEAL NO. 6413 OF 2025 (ARISING OUT OF SLP (CIVIL) NO. 21916 OF 2024) M/S JINDAL STEEL LTD. & ANR. … APPELLANTS VERSUS M/S BANSAL PVT. LTD. … RESPONDENTS",
     "M/S JINDAL STEEL LTD. & ANR. v. M/S BANSAL PVT. LTD."),
])
def test_case_name_is_read_from_the_judgment(text, expected):
    assert research.pdf_title("https://api.sci.gov.in/jonew/judis/43993.pdf", "Supreme Court", text) == expected


def test_recent_law_reports_need_a_real_link():
    hits = [{"title": "T", "url": "https://www.livelaw.in/x"}]
    text = "LAW | https://www.livelaw.in/x | The Code replaced the Act from 21 November 2025\nLAW | https://made.up/ | Nothing"
    assert research.parse_law(text, hits) == [{"url": "https://www.livelaw.in/x", "title": "T", "text": "The Code replaced the Act from 21 November 2025"}]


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


@pytest.mark.parametrize("text,title", [
    ("CIVIL APPEAL NO. OF 2025 IN [SPECIAL LEAVE PETITION (C) NO. 10900 OF 2024] SEVENTH DAY ADVENTIST SENIOR SECONDARY SCHOOL "
     "...APPELLANT VERSUS ISMAT AHMED AND OTHERS ...RESPONDENTS J U D G M E N T",
     "SEVENTH DAY ADVENTIST SENIOR SECONDARY SCHOOL v. ISMAT AHMED AND OTHERS"),
    ("IN THE SUPREME COURT OF INDIA CIVIL ORIGINAL JURISDICTION Forum for Collective Efforts (FPCE) & Anr. …Petitioners "
     "Versus The State of West Bengal & Anr. …Respondents A The challenge",
     "Forum for Collective Efforts (FPCE) & Anr. v. The State of West Bengal & Anr."),
])
def test_more_first_pages_give_the_case_name(text, title):
    assert research.pdf_title("https://api.sci.gov.in/x_13-Aug-2025.pdf", "", text) == title


def test_cases_known_only_from_news_are_looked_up(monkeypatch):
    news = {"url": "https://www.livelaw.in/a", "name": "Bijay Kumar Singh v. Amit Kumar Chamaria", "why": "deposit", "title": "T"}
    url = "https://indiankanoon.org/doc/5/"
    asked = []

    def run(prompt, domains, max_uses=3):
        asked.append(prompt)
        return [{"title": "Bijay Kumar Singh vs Amit Kumar Chamaria", "url": url}], f"PICK | {url} | Bijay Kumar Singh v. Amit Kumar Chamaria | deposit"
    monkeypatch.setattr(research.websearch, "run", run)
    assert [p["url"] for p in research.fill_gaps("Q", [news])] == [url]
    assert "Bijay Kumar Singh" in asked[0]


def test_failed_lookup_does_not_lose_the_answer(monkeypatch):
    def run(*a, **k):
        raise research.websearch.SearchFailed("x")
    monkeypatch.setattr(research.websearch, "run", run)
    assert research.fill_gaps("Q", []) == []


def test_empty_credit_balance_has_a_clear_message():
    import httpx
    r = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))
    e = research.anthropic.APIStatusError("Your credit balance is too low to access the Anthropic API.", response=r, body=None)
    assert research.explain(e).startswith("The Claude API account is out of credit")
