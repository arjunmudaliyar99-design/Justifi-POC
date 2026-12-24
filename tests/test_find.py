"""The new search: legal databases only, never the open web."""
import httpx
import pytest

from app import kanoon, library, research, sources, vaquill

IK = "https://indiankanoon.org"


@pytest.fixture(autouse=True)
def fake(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "DATA", tmp_path / "library.json")
    monkeypatch.setattr(library, "REMOVED", tmp_path / "removed.json")
    monkeypatch.setenv("INDIANKANOON_API_TOKEN", "x")
    monkeypatch.setenv("VAQUILL_API_KEY", "x")
    monkeypatch.setattr(kanoon, "document", lambda tid: {"title": f"Case {tid} vs State on 1 May, 2020", "court": "SC", "year": "2020",
                        "text": "", "blocks": [{"anchor": "p_1", "text": f"1. In document {tid} the licence had expired and eviction followed."}]})
    monkeypatch.setattr(kanoon, "search", lambda q: [])
    monkeypatch.setattr(vaquill, "search", lambda q: [])


def hit(tid, title="Asha Rao vs Goa Housing on 1 May, 2020", cited=0, date="2020-05-01"):
    return {"tid": tid, "title": title, "court": "SC", "date": date, "cited_by": cited}


PLAN = sources.Plan(searches=["licence expired eviction"], sections=["section 24 Maharashtra Rent Control Act"],
                    cases=["Asha Rao v. Goa Housing"], plain="Can a licensee be evicted after expiry?")


def test_found_judgments_are_read_and_saved_once(monkeypatch):
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("5")] if "judgments" in q else [])
    assert sources.find(PLAN)["urls"] == [f"{IK}/doc/5/"]
    monkeypatch.setattr(kanoon, "document", lambda tid: pytest.fail("already saved"))
    assert sources.find(PLAN)["urls"] == [f"{IK}/doc/5/"] and len(library.documents()) == 1


def test_a_named_case_needs_matching_parties(monkeypatch):
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("8", "Other vs Person"), hit("9")] if q.startswith("title:") else [])
    assert sources.find(PLAN)["urls"] == [f"{IK}/doc/9/"]


def test_a_section_must_have_the_right_number(monkeypatch):
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("1", "Section 124 in The Maharashtra Rent Control Act"),
                                                     hit("2", "Section 24 in The Maharashtra Rent Control Act, 1999")] if "laws" in q else [])
    assert sources.find(PLAN)["urls"] == [f"{IK}/doc/2/"]


def test_vaquill_passage_is_used_when_kanoon_does_not_have_it(monkeypatch):
    v = {"title": "Asha Rao v. Goa Housing", "court": "SC", "date": "2020-05-01", "text": "Held: licence over.", "url": "vaquill:z"}
    monkeypatch.setattr(vaquill, "search", lambda q: [v])
    [p] = sources.find(PLAN)["passages"]
    assert p["url"] == "vaquill:z" and p["text"] == v["text"] and p["doc"] == v["title"]


def test_same_judgment_from_both_is_kept_once_with_the_kanoon_link(monkeypatch):
    v = {"title": "Asha Rao v. Goa Housing", "court": "SC", "date": "2020-05-01", "text": "Held: licence over.", "url": "vaquill:z"}
    monkeypatch.setattr(vaquill, "search", lambda q: [v])
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("5")] if q.startswith("title:") else [])
    r = sources.find(PLAN)
    assert r["urls"] == [f"{IK}/doc/5/"] and r["passages"] == []


def test_one_database_failing_is_reported_not_fatal(monkeypatch):
    def down(q):
        raise httpx.ConnectError("no")
    monkeypatch.setattr(vaquill, "search", down)
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("5")] if "judgments" in q else [])
    r = sources.find(PLAN)
    assert r["urls"] and len(r["notes"]) == 1 and "Vaquill" in r["notes"][0]


def test_without_keys_only_the_library_is_used(monkeypatch):
    monkeypatch.delenv("INDIANKANOON_API_TOKEN")
    monkeypatch.delenv("VAQUILL_API_KEY")
    monkeypatch.setattr(kanoon, "search", lambda q: pytest.fail("no key"))
    r = sources.find(PLAN)
    assert r["urls"] == [] and len(r["notes"]) == 2


def test_removed_judgments_stay_out(monkeypatch):
    monkeypatch.setattr(library, "was_removed", lambda url: True)
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("5")])
    assert sources.find(PLAN)["urls"] == []


P = [{"id": "P15", "doc": "A vs B on 1 May, 2020", "court": "", "n": "", "url": "u", "text": "t"}]


@pytest.mark.parametrize("raw,clean", [
    ("The rule is settled (P15).", "The rule is settled."),
    ("Per P15, the licensor may prove it.", "Per A vs B, the licensor may prove it."),
    ("The passages do not state a period.", "The sources do not state a period."),
    ("No passage gives a duration.", "No source gives a duration."),
    ("On the passages, quashing is strong.", "On the sources, quashing is strong."),
    ("None of these passages, or P3, decides it.", "None of these sources, or P3, decides it."),
    ("It is not addressed in the saved passages.", "It is not addressed in the saved sources."),
    ("No passage covers the standard, though passages indicate it.", "No source covers the standard, though sources indicate it."),
    ("The easement is a right of passage over land.", "The easement is a right of passage over land."),
    ("The passage of time does not cure it.", "The passage of time does not cure it."),
    ("Safe passage through the plot is a right.", "Safe passage through the plot is a right."),
])
def test_internal_wording_never_reaches_the_reader(raw, clean):
    assert research.tidy(raw, P) == clean


def test_answer_never_searches_the_web(monkeypatch):
    from app import websearch
    monkeypatch.setattr(websearch, "run", lambda *a, **k: pytest.fail("web search used"))
    monkeypatch.setattr(sources, "plan", lambda q: PLAN)
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("5")])
    base = dict(short_answer="Yes.", plain_summary=["Yes."], law=[], authorities=[], application=[], risks=[], next_steps=[], gaps=["Check dates."])
    monkeypatch.setattr(research, "write", lambda *a, **k: research.Draft(**base))
    monkeypatch.setattr(research, "missing_authorities", lambda q, ps, d: [research.Authority(passage="P1", proposition="Evict", quote="eviction followed")])
    seen = []
    r = research.full_answer("Can the owner evict?", lambda stage, **info: seen.append((stage, info)))
    assert r["short_answer"] == "Yes." and r["judgments_read"] == 1
    assert r["authorities"][0]["quote"] == "eviction followed"  # an empty list is asked for again
    assert seen[1][1]["looking"] == [*PLAN.sections, *PLAN.searches]
    assert [s for s, _ in seen] == ["search", "read", "read", "write"] and seen[2][1]["found"]  # shown while reading
    assert seen[3][1]["found"][0]["title"].startswith("Case 5")


def test_search_is_limited_to_the_right_courts(monkeypatch):
    asked = []
    monkeypatch.setattr(kanoon, "search", lambda q: asked.append(q) or [])
    sources.find(PLAN.model_copy(update={"high_court": "bombay"}))
    assert "licence expired eviction doctypes: supremecourt,bombay" in asked


def test_authority_given_by_name_is_found_through_its_exact_quote():
    ps = [P[0] | {"id": "P1", "text": "Other words entirely."}, P[0] | {"id": "P2", "text": "The licence had expired and he must go."}]
    auth = lambda **k: research.Draft(short_answer="", plain_summary=[], law=[], application=[], risks=[], next_steps=[], gaps=[],  # noqa: E731
                                      authorities=[research.Authority(proposition="x", **k)])
    [a] = research.assemble(auth(passage="A vs B (Supreme Court)", quote="The licence had expired"), ps)["authorities"]
    assert a["text"] == ps[1]["text"] and a["quote"]
    [a] = research.assemble(auth(passage="[P2]", quote=""), ps)["authorities"]
    assert a["text"] == ps[1]["text"]
    assert research.assemble(auth(passage="A vs B", quote="words nobody wrote"), ps)["authorities"] == []


def test_slow_vaquill_does_not_hold_up_reading(monkeypatch):
    import threading
    read = threading.Event()
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("5")] if "supremecourt" in q or "judgments" in q else [])
    doc = kanoon.document
    monkeypatch.setattr(kanoon, "document", lambda tid: (read.set(), doc(tid))[1])
    monkeypatch.setattr(vaquill, "search", lambda q: [] if read.wait(5) else pytest.fail("reading waited for Vaquill"))
    assert sources.find(PLAN)["urls"]


def test_saved_answers_are_shown_without_internal_wording(tmp_path, monkeypatch):
    from app import answers
    monkeypatch.setattr(answers, "DATA", tmp_path / "a.json")
    quote = "the passages of the will were read out"
    i = answers.save({"question": "Q?", "short_answer": "On the passages, yes.", "gaps": ["The passages do not say."],
                      "law": [{"text": "These passages agree.", "sources": []}],
                      "authorities": [{"doc": "A", "proposition": "On the passages, x.", "quote": quote, "text": quote}]})
    from fastapi.testclient import TestClient
    from app.main import app
    a = TestClient(app).get(f"/api/answers/{i}").json()
    assert (a["short_answer"], a["gaps"], a["law"][0]["text"]) == ("On the sources, yes.", ["The sources do not say."], "These sources agree.")
    assert a["authorities"][0] == {"doc": "A", "proposition": "On the sources, x.", "quote": quote, "text": quote}


def says(doc, text):
    return {"id": "P1", "doc": doc, "court": "", "n": "1", "url": "", "text": text}


def test_a_case_several_judgments_rely_on_is_fetched(monkeypatch):
    ps = [says("A vs B", "As held in Arunkumar H. Shah HUF v. Avon Arcade Premises Co-operative Society Limited, the order is summary."),
          says("C vs D", "The Supreme Court in the case of Arunkumar H Shah HUF Vs Avon Arcade Premises Co-operative Society Ltd. held so."),
          says("E vs F", "Reliance on Ram Lal v. Shyam Lal is misplaced.")]
    asked = []
    found = [hit("6", "Arunkumar H. Shah Huf vs Avon Arcade Premises on 1 May, 2020") | {"court": "Bombay High Court"},
             hit("7", "Arunkumar H Shah Huf vs Avon Arcade Premises on 1 May, 2025") | {"court": "Supreme Court of India"}]
    monkeypatch.setattr(kanoon, "search", lambda q: asked.append(q) or found)
    assert sources.follow(ps) == ([f"{IK}/doc/7/"], [])  # the Supreme Court's own judgment, not the High Court's
    assert len(asked) == 1 and "shah" in asked[0]  # a case only one judgment names is not looked up
    assert [d["url"] for d in library.documents()] == [f"{IK}/doc/7/"]


def test_a_case_already_read_is_not_looked_up_again(monkeypatch):
    monkeypatch.setattr(kanoon, "search", lambda q: pytest.fail("already have it"))
    t = "In Asha Rao v. Goa Housing it was held so."
    assert sources.follow([says("Asha Rao vs Goa Housing on 1 May, 2020", "x"), says("C vs D", t), says("E vs F", t)]) == ([], [])


def test_following_references_never_breaks_an_answer(monkeypatch):
    def down(q):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(kanoon, "search", down)
    t = "In Asha Rao v. Goa Housing it was held so."
    assert sources.follow([says("C vs D", t), says("E vs F", t)]) == ([], ["asha rao vs goa housing"])


def test_daily_orders_are_not_taken_for_the_judgment(monkeypatch):
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("8") | {"court": "Supreme Court - Daily Orders"}])
    t = "In Asha Rao v. Goa Housing it was held so."
    urls, missing = sources.follow([says("C vs D", t), says("E vs F", t)])
    assert urls == [] and len(missing) == 1 and library.documents() == []


def test_passages_that_describe_an_unavailable_ruling_are_given_to_the_writer():
    para = lambda n, t: {"n": n, "text": t, "anchor": f"p_{n}"}  # noqa: E731
    docs = [{"id": "d1", "title": "C vs D", "court": "HC", "url": "u1", "paragraphs": [
        para("1", "Counsel relied on Asha Rao v. Goa Housing. " + "It was argued at length. " * 12), para("2", "Unrelated costs."),
        para("3", "The Supreme Court in Asha Rao v. Goa Housing held that the enquiry on title is summary. " + "Costs were reserved in the matter. " * 8)]}]
    got = research.described(["asha rao vs goa housing"], "is the enquiry on title summary", docs, [])
    assert got[0]["n"] == "3" and all(p["n"] != "2" for p in got)
    assert research.described(["asha rao vs goa housing"], "is the enquiry on title summary", docs, got) == []  # never twice


def test_the_middle_of_a_giant_paragraph_can_be_found():
    filler = "The matter was adjourned to another day for want of time. " * 200
    text = filler + "The easement of necessity survives the partition of land. " + filler
    docs = [{"id": "big", "title": "A vs B", "url": "u", "paragraphs": [{"n": "4", "text": text, "anchor": "p_4"}]}]
    best = research.retrieve("easement of necessity partition", docs)[0]
    assert "easement of necessity survives the partition of land." in best["text"]
    assert len(best["text"]) <= research.PASSAGE_CHARS and best["n"] == "4" and best["url"] == "u#p_4"
    assert best["text"] in text  # still the source's exact words, so quotes can be checked


def test_splitting_loses_nothing():
    for t in ("Short.", "One. " * 900, "x" * 5000, "No stops here " * 400):
        assert "".join(research._split(t)) == t and max(map(len, research._split(t))) <= research.PASSAGE_CHARS


def test_a_judge_with_a_middle_initial_is_not_a_case():
    assert sources.relied_on([says("A vs B", "Coram: Sandeep V. Marne, J."), says("C vs D", "Before Sandeep V. Marne, J.")]) == []


def test_one_slow_download_does_not_hold_up_the_answer(monkeypatch):
    import time
    fast = kanoon.document
    monkeypatch.setattr(sources, "READ_SECONDS", .5)
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("5"), hit("6", "Slow vs Case")] if "judgments" in q else [])
    monkeypatch.setattr(kanoon, "document", lambda tid: (time.sleep(3) if tid == "6" else None, fast(tid))[1])
    t = time.time()
    assert sources.find(PLAN)["urls"] == [f"{IK}/doc/5/"] and time.time() - t < 2


def test_judgments_are_shown_while_they_are_still_being_read(monkeypatch):
    seen = []
    monkeypatch.setattr(kanoon, "search", lambda q: [hit("5")] if "judgments" in q else [])
    sources.find(PLAN, lambda found: seen.append(found))
    assert seen == [[{"title": "Asha Rao vs Goa Housing on 1 May, 2020", "court": "SC"}]]


def test_library_changes_by_another_program_are_noticed():
    import json
    item = lambda n: {"title": n, "court": "", "year": "", "text": "", "url": n, "blocks": [{"anchor": "p_1", "text": f"1. {n} was heard at length today and the appeal was allowed with costs."}]}  # noqa: E731
    library.add_many([item("one")])
    docs = library.documents()
    docs.clear()  # a caller's list is its own
    assert len(library.documents()) == 1
    raw = json.loads(library.DATA.read_text(encoding="utf-8"))
    library.DATA.write_text(json.dumps(raw + [raw[0] | {"id": "zz", "url": "two"}]), encoding="utf-8")
    assert [d["url"] for d in library.documents()] == ["one", "two"]


@pytest.mark.parametrize("lead", ["Cite", "Rely on", "Distinguish", "Apply", "Use"])
def test_an_instruction_before_a_case_name_gives_no_false_warning(lead):
    p = P[0] | {"id": "P1", "doc": "Rajnesh vs Neha on 4 November, 2020", "text": "Rajnesh v. Neha"}
    draft = lambda step: research.Draft(short_answer="", plain_summary=[], law=[], authorities=[], application=[], risks=[], next_steps=[step], gaps=[])  # noqa: E731
    assert research.assemble(draft(f"{lead} Rajnesh v Neha for the affidavit."), [p])["warnings"] == []
    assert len(research.assemble(draft(f"{lead} Invented v Imaginary for this."), [p])["warnings"]) == 1


def test_a_sentence_ending_before_a_case_name_gives_no_false_warning():
    p = P[0] | {"id": "P1", "doc": "Js Steel Co Ltd vs Amod Stampings Pvt Ltd on 20 April, 2026", "text": "Held so."}
    draft = lambda text: research.Draft(short_answer=text, plain_summary=[], law=[], authorities=[], application=[], risks=[], next_steps=[], gaps=[])  # noqa: E731
    assert research.assemble(draft("This follows the Code. J.S. Steel v. Amod Stampings held so."), [p])["warnings"] == []
    w = research.assemble(draft("This follows the Code. Invented Traders v. Imaginary Mills held so."), [p])["warnings"]
    assert len(w) == 1 and w[0].startswith("Invented Traders v.")


def test_a_sentence_starting_after_a_case_name_gives_no_false_warning():
    p = P[0] | {"id": "P1", "doc": "Oriental Insurance Co vs Prithvi Raj on 24 January, 2008", "text": "Held so."}
    draft = lambda text: research.Draft(short_answer=text, plain_summary=[], law=[], authorities=[], application=[], risks=[], next_steps=[], gaps=[])  # noqa: E731
    assert research.assemble(draft("See Oriental Insurance v. Prithvi Raj. Swaran Singh is older."), [p])["warnings"] == []
    w = research.assemble(draft("See Oriental Insurance v. Smt. Invented Person. Swaran Singh is older."), [p])["warnings"]
    assert w[0].startswith("Oriental Insurance v. Smt. Invented Person is")


def test_a_schedule_the_question_asks_about_is_always_read():
    para = lambda t: {"n": "", "text": t}  # noqa: E731
    act = {"title": "THE DATA PROTECTION ACT, 2023", "url": "act", "paragraphs": [para(f"{n}. Consent of the platform for data. Penalties are in the Schedule.") for n in range(1, 60)]
           + [para("Schedule: Sl. No. 1. May extend to fifty crore rupees.")]}
    other = {"title": "The Mines Act, 1952", "url": "mines", "paragraphs": [para("Schedule: Sl. No. 1. Pits.")]}
    q = "What consent must a platform get under the Data Protection Act, 2023"
    texts = " ".join(p["text"] for p in research.retrieve(q + " and what are the penalties under the Schedule?", [act, other]))
    assert "fifty crore" in texts


def test_a_section_found_for_the_question_is_read_whole():
    para = lambda t: {"n": "", "text": t}  # noqa: E731
    sec = {"title": "Section 6 in THE DATA ACT, 2023", "url": "s6", "paragraphs": [para(f"({n}) Consent rule number {n}.") for n in range(1, 8)]}
    long = {"title": "Section 2 in THE DATA ACT, 2023", "url": "s2", "paragraphs": [para(f"({n}) Consent means this. " + "x " * 900) for n in range(1, 12)]}
    crowd = [{"title": f"A{n} vs B", "url": f"c{n}", "paragraphs": [para("Consent, consent, consent.")]} for n in range(80)]
    got = [p["url"] for p in research.retrieve("consent", [sec, long, *crowd], must=["s6", "s2"])]
    assert got.count("s6") == 7 and got.count("s2") < 11
