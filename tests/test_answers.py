"""Offline tests: finished answers are kept, so opening one again costs nothing."""
import os
import time

os.environ.setdefault("ANTHROPIC_API_KEY", "test-not-used")

import pytest  # noqa: E402

from app import answers, research  # noqa: E402

RESULT = {"question": "What is the  notice period?", "short_answer": "S", "authorities": []}


@pytest.fixture(autouse=True)
def files(monkeypatch, tmp_path):
    monkeypatch.setattr(answers, "DATA", tmp_path / "answers.json")


def test_saved_answer_can_be_listed_and_opened():
    i = answers.save(RESULT)
    row = answers.listing()[0]
    assert (row["id"], row["question"]) == (i, RESULT["question"]) and row["saved"]
    assert answers.get(i)["short_answer"] == "S"


def test_same_question_keeps_only_the_newest_answer():
    answers.save(RESULT)
    answers.save(RESULT | {"question": "what is the notice period?", "short_answer": "NEW"})
    assert len(answers.listing()) == 1
    assert answers.get(answers.listing()[0]["id"])["short_answer"] == "NEW"


def test_list_says_which_answers_are_drafts():
    answers.save(RESULT)
    answers.save(RESULT | {"question": "Another?", "draft": True})
    assert [r["draft"] for r in answers.listing()] == [True, False]


def test_answer_can_be_removed():
    i = answers.save(RESULT)
    answers.remove(i)
    assert answers.listing() == [] and answers.get(i) is None


def test_finished_research_is_saved(monkeypatch):
    monkeypatch.setattr(research, "answer", lambda q, progress: RESULT)
    job = research.start("What is the notice period?")
    for _ in range(100):
        if research.job(job)["status"] != "running":
            break
        time.sleep(0.02)
    assert research.job(job)["status"] == "done"
    assert len(answers.listing()) == 1


def test_new_question_without_credit_still_finds_saved_passages(monkeypatch):
    docs = [{"title": "Rent case", "court": "HC", "url": "https://x/1", "paragraphs": [{"n": "4", "text": "The tenant must deposit arrears of rent."}]},
            {"title": "Other", "court": "SC", "url": "https://x/2", "paragraphs": [{"n": "1", "text": "Company winding up."}]}]
    monkeypatch.setattr(research.library, "documents", lambda: docs)
    found = research.passages_only("tenant did not deposit rent")
    assert [(p["doc"], p["n"]) for p in found] == [("Rent case", "4")]


def test_requests_for_another_host_name_are_refused():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    assert c.get("/api/answers", headers={"host": "evil.example"}).status_code == 400
    assert c.get("/api/answers", headers={"host": "localhost:8000"}).status_code == 200
