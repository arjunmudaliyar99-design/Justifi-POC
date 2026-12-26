"""A firm's own past case files: read safely, kept apart, labelled, and never sent to a search service."""
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import answers, backup, chat, library, main, own_cases, proof, research, sources
from tests.test_proof import pdf

HEAD = {"x-justifi": "1"}
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
FACT = "The tenant Zorawar Qadri handed over the keys and we argued that the security deposit must be refunded with interest."


def docx(*paras, body="", xml=None):
    inner = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paras) + body
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", xml if xml is not None else f"<?xml version='1.0'?><w:document {W}><w:body>{inner}</w:body></w:document>")
    return out.getvalue()


@pytest.fixture(autouse=True)
def private_data(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "DATA", tmp_path / "library.json")
    monkeypatch.setattr(own_cases, "DATA", tmp_path / "own_cases.json")
    monkeypatch.setattr(answers, "DATA", tmp_path / "answers.json")
    monkeypatch.setattr(proof, "DIR", tmp_path / "proof")


def refused(name, raw):
    with pytest.raises(ValueError) as e:
        own_cases.add(name, raw)
    assert own_cases.documents() == []
    return str(e.value)


def test_word_file_with_a_table_and_short_lines_is_read_whole():
    table = "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Deposit</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Rs 3,00,000</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    own_cases.add("Qadri v Rao.docx", docx("Short line.", FACT, body=table))
    [d] = own_cases.documents()
    text = " ".join(p["text"] for p in d["paragraphs"])
    assert d["title"] == "Qadri v Rao" and "Short line." in text and FACT in text and "Deposit | Rs 3,00,000" in text


def test_pdf_file_is_read():
    own_cases.add("old.pdf", pdf([FACT[:60], FACT[60:]], ["Page two has the order of the court in this old matter."]))
    text = " ".join(p["text"] for p in own_cases.documents()[0]["paragraphs"])
    assert "security deposit must be refunded" in text and "Page two" in text


def test_unreadable_files_get_a_clear_message_and_are_not_saved():
    assert "scan" in refused("a.pdf", pdf([""]))
    assert "damaged" in refused("a.pdf", b"%PDF-1.4 rubbish")
    assert "damaged" in refused("a.docx", b"PK rubbish")
    assert ".docx" in refused("a.doc", b"\xd0\xcf\x11\xe0")
    assert "PDF or Word" in refused("a.exe", b"MZ")
    assert "no text" in refused("a.docx", docx("Hi"))
    assert "password" in refused("a.docx", b"\xd0\xcf\x11\xe0" + b"0" * 99)


def test_hostile_word_files_are_refused(monkeypatch):
    bomb = f'<!DOCTYPE x [<!ENTITY a "aaaa">]><w:document {W}><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>'
    assert "damaged" in refused("a.docx", docx(xml=bomb))
    assert "damaged" in refused("a.docx", docx(xml=bomb.encode("utf-16")))
    monkeypatch.setattr(own_cases, "MAX_XML", 1000)
    assert "too large" in refused("a.docx", docx("a" * 5000))


def test_file_names_cannot_leave_the_folder():
    d = own_cases.add("..\\..\\etc/<b>x</b>\n.docx", docx(FACT))
    assert "/" not in d["title"] and "\\" not in d["title"] and "\n" not in d["title"]


def test_same_file_twice_is_refused_and_can_be_added_again_after_removal():
    d = own_cases.add("a.docx", docx(FACT))
    with pytest.raises(ValueError, match="already"):
        own_cases.add("b.docx", docx(FACT))
    own_cases.remove(d["id"])
    assert own_cases.documents() == [] and own_cases.add("a.docx", docx(FACT))


def test_upload_list_and_remove_through_the_page(monkeypatch):
    c = TestClient(main.app)
    r = c.post("/api/own-cases", files={"file": ("a.docx", docx(FACT))}, headers=HEAD)
    assert r.status_code == 200 and c.get("/api/own-cases").json()[0]["title"] == "a"
    assert "paragraphs" not in c.get("/api/own-cases").json()[0]
    assert c.post("/api/own-cases", files={"file": ("a.docx", docx(FACT))}).status_code == 403
    monkeypatch.setattr(own_cases, "MAX_FILE", 10)
    big = c.post("/api/own-cases", files={"file": ("b.docx", docx(FACT))}, headers=HEAD)
    assert big.status_code == 400 and "too large" in big.json()["detail"]
    c.delete("/api/own-cases/" + r.json()["id"], headers=HEAD)
    assert c.get("/api/own-cases").json() == []


def test_only_relevant_files_are_used_and_they_stay_out_of_the_library():
    own_cases.add("a.docx", docx(FACT))
    [p] = own_cases.relevant("Must a landlord refund the security deposit with interest after the tenant hands over the keys?")
    assert p["court"] == own_cases.LABEL and p["url"].startswith("own:")
    assert own_cases.relevant("Can a wife claim maintenance under section 125?") == []
    assert library.documents() == []


def test_own_case_is_never_an_authority_and_the_writer_is_told():
    p = {"id": "P1", "doc": "a", "court": own_cases.LABEL, "n": "", "url": "own:x#c0", "text": FACT}
    d = research.Draft(short_answer="Yes.", plain_summary=[], law=[], risks=[], next_steps=[], gaps=[],
                       authorities=[research.Authority(passage="P1", proposition="x", quote=FACT)],
                       application=[research.Point(text="We argued this before.", sources=["P1"])])
    r = research.assemble(d, [p])
    assert r["authorities"] == [] and r["application"][0]["sources"][0]["url"] == "own:x#c0"
    assert "not a judgment" in research.write_prompt("q", [p])
    assert "not a judgment" not in research.write_prompt("q", [p | {"court": "Supreme Court of India", "url": "https://x/1"}])


def test_answer_uses_own_case_but_searches_and_backup_never_see_it(monkeypatch):
    own_cases.add("Qadri v Rao.docx", docx(FACT))
    searched, wrote = [], {}
    monkeypatch.setattr(sources, "plan", lambda q: sources.Plan(searches=["security deposit refund"], sections=[], cases=[], plain=q))
    monkeypatch.setattr(sources, "find", lambda p, show=None: searched.append(p.model_dump_json()) or {"urls": [], "passages": [], "notes": []})
    monkeypatch.setattr(sources, "follow", lambda ps: searched.append(json.dumps(ps)) or ([], []))
    empty = research.Draft(short_answer="Yes.", plain_summary=[], law=[], authorities=[], application=[], risks=[], next_steps=[], gaps=[])

    def write(q, ps, share=None):
        wrote["docs"] = [p["doc"] for p in ps]
        return empty
    monkeypatch.setattr(research, "write", write)
    monkeypatch.setattr(research, "missing_authorities", lambda *a: [])
    r = research.full_answer("Must a landlord refund the security deposit with interest once the tenant hands over the keys?")
    assert wrote["docs"] == ["Qadri v Rao"] and r["judgments_read"] == 0
    assert "Qadri" not in "".join(searched) and "Zorawar" not in "".join(searched)
    monkeypatch.setattr(backup, "write", lambda *a: pytest.fail("the free backup model was given a private file"))
    with pytest.raises(research.WriteFailed):
        research.draft_answer("Must a landlord refund the security deposit with interest once the tenant hands over the keys?")


def test_follow_up_search_plan_never_sees_an_answer_built_on_own_cases():
    src = {"doc": "Qadri v Rao", "court": own_cases.LABEL, "para": "", "url": "own:x#c0", "text": FACT}
    a = {"question": "Deposit?", "short_answer": "As in Zorawar Qadri.", "law": [], "authorities": [], "risks": [], "next_steps": [], "gaps": [],
         "application": [{"text": "Qadri helps.", "sources": [src]}]}
    assert "Qadri" not in chat.context_for_search(a, [])
    a["application"] = [{"text": "Rent law helps.", "sources": []}]
    assert "Rent law helps." in chat.context_for_search(a, [])
    turn = {"question": "More?", "answer": "Zorawar won.", "points": [{"text": "x", "sources": [src]}]}
    assert "Zorawar" not in chat.context_for_search(a, [turn]) and "More?" in chat.context_for_search(a, [turn])


def test_proof_shows_the_word_file_text_and_the_pdf_page():
    w = own_cases.add("w.docx", docx("An opening paragraph that is long enough to stand alone.", FACT))
    r = proof.make(f"own:{w['id']}#c1", text=FACT, wait=False)
    assert r["kind"] == "text" and r["hit"][1] == FACT and r["label"] == own_cases.LABEL and "pending" not in r and r["source_url"] == ""
    f = own_cases.add("p.pdf", pdf(["This is the first page of the old case file kept here."], [FACT[:60], FACT[60:]]))
    text = own_cases.documents()[1]["paragraphs"][-1]["text"]
    r = proof.make(f"own:{f['id']}#c1", text=text, wait=False)
    assert r["kind"] == "pdf" and r["label"] == own_cases.LABEL and r["pages"][-1]["page"] == 2
    own_cases.remove(f["id"])
    assert proof.pdf_file(r["doc"]) is None and proof.image(r["pages"][0]["image"].split("/")[-1]) is None
    assert proof.make(f"own:{f['id']}#c1", text=text)["kind"] == "none"


def test_an_uncited_own_case_still_keeps_the_answer_away_from_the_search_step(monkeypatch):
    a = {"question": "Deposit?", "short_answer": "Zorawar won.", "law": [], "authorities": [], "risks": [], "next_steps": [], "gaps": [], "application": []}
    assert "Zorawar" not in chat.context_for_search(a | {"used_own": True}, [])
    turn = {"question": "More?", "answer": "Zorawar won.", "points": [], "used_own": True}
    assert "Zorawar" not in chat.context_for_search(a | {"short_answer": "Yes."}, [turn])
    assert "Zorawar" not in chat.context_for_search(a | {"short_answer": "Yes."}, [turn] + [turn | {"used_own": False, "answer": "ok"}] * 9)


def test_too_much_text_is_refused(monkeypatch):
    monkeypatch.setattr(own_cases, "MAX_TEXT", 100)
    assert "too much text" in refused("a.docx", docx(FACT, FACT))
    assert "too much text" in refused("a.pdf", pdf([FACT[:60], FACT[60:]], [FACT[:60]]))


def test_a_table_inside_a_table_is_read_once():
    cell = "<w:tc><w:p><w:r><w:t>INNERMOST</w:t></w:r></w:p></w:tc>"
    for _ in range(6):
        cell = f"<w:tc><w:tbl><w:tr>{cell}</w:tr></w:tbl><w:p/></w:tc>"
    own_cases.add("a.docx", docx(FACT, body=f"<w:tbl><w:tr>{cell}</w:tr></w:tbl>"))
    assert " ".join(p["text"] for p in own_cases.documents()[0]["paragraphs"]).count("INNERMOST") == 1


def test_a_failed_removal_can_be_repeated_and_leaves_nothing(monkeypatch):
    f = own_cases.add("p.pdf", pdf([FACT[:60], FACT[60:]]))
    text = own_cases.documents()[0]["paragraphs"][0]["text"]
    assert proof.make(f"own:{f['id']}#c0", text=text)["kind"] == "pdf"
    (proof.DIR / "broken.json").write_text("{", encoding="utf-8")
    real = own_cases._delete
    monkeypatch.setattr(own_cases, "_delete", lambda p: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(PermissionError):
        own_cases.remove(f["id"])
    assert own_cases.documents()
    monkeypatch.setattr(own_cases, "_delete", real)
    own_cases.remove(f["id"])
    assert own_cases.documents() == [] and [x.name for x in proof.DIR.iterdir()] == ["broken.json"]


def test_a_proof_made_while_the_file_is_removed_is_not_kept(monkeypatch):
    f = own_cases.add("p.pdf", pdf([FACT[:60], FACT[60:]]))
    text = own_cases.documents()[0]["paragraphs"][0]["text"]
    real = proof._draw
    monkeypatch.setattr(proof, "_draw", lambda *a: (real(*a), own_cases.remove(f["id"]))[0])
    assert proof.make(f"own:{f['id']}#c0", text=text)["kind"] == "none"
    assert list(proof.DIR.iterdir()) == []
