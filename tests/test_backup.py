"""Offline tests: the free OpenRouter backup used when the Claude API is unavailable."""
import json

import anthropic
import httpx
import pytest

from app import answers, backup, research

PASSAGE = {"id": "P1", "doc": "Ram vs Shyam", "court": "HC", "n": "4", "url": "https://x/1", "text": "The deposit must be returned within one month."}
DRAFT = {"short_answer": "Yes.", "law": [{"text": "Return it.", "sources": ["P1"]}],
         "authorities": [{"passage": "P1", "proposition": "Deposit is returned.", "quote": "The deposit must be returned within one month."}],
         "application": [], "risks": [], "next_steps": [], "plain_summary": [], "gaps": []}


def reply(text, status=200):
    return httpx.Response(status, json={"model": "free/one", "choices": [{"message": {"content": text}, "finish_reason": "stop"}]},
                          request=httpx.Request("POST", backup.URL))


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    monkeypatch.setattr(backup, "MODELS", ["free/one", "free/two"])


def test_reads_json_even_inside_a_code_block(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: reply("Here it is:\n```json\n" + json.dumps(DRAFT) + "\n```"))
    draft, model = backup.write("prompt", research.Draft)
    assert draft.short_answer == "Yes." and model == "free/one"


def test_moves_to_the_next_model_when_one_is_busy_or_garbled(monkeypatch):
    for bad in (reply("busy", 429), reply("not json")):
        replies = iter([bad, reply(json.dumps(DRAFT))])
        monkeypatch.setattr(httpx, "post", lambda *a, **k: next(replies))
        assert backup.write("prompt", research.Draft)[0].short_answer == "Yes."


def test_all_models_failing_gives_a_plain_message(monkeypatch):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: reply("busy", 429))
    with pytest.raises(backup.BackupFailed, match="busy"):
        backup.write("prompt", research.Draft)


def no_credit(*a, **k):
    r = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com"))
    raise anthropic.BadRequestError("Your credit balance is too low", response=r, body=None)


def test_new_question_gets_a_marked_draft_when_claude_has_no_credit(monkeypatch):
    monkeypatch.setattr(research.sources, "plan", no_credit)
    monkeypatch.setattr(research, "retrieve", lambda *a, **k: [PASSAGE])
    monkeypatch.setattr(httpx, "post", lambda *a, **k: reply(json.dumps(DRAFT)))
    r = research.answer("Can a landlord keep the deposit?")
    assert r["draft"] and r["model"] == "free/one" and r["authorities"][0]["quote"]


def test_without_a_key_the_claude_error_is_shown(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setattr(research.sources, "plan", no_credit)
    with pytest.raises(anthropic.BadRequestError):
        research.answer("Can a landlord keep the deposit?")


def test_a_draft_never_replaces_a_full_saved_answer(monkeypatch, tmp_path):
    monkeypatch.setattr(answers, "DATA", tmp_path / "answers.json")
    answers.save({"question": "Q one?", "short_answer": "full"})
    answers.save({"question": "Q one?", "short_answer": "draft", "draft": True})
    answers.save({"question": "Q two?", "short_answer": "draft", "draft": True})
    got = {a["question"]: answers.get(a["id"])["short_answer"] for a in answers.listing()}
    assert got == {"Q one?": "full", "Q two?": "draft"}
