import base64

import httpx
import pytest

from app import kanoon, vaquill


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    monkeypatch.setenv("INDIANKANOON_API_TOKEN", "ik-secret")
    monkeypatch.setenv("VAQUILL_API_KEY", "vq-secret")


def reply(monkeypatch, module, body, status=200):
    seen = []

    def send(request):
        seen.append(request)
        return httpx.Response(status, json=body)
    monkeypatch.setattr(module, "_client", lambda: httpx.Client(base_url=module.BASE,
                                                                transport=httpx.MockTransport(send)))
    return seen


def test_kanoon_search(monkeypatch):
    seen = reply(monkeypatch, kanoon, {"docs": [{"tid": 5, "title": "<b>A</b> vs B on 1 May, 2020", "docsource": "Bombay High Court",
                                                 "publishdate": "2020-05-01", "numcitedby": 9}]})
    assert kanoon.search("bail") == [{"tid": "5", "title": "A vs B on 1 May, 2020", "court": "Bombay High Court",
                                      "date": "2020-05-01", "cited_by": 9}]
    assert seen[0].headers["authorization"] == "Token ik-secret"


def test_kanoon_document_keeps_paragraph_links(monkeypatch):
    html = '<h2 class="doc_title">A vs B on 1 May, 2020</h2><p id="p_1">1. ' + "The licence has expired. " * 3 + "</p>"
    reply(monkeypatch, kanoon, {"title": "A vs B on 1 May, 2020", "docsource": "Bombay High Court", "doc": html})
    d = kanoon.document("5")
    assert (d["title"], d["court"], d["year"]) == ("A vs B on 1 May, 2020", "Bombay High Court", "2020")
    assert {"p_1"} <= {b["anchor"] for b in d["blocks"]}


@pytest.mark.parametrize("body,want", [
    ({"Content-Type": "application/pdf", "doc": base64.b64encode(b"%PDF-1.4").decode()}, b"%PDF-1.4"),
    ({"Content-Type": "text/html", "doc": base64.b64encode(b"<html>").decode()}, None),
    ({"errmsg": "Original document not available"}, None)])
def test_only_real_pdfs_count_as_court_copies(monkeypatch, body, want):
    reply(monkeypatch, kanoon, body)
    assert kanoon.court_copy("5") == want


def test_vaquill_search(monkeypatch):
    seen = reply(monkeypatch, vaquill, {"count": 1, "results": [{"caseId": "x1", "title": "A v. B", "court": {"name": "Supreme Court of India"},
                                                  "decisionDate": "2003-09-23", "snippet": "Held that  the\nlicence expired."}]})
    assert vaquill.search("licence") == [{"title": "A v. B", "court": "Supreme Court of India", "date": "2003-09-23",
                                          "text": "Held that the licence expired.", "url": "vaquill:x1"}]
    assert seen[0].headers["authorization"] == "Bearer vq-secret"


def test_no_key_means_off(monkeypatch):
    monkeypatch.setenv("VAQUILL_API_KEY", " ")
    assert not vaquill.enabled() and kanoon.enabled()


def test_errors_do_not_carry_the_key(monkeypatch):
    reply(monkeypatch, vaquill, {"detail": "no"}, 401)
    with pytest.raises(httpx.HTTPError) as e:
        vaquill.search("licence")
    assert "vq-secret" not in str(e.value)


def test_an_unexpected_vaquill_reply_is_an_error_not_an_empty_result(monkeypatch):
    reply(monkeypatch, vaquill, {"something": []})
    with pytest.raises(KeyError):
        vaquill.search("q")
