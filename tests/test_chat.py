"""Offline tests: follow-up questions about a saved answer are answered from sources, checked and kept with it."""
import os
import time

os.environ.setdefault("ANTHROPIC_API_KEY", "test-not-used")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import answers, chat, research, sources  # noqa: E402
from app.main import app  # noqa: E402

SRC = {"doc": "Asha Rao vs State of Goa on 1 May, 2020", "court": "Supreme Court of India", "para": "7", "url": "https://x/1", "text": "Notice is mandatory."}
RESULT = {"question": "Is notice needed before eviction?", "short_answer": "Yes.", "plain_summary": [], "next_steps": [], "gaps": [], "warnings": [],
          "law": [{"text": "Notice is needed.", "sources": [SRC]}], "authorities": [SRC | {"quote": "Notice is mandatory.", "proposition": "So held."}],
          "application": [], "risks": []}
NEW = {"title": "Fresh Case vs Union Of India on 2 June, 2021", "court": "Supreme Court of India", "url": "https://x/2",
       "paragraphs": [{"n": "3", "text": "Oral notice of eviction is not enough."}]}
H = {"X-Justifi": "1", "host": "localhost:8000"}


@pytest.fixture(autouse=True)
def files(monkeypatch, tmp_path):
    monkeypatch.setattr(answers, "DATA", tmp_path / "answers.json")
    monkeypatch.setattr(chat.library, "documents", lambda: [NEW])


def fake(monkeypatch, search, reply):
    seen = {"found": 0}
    plan = chat.FollowPlan(search=search, searches=["oral notice"], sections=[], cases=[], plain="Is oral notice of eviction enough?")
    monkeypatch.setattr(chat, "plan", lambda a, turns, q: plan)

    def find(p, show=None):
        seen["found"] += 1
        return {"urls": ["https://x/2"], "passages": [], "notes": ["Indian Kanoon could not be searched completely for this answer."]}

    def write(a, turns, q, passages):
        seen.update(passages=passages, turns=list(turns))
        return reply(passages)
    monkeypatch.setattr(sources, "find", find)
    monkeypatch.setattr(chat, "write", write)
    return seen


def by_doc(passages, word):
    return next(p["id"] for p in passages if word in p["doc"])


def test_reply_uses_the_answers_own_sources_and_is_kept_with_it(monkeypatch):
    i = answers.save(RESULT)
    seen = fake(monkeypatch, False, lambda ps: chat.Reply(answer="Yes.", points=[chat.Point(text="It is mandatory.", sources=[by_doc(ps, "Asha")]),
                                                                              chat.Point(text="Unbacked.", sources=["P99"])], check=[]))
    turn = chat.reply(i, "Even for one month?")
    assert seen["found"] == 0
    assert turn["points"][0]["sources"][0]["url"] == "https://x/1" and turn["points"][1]["sources"] == []
    kept = answers.get(i)
    assert [t["question"] for t in kept["chat"]] == ["Even for one month?"] and kept["short_answer"] == "Yes."
    chat.reply(i, "And orally?")
    assert [t["question"] for t in seen["turns"]] == ["Even for one month?"]
    assert answers.listing()[0]["followups"] == 2


def test_a_new_issue_is_searched_and_an_unknown_case_is_flagged(monkeypatch):
    i = answers.save(RESULT)
    seen = fake(monkeypatch, True, lambda ps: chat.Reply(answer="No. Invented Person v. Imaginary Mills says so.",
                                                       points=[chat.Point(text="Oral notice fails.", sources=[by_doc(ps, "Fresh")])], check=[]))
    turn = chat.reply(i, "Is oral notice enough?")
    assert seen["found"] == 1 and turn["points"][0]["sources"][0]["url"] == "https://x/2"
    assert len(turn["warnings"]) == 1 and "Kanoon" in turn["check"][0]


def test_a_source_from_an_earlier_reply_can_be_cited_again(monkeypatch):
    i = answers.save(RESULT)
    fake(monkeypatch, True, lambda ps: chat.Reply(answer="A", points=[chat.Point(text="x", sources=[by_doc(ps, "Fresh")])], check=[]))
    chat.reply(i, "Is oral notice enough?")
    monkeypatch.setattr(chat.library, "documents", lambda: [])
    seen = fake(monkeypatch, False, lambda ps: chat.Reply(answer="B", points=[], check=[]))
    chat.reply(i, "Explain that again")
    assert [p["url"] for p in seen["passages"]].count("https://x/2") == 1


def test_a_new_answer_to_the_same_question_keeps_the_follow_ups():
    i = answers.save(RESULT)
    answers.add_turn(i, {"question": "More?"})
    j = answers.save(RESULT | {"short_answer": "NEW"})
    a = answers.get(j)
    assert a["short_answer"] == "NEW" and a["id"] == j and [t["question"] for t in a["chat"]] == ["More?"]


def test_finished_research_can_be_asked_about(monkeypatch):
    monkeypatch.setattr(research, "answer", lambda q, progress: RESULT)
    monkeypatch.setattr(research.proof, "warm", lambda r: None)
    r = finish(research.start(RESULT["question"]))["result"]
    assert answers.get(r["id"]) and r["chat"] == []


def finish(job):
    for _ in range(200):
        if research.job(job)["status"] != "running":
            break
        time.sleep(0.02)
    return research.job(job)


def test_follow_up_over_the_api(monkeypatch):
    c, i = TestClient(app), answers.save(RESULT)
    fake(monkeypatch, False, lambda ps: chat.Reply(answer="Yes.", points=[], check=[]))
    job = c.post(f"/api/answers/{i}/chat", json={"question": "Why?"}, headers=H).json()["id"]
    assert finish(job)["result"]["answer"] == "Yes."
    assert c.post(f"/api/answers/{i}/chat", json={"question": "  "}, headers=H).status_code == 400
    assert c.post("/api/answers/none/chat", json={"question": "Why?"}, headers=H).status_code == 404


def test_the_page_is_told_what_is_being_looked_up_and_read(monkeypatch):
    i = answers.save(RESULT)
    fake(monkeypatch, True, lambda ps: chat.Reply(answer="A", points=[], check=[]))
    told = []
    chat.reply(i, "Is oral notice enough?", lambda stage, **info: told.append((stage, info)))
    assert told[1] == ("read", {"looking": ["oral notice"]})
    stage, info = told[-1]
    titles = [f["title"] for f in info["found"]]
    assert stage == "write" and any("Fresh" in t for t in titles) and len(titles) == len(set(titles))
