"""Offline tests: new judgments are read from the courts' own websites."""
import httpx
import pytest
from fastapi.testclient import TestClient

from app import courts, library, main, proof, research
from tests.test_proof import pdf

SC = "https://www.sci.gov.in/sci-get-pdf/?diary_no={}&order_date=2026-12-18&type=j&from=latest_judgements_order"
ROW = """<li><a href="https://www.sci.gov.in/view-pdf/?diary_no={}&type={}&order_date=2026-12-18&from=latest_judgements_order" target="_blank">
 <i class="fa"></i> {} - Crl.A. No. 1/2026 - Diary Number 1 / 2026 - <span>18-Dec-2026</span><div> (Uploaded On 18-12-2026 16:55:04)</div></a></li>"""
SC_PAGE = "<ul>" + ROW.format("11", "j", "RAM &amp; SONS PVT. LTD. VS. STATE OF HARYANA") + ROW.format("11", "j", "RAM &amp; SONS PVT. LTD. VS. STATE OF HARYANA") \
    + ROW.format("22", "o", "AN ORDER VS. NOBODY") + ROW.format("33", "j", "SITA DEVI VS. UNION OF INDIA") + "</ul>"
DHC_FILE = "https://delhihighcourt.nic.in/app/showFileJudgment/A24122026_1.pdf"
DHC_PAGE = f"""<table><thead><tr><th>S.No</th></tr></thead><tbody><tr><td>1</td><td>CRL.M.C. - 9594/2026</td><td>24 Dec 2026</td><td>AMIT RAO</td>
<td>INAM ENTERPRISES &amp; ORS..</td><td><a href="{DHC_FILE}">Download</a></td></tr>
<tr><td>2</td><td>X</td><td>24 Dec 2026</td><td>EVIL</td><td>SITE</td><td><a href="https://evil.example/app/showFileJudgment/a.pdf">Download</a></td></tr></tbody></table>"""


@pytest.fixture
def web(monkeypatch, tmp_path):
    monkeypatch.setattr(library, "DATA", tmp_path / "library.json")
    monkeypatch.setattr(library, "REMOVED", tmp_path / "removed.json")
    monkeypatch.setattr(courts, "STATE", tmp_path / "courts.json")
    pages, asked = {courts.SUPREME: SC_PAGE, courts.DELHI: DHC_PAGE}, []

    def get(url, **kw):
        asked.append(url)
        page = pages.get(url, "text")
        if isinstance(page, Exception):
            raise page
        return httpx.Response(200, text=page)
    monkeypatch.setattr(courts.scraper, "_polite_get", get)
    monkeypatch.setattr(courts.scraper, "allowed", lambda url: True)
    monkeypatch.setattr(courts.scraper, "fetch", lambda url, **k: asked.append(url) or {"text": "The court considered the matter at length.\n\n" * 100})
    return pages, asked


def test_both_lists_are_read_without_orders_repeats_or_other_websites(web):
    assert [(i["title"], i["url"], i["court"], i["year"]) for i in courts.supreme()] == [
        ("Ram & Sons Pvt. Ltd. vs State of Haryana on 18 December, 2026", SC.format(11), "Supreme Court of India", "2026"),
        ("Sita Devi vs Union of India on 18 December, 2026", SC.format(33), "Supreme Court of India", "2026")]
    assert [(i["title"], i["url"], i["court"]) for i in courts.delhi()] == [
        ("Amit Rao vs Inam Enterprises & Ors on 24 December, 2026", DHC_FILE, "Delhi High Court")]


def test_new_judgments_are_saved_once(web):
    courts.run()
    assert len(library.documents()) == 3 and len(courts.status()["added"]) == 3 and courts.status()["last_run"]
    before = len(web[1])
    courts.run()
    assert len(library.documents()) == 3 and courts.status()["added"] == [] and len(web[1]) == before + 3  # only the lists


def test_removed_copied_and_blocked_judgments_are_left_out(web, monkeypatch):
    library.add("Sita Devi vs Union Of India on 18 December, 2026", "Supreme Court of India", "2026", "", "x" * 50, url="https://indiankanoon.org/doc/1/")
    courts.run()
    ram = next(d for d in library.documents() if d["url"] == SC.format(11))
    assert SC.format(33) not in {d["url"] for d in library.documents()}
    library.remove(ram["id"])
    courts.run()
    assert not library.has_url(SC.format(11))
    monkeypatch.setattr(courts.scraper, "allowed", lambda url: False)
    library.remove(next(d for d in library.documents() if d["url"] == DHC_FILE)["id"])
    courts.run()
    assert not library.has_url(DHC_FILE)


def test_one_court_down_or_changed_does_not_stop_the_other(web):
    web[0][courts.SUPREME] = httpx.ConnectError("down")
    courts.run()
    assert [d["court"] for d in library.documents()] == ["Delhi High Court"]
    assert "Supreme Court" in courts.status()["errors"][0] and "did not answer" in courts.status()["errors"][0]
    web[0][courts.SUPREME] = "<html>a new design</html>"
    courts.run()
    assert "list" in courts.status()["errors"][0]


def test_a_bad_file_is_skipped_and_not_tried_again(web, monkeypatch):
    def fetch(url, **k):
        web[1].append(url)
        if url == SC.format(11):
            raise ValueError("damaged")
        return {"text": "too short"}
    monkeypatch.setattr(courts.scraper, "fetch", fetch)
    courts.run()
    courts.run()
    assert library.documents() == [] and web[1].count(SC.format(11)) == 1 and web[1].count(DHC_FILE) == 1


def test_only_a_few_are_read_each_time(web, monkeypatch):
    monkeypatch.setattr(courts, "EACH_TIME", 1)
    courts.run()
    assert len(library.documents()) == 2
    courts.run()
    assert len(library.documents()) == 3


def test_page_can_start_a_check(web, monkeypatch):
    ran = []
    monkeypatch.setattr(courts, "run", lambda: ran.append(1))
    c = TestClient(main.app)
    assert c.post("/api/courts").status_code == 403
    assert c.post("/api/courts", headers={"x-justifi": "1"}).status_code == 200 and ran == [1]
    assert c.get("/api/courts").json()["running"] is False


def test_proof_opens_the_supreme_court_file(web, monkeypatch, tmp_path):
    monkeypatch.setattr(proof, "DIR", tmp_path / "proof")
    line = "The appeal is allowed and the security deposit shall be refunded."
    monkeypatch.setattr(proof, "_download", lambda url: b"\n\n" + pdf([line]))
    library.add("A vs B on 18 December, 2026", "Supreme Court of India", "2026", "", line, url=SC.format(11))
    r = proof.make(SC.format(11), text=line)
    assert r["kind"] == "pdf" and r["source_url"] == SC.format(11)


LAND = """<table><tbody><tr><td>1</td><td>07-09-2026</td><td>SANOFI LTD. vs CENTRAL BUREAU<br/>Crl.A. No. 4/2026</td><td>Subject</td><td>
<a href="https://www.sci.gov.in/view-pdf/?diary_no=44&type=j&order_date=2026-09-07&from=latest_judgements_order">View Judgment</a></td></tr></tbody></table>"""


def test_landmark_judgments_are_read_too(web):
    web[0][courts.LANDMARK] = LAND
    assert courts.supreme()[-1]["title"] == "Sanofi Ltd. vs Central Bureau on 7 September, 2026" and len(courts.supreme()) == 3


def test_check_is_due_every_hour(web):
    assert courts.due()
    courts.run()
    assert not courts.due() and courts.due(courts.timedelta(0))


def test_a_fitting_court_judgment_reaches_the_answer_and_an_unrelated_one_does_not(web):
    text = "The landlord must refund the security deposit with interest once the tenant hands over the keys of the flat."
    library.add("A vs B", "Supreme Court of India", "2026", "", text, url=SC.format(11))
    q = "Must a landlord refund the security deposit with interest after the tenant hands over the keys?"
    [p] = courts.relevant(q, library.documents(), [])
    assert p["url"] == SC.format(11) and courts.relevant(q, library.documents(), [p]) == []
    assert courts.relevant("Can a wife claim maintenance under section 125?", library.documents(), []) == []


def test_the_answer_says_where_we_looked():
    ps = [{"doc": d, "url": u} for d, u in (("a", "https://indiankanoon.org/doc/1/#p_1"), ("b", "https://indiankanoon.org/doc/2/"), ("c", "vaquill:9"),
                                            ("d", DHC_FILE), ("e", "own:x#c0"), ("a", "https://indiankanoon.org/doc/1/#p_2"))]
    r = {"authorities": [ps[0]], "law": [{"sources": [ps[4]]}], "application": [], "risks": []}
    got = research.looked(r, ps, {"urls": ["https://indiankanoon.org/doc/1/"], "notes": ["Vaquill could not be searched completely for this answer."]})
    assert [(x["place"], x["read"], x["cited"], x["problem"]) for x in got] == [
        ("Indian Kanoon", 1, 1, False), ("Vaquill", 1, 0, True), ("Court websites", 1, 0, False), ("Source library", 1, 0, False), ("Your past cases", 1, 1, False)]
