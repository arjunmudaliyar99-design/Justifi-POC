"""Finished answers, kept so they can be opened again without using the API."""
import uuid
from datetime import datetime
from pathlib import Path

from . import store

DATA = Path(__file__).resolve().parent.parent / "data" / "answers.json"


def _key(question: str) -> str:
    return " ".join(question.lower().split())


def save(result: dict, saved: str = "") -> str:
    """Add an answer. A newer answer to the same question replaces the old one, but a backup draft never replaces a full answer."""
    row = {"id": uuid.uuid4().hex[:12], "saved": saved or datetime.now().isoformat(timespec="seconds"), "result": result}
    with store.lock:
        rows = store.read(DATA, [])
        full = [r for r in rows if _key(r["result"]["question"]) == _key(result["question"]) and not r["result"].get("draft")]
        if result.get("draft") and full:
            return full[0]["id"]
        if old := next((r for r in rows if _key(r["result"]["question"]) == _key(result["question"])), None):
            row["chat"] = old.get("chat", [])  # the lawyer's follow-ups are never lost
        others = [r for r in rows if _key(r["result"]["question"]) != _key(result["question"])]
        store.write(DATA, [row] + others)
    return row["id"]


def listing() -> list[dict]:
    return [{"id": r["id"], "saved": r["saved"], "question": r["result"]["question"], "draft": bool(r["result"].get("draft")),
             "followups": len(r.get("chat", []))} for r in store.read(DATA, [])]


def get(answer_id: str) -> dict | None:
    return next((r["result"] | {"id": r["id"], "saved": r["saved"], "chat": r.get("chat", [])} for r in store.read(DATA, []) if r["id"] == answer_id), None)


def add_turn(answer_id: str, turn: dict) -> dict:
    """Keep a follow-up question and its reply with the answer."""
    turn = turn | {"saved": datetime.now().isoformat(timespec="seconds")}
    with store.lock:
        rows = store.read(DATA, [])
        for r in rows:
            if r["id"] == answer_id:
                r["chat"] = r.get("chat", []) + [turn]
                store.write(DATA, rows)
    return turn


def remove(answer_id: str) -> None:
    with store.lock:
        store.write(DATA, [r for r in store.read(DATA, []) if r["id"] != answer_id])
