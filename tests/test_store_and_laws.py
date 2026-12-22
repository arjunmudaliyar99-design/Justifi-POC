"""Offline tests: safe file access while two things run at once, and automatic law changes."""
import os
import threading

os.environ.setdefault("ANTHROPIC_API_KEY", "test-not-used")

import pytest  # noqa: E402

from app import autoimport, lawchanges, library, research, store, websearch  # noqa: E402

URL = "https://www.livelaw.in/x"


def test_reads_never_see_a_half_written_file(tmp_path):
    f, bad = tmp_path / "a.json", []
    store.write(f, ["x" * 1000] * 500)

    def reader():
        for _ in range(100):
            try:
                assert len(store.read(f, [])) == 500
            except Exception as e:
                bad.append(e)
    ts = [threading.Thread(target=reader) for _ in range(3)]
    [t.start() for t in ts]
    for _ in range(60):
        store.write(f, ["x" * 1000] * 500)
    [t.join() for t in ts]
    assert bad == []


def test_broken_pdf_is_a_plain_error():
    with pytest.raises(ValueError):
        library.pdf_to_text(b"%PDF-1.4 broken")


@pytest.fixture
def laws(monkeypatch, tmp_path):
    monkeypatch.setattr(lawchanges, "STATE", tmp_path / "laws.json")
    box = {"text": ""}
    monkeypatch.setattr(websearch, "run", lambda *a, **k: ([{"title": "T", "url": URL}], box["text"]))
    return box


def test_found_change_is_listed_with_source_and_marked_to_confirm(laws):
    laws["text"] = f"CHANGE | {URL} | Old Act s.5 | New Act s.7 | 2026-11-01 | Tenancy"
    lawchanges.refresh()
    row = lawchanges.listing()["found"][0]
    assert (row["old"], row["new"], row["from"], row["url"], row["confirm"]) == ("Old Act s.5", "New Act s.7", "2026-11-01", URL, True)


@pytest.mark.parametrize("line", [
    "CHANGE | https://made.up/x | A | B | 2026-11-01 | S",   # link not in the results
    f"CHANGE | {URL} | A | B | soon | S",                     # no real date
])
def test_unsupported_change_is_ignored(laws, line):
    laws["text"] = line
    lawchanges.refresh()
    assert lawchanges.listing()["found"] == []


def test_same_change_is_not_listed_twice(laws):
    laws["text"] = f"CHANGE | {URL} | Old Act s.5 | New Act s.7 | 2026-11-01 | Tenancy"
    lawchanges.refresh()
    lawchanges.refresh()
    assert len(lawchanges.listing()["found"]) == 1


def test_daily_run_also_refreshes_law_changes(monkeypatch, tmp_path):
    called = []
    monkeypatch.setattr(autoimport, "STATE", tmp_path / "s.json")
    monkeypatch.setattr(autoimport.issues, "every", lambda: [])
    monkeypatch.setattr(lawchanges, "refresh", lambda: called.append(1))
    autoimport.run_once()
    assert called == [1]


def test_save_survives_another_program_holding_the_file(monkeypatch, tmp_path):
    real, calls = os.replace, []

    def busy_twice(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(5, "Access is denied")
        real(a, b)
    monkeypatch.setattr(store.os, "replace", busy_twice)
    store.write(tmp_path / "a.json", [1])
    assert store.read(tmp_path / "a.json", None) == [1]


def test_browser_always_checks_for_a_new_page():
    from app import main
    assert main.home().headers["cache-control"] == "no-cache"
