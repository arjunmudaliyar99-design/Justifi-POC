"""Offline test: the updates page reads the library once, however many judgments it lists."""
from app import updates


def test_overview_reads_the_library_once(monkeypatch):
    reads = []
    monkeypatch.setattr(updates.library, "_load", lambda: reads.append(1) or [
        {"id": "a", "title": "A", "url": "https://x/1", "issue": 1, "paragraphs": []}])
    monkeypatch.setattr(updates, "_load", lambda: {"1": {"results": [{"url": "https://x/1"}, {"url": "https://x/2"}]}})
    monkeypatch.setattr(updates.issues, "every", lambda: [{"id": 1, "title": "T", "topic": "t"}])
    assert [r["imported"] for r in updates.overview()[0]["results"]] == [True, False]
    assert len(reads) == 1
