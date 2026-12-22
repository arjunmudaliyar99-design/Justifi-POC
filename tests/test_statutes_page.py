"""Offline tests: the wording of a section is saved, not only its heading."""
import httpx

from app import scraper

PAGE = """<html><body><div class="akoma-ntoso"><h2 class="doc_title">The Dowry Prohibition Act, 1961</h2>
<section class="akn-section" id="section_3"><h3>3. Penalty for giving or taking dowry.</h3>
<section class="akn-subsection" id="s3_1"><span class="akn-num">(1)</span><span class="akn-content"><span class="akn-p">If any person takes dowry, he shall be
punishable for a term not less than five years.</span></span></section>
<section class="akn-subsection" id="s3_2"><span class="akn-num">(2)</span><span class="akn-content"><span class="akn-p">%s</span></span></section></section>
<h2>THE SCHEDULE</h2><table class="akn-table"><tr><th>Breach</th><th>Penalty</th></tr><tr><td>Security safeguards</td><td>two hundred and fifty crore rupees</td></tr></table>
</div></body></html>"""


def fetch(monkeypatch, filler):
    r = httpx.Response(200, text=PAGE % filler, headers={"content-type": "text/html"})
    monkeypatch.setattr(scraper, "_polite_get", lambda *a, **k: r)
    return scraper.fetch("https://indiankanoon.org/doc/1/")["blocks"]


def test_section_wording_is_kept_with_its_heading(monkeypatch):
    b = fetch(monkeypatch, "Short.")
    assert b[0]["anchor"] == "section_3"
    assert b[0]["text"].startswith("3. Penalty for giving or taking dowry.") and "not less than five years" in b[0]["text"]


def test_long_section_is_split_and_every_part_names_the_section(monkeypatch):
    parts = [x["text"] for x in fetch(monkeypatch, "word " * 330) if "word" in x["text"] or "five years" in x["text"]]
    assert len(parts) == 2 and all(p.startswith("3. Penalty") for p in parts)


def test_penalty_table_is_kept(monkeypatch):
    assert any("Security safeguards" in x["text"] and "two hundred and fifty crore" in x["text"] for x in fetch(monkeypatch, "Short."))


def test_page_of_one_subsection_is_kept(monkeypatch):
    page = """<html><body><div class="akoma-ntoso"><h2 class="doc_title">Section 6(4) in The Act</h2>
    <section class="akn-subsection" id="s6_4"><span class="akn-num">(4)</span><span class="akn-content">Consent may be withdrawn at any time.</span></section></div></body></html>"""
    r = httpx.Response(200, text=page, headers={"content-type": "text/html"})
    monkeypatch.setattr(scraper, "_polite_get", lambda *a, **k: r)
    assert scraper.fetch("https://indiankanoon.org/doc/2/")["blocks"][0]["text"] == "Section 6(4) in The Act (4) Consent may be withdrawn at any time."


def test_wording_placed_beside_the_heading_is_kept(monkeypatch):
    page = """<html><body><div class="akoma-ntoso"><h2 class="doc_title">BNS</h2><div>
    <section class="akn-section" id="section_85"><h3>85. Cruelty.</h3></section><section class="akn-subsection">May extend to three years.</section>
    <section class="akn-section" id="section_86"><h3>86. Defined.</h3></section><section class="akn-subsection">Wilful conduct.</section></div></div></body></html>"""
    r = httpx.Response(200, text=page, headers={"content-type": "text/html"})
    monkeypatch.setattr(scraper, "_polite_get", lambda *a, **k: r)
    b = [x["text"] for x in scraper.fetch("https://indiankanoon.org/doc/3/")["blocks"]]
    assert b == ["85. Cruelty. May extend to three years.", "86. Defined. Wilful conduct."]


def test_schedules_are_kept_and_split_by_row(monkeypatch):
    rows = "".join(f"<tr><td>{n}</td><td>Offence {n} {'detail ' * 20}</td><td>Non-bailable</td></tr>" for n in range(20))
    page = f"""<html><body><div class="akoma-ntoso"><h2 class="doc_title">BNSS</h2>
    <section class="akn-section" id="section_1"><h3>1. Title.</h3><span class="akn-p">Short title.</span></section>
    <div class="akn-attachment"><h2>THE FIRST SCHEDULE</h2><span class="akn-p">(1) Entries are explained here.</span><table>{rows}</table></div></div></body></html>"""
    r = httpx.Response(200, text=page, headers={"content-type": "text/html"})
    monkeypatch.setattr(scraper, "_polite_get", lambda *a, **k: r)
    b = [x["text"] for x in scraper.fetch("https://indiankanoon.org/doc/4/")["blocks"]][1:]
    assert all(x.startswith("THE FIRST SCHEDULE") and len(x) < 2000 for x in b) and len(b) > 1
    text = " ".join(b)
    assert "Entries are explained here." in text and all(text.count(f"Offence {n} ") == 1 for n in range(20))
