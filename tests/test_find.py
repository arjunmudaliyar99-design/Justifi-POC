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
    assert [s for s, _ in seen] == ["search", "read", "write"] and seen[2][1]["found"][0]["title"].startswith("Case 5")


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
