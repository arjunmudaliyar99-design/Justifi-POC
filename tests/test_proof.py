import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import kanoon, library, main, proof

HEAD = {"x-justifi": "1"}


def pdf(*pages):
    """A small real PDF with one line list per page."""
    objs = ["<</Type/Catalog/Pages 2 0 R>>", "", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    kids = []
    for lines in pages:
        body = "BT /F1 12 Tf 60 700 Td 16 TL " + " ".join(f"({x}) Tj T*" for x in lines) + " ET"
        objs.append(f"<</Length {len(body)}>>stream\n{body}\nendstream")
        objs.append(f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 3 0 R>>>>/Contents {len(objs)} 0 R>>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<</Type/Pages/Count {len(kids)}/Kids[{' '.join(kids)}]>>"
    out, at = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        at.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{a:010d} 00000 n \n" for a in at)
    return (out + f"trailer<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{x}\n%%EOF").encode()


@pytest.fixture(autouse=True)
def private_data(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "DATA", tmp_path / "library.json")
    monkeypatch.setattr(proof, "DIR", tmp_path / "proof")
    monkeypatch.setattr(kanoon, "court_copy", lambda tid: None)


TWO = pdf(["1. Facts of the case."], ["2. The insurer must pay the family", "and recover from the owner."])
PAY = "The insurer must pay the family and recover from the owner"


def test_finds_words_across_lines_on_the_right_page():
    [hit] = proof.locate(TWO, PAY)
    assert hit["page"] == 2 and len(hit["rects"]) == 2


def test_never_guesses():
    assert proof.locate(TWO, "The insurer need not pay the family") == []
    assert proof.locate(TWO, "") == []


def test_quote_across_two_pages():
    assert [h["page"] for h in proof.locate(pdf(["The licence"], ["has expired today"]), "The licence has expired today")] == [1, 2]


def test_stray_bytes_before_the_pdf():
    assert proof.locate(b"T\x00R\x00" + TWO, PAY)


def test_court_pdf_gives_a_highlighted_picture(monkeypatch):
    url = "https://api.sci.gov.in/x.pdf"
    library.add("A v B", "Supreme Court of India", "2020", "", "2. " + PAY + ".", url=url)
    monkeypatch.setattr(proof, "_download", lambda u: TWO)
    c = TestClient(main.app)
    r = c.post("/api/proof", json={"url": url, "quote": PAY}, headers=HEAD).json()
    assert r["kind"] == "pdf" and r["label"] == "Court copy"
    [page] = r["pages"]
    assert (page["page"], page["of"]) == (2, 2) and 0 < page["top"] < 1
    img = c.get(page["image"])
    colours = Image.open(io.BytesIO(img.content)).convert("RGB").getcolors(1 << 24)
    assert any(c == proof.YELLOW for _, c in colours)


def ik():
    blocks = [{"anchor": f"p_{i}", "text": t} for i, t in enumerate(
        ["1. The first paragraph sets out the facts at length.", f"2. We hold as follows. {PAY}. Costs are easy.",
         "3. The appeal is therefore allowed with no costs."], 1)]
    library.add("C v D", "Bombay High Court", "2021", "", "", url="https://indiankanoon.org/doc/7/", blocks=blocks)


def test_without_a_court_copy_the_exact_words_are_marked():
    ik()
    r = proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY)
    assert r["kind"] == "text" and r["label"] == "Text from Indian Kanoon"
    assert [p["text"] for p in r["parts"] if p["mark"]] == [PAY]
    whole = "".join(p["text"] for p in r["parts"])
    assert "first paragraph" in whole and "appeal is therefore" in whole


def test_kanoon_court_copy_is_preferred(monkeypatch):
    ik()
    monkeypatch.setattr(kanoon, "court_copy", lambda tid: TWO if tid == "7" else None)
    assert proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY)["kind"] == "pdf"


def test_without_a_quote_the_cited_paragraph_is_marked():
    ik()
    marked = [p["text"] for p in proof.make("https://indiankanoon.org/doc/7/#p_3")["parts"] if p["mark"]]
    assert marked == ["3. The appeal is therefore allowed with no costs."]


def test_words_that_are_not_there_are_not_marked():
    ik()
    assert proof.make("https://indiankanoon.org/doc/7/#p_2", quote="Something nobody said at all")["kind"] == "none"


def test_vaquill_text_is_labelled_as_such():
    r = proof.make("vaquill:abc", quote=PAY, text=f"Held: {PAY}.")
    assert r["label"] == "Text from Vaquill" and [p["text"] for p in r["parts"] if p["mark"]] == [PAY]


def test_links_outside_the_library_are_refused(monkeypatch):
    monkeypatch.setattr(proof, "_download", lambda u: pytest.fail("must not be fetched"))
    r = TestClient(main.app).post("/api/proof", json={"url": "https://api.sci.gov.in/other.pdf", "quote": "x"}, headers=HEAD)
    assert r.json()["kind"] == "none"


def test_picture_names_cannot_reach_other_files():
    assert proof.image("../../.env") is None


def test_quick_answer_does_not_wait_for_the_court(monkeypatch):
    ik()
    monkeypatch.setattr(kanoon, "court_copy", lambda tid: pytest.fail("must not wait for a download"))
    r = proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY, wait=False)
    assert r["kind"] == "text" and r["pending"] is True


def test_quick_answer_uses_a_page_already_made(monkeypatch):
    ik()
    monkeypatch.setattr(kanoon, "court_copy", lambda tid: TWO)
    proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY)
    assert proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY, wait=False)["kind"] == "pdf"


def test_no_second_wait_once_we_know_there_is_no_court_copy():
    ik()
    proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY)
    assert not proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY, wait=False).get("pending")


def test_warm_prepares_the_main_authorities(monkeypatch):
    ik()
    monkeypatch.setattr(kanoon, "court_copy", lambda tid: TWO)
    proof.warm({"authorities": [{"url": "https://indiankanoon.org/doc/7/#p_2", "quote": PAY, "para": "2"}]})
    assert proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY, wait=False)["kind"] == "pdf"


def test_many_people_opening_citations_at_once():
    """PDFium crashes the whole program if two threads use it, so this ends the test run if the guard is lost."""
    from concurrent.futures import ThreadPoolExecutor
    big = pdf(*[[f"Page {i} of the judgment", PAY if i == 7 else "Nothing here"] for i in range(12)])
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda _: (h := proof.locate(big, PAY)) and proof._draw(big, h[0])[0][:4], range(60)))
    assert set(got) == {b"\x89PNG"}


def test_saving_works_in_a_folder_as_deep_as_windows_allows(tmp_path, monkeypatch):
    deep = tmp_path
    while len(str(deep)) < 200:
        deep = deep / ("d" * min(40, 210 - len(str(deep))))
    monkeypatch.setattr(proof, "DIR", deep)
    f = deep / ("k" * (258 - len(str(deep)) - 1 - 4) + ".pdf")  # the longest name that still fits
    proof._keep(f, b"x")
    assert f.read_bytes() == b"x" and len(list(deep.iterdir())) == 1


def test_the_whole_court_pdf_can_be_read(monkeypatch):
    url = "https://api.sci.gov.in/x.pdf"
    library.add("A v B", "Supreme Court of India", "2020", "", "2. " + PAY + ".", url=url)
    monkeypatch.setattr(proof, "_download", lambda u: TWO)
    c = TestClient(main.app)
    first, again = (c.post("/api/proof", json={"url": url, "quote": PAY}, headers=HEAD).json() for _ in range(2))
    assert first["shapes"] == again["shapes"] == [1.415, 1.415]  # height for each unit of width, page by page
    page = c.get(f"/api/proof/{first['doc']}/1")
    assert page.status_code == 200 and Image.open(io.BytesIO(page.content)).size[0] > 1000
    assert c.get(f"/api/proof/{first['doc']}/3").status_code == 404
    whole = c.get(f"/api/proof/{first['doc']}/pdf")
    assert whole.headers["content-type"] == "application/pdf" and whole.content == TWO


def test_page_requests_cannot_reach_other_files():
    c = TestClient(main.app)
    assert c.get("/api/proof/..%2Flibrary/pdf").status_code == 404
    assert c.get(f"/api/proof/{'a' * 32}/pdf").status_code == 404 and c.get(f"/api/proof/{'a' * 32}/1").status_code == 404


def test_the_whole_web_page_is_shown_around_the_words():
    ik()
    r = proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY)
    ps = library.documents()[0]["paragraphs"]
    assert r["before"] + ["".join(r["hit"])] + r["after"] == [p["text"] for p in ps]
    assert r["hit"][1] == PAY and (r["passage"], r["passages"]) == (len(r["before"]) + 1, len(ps)) and not r["cut"]


def test_a_very_long_web_page_is_cut_and_says_so(monkeypatch):
    monkeypatch.setattr(proof, "PAGE_TEXT", 0)
    ik()
    r = proof.make("https://indiankanoon.org/doc/7/#p_2", quote=PAY)
    assert r["cut"] and r["hit"][1] == PAY
