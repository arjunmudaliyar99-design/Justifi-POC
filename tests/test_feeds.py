"""Offline tests: new judgments are found through Indian Kanoon's free feeds, without the Claude API."""
import anthropic
import httpx

from app import autoimport, feeds

FEED = """<rss><channel><title>Bombay High Court</title>
<item><title>Asha &amp;amp; Anr vs State on 1 December, 2026</title><link>https://indiankanoon.org/doc/11/</link>
<description>&lt;p&gt;Anticipatory bail is sought by the husband under section 498A.&lt;/p&gt;</description></item>
<item><title>X vs Y on 2 December, 2026</title><link>https://indiankanoon.org/doc/12/</link><description>&lt;p&gt;A trade mark notice.&lt;/p&gt;</description></item>
</channel></rss>"""
TOPIC = {"id": 11, "topic": "498A anticipatory bail notice before arrest section 35 BNSS husband relatives", "cases": []}


def test_feed_items_are_read(monkeypatch):
    monkeypatch.setattr(feeds.scraper, "_polite_get", lambda *a, **k: httpx.Response(200, text=FEED))
    items = feeds.latest(["bombay"])
    assert items[0]["title"] == "Asha & Anr vs State on 1 December, 2026" and items[0]["url"].endswith("/doc/11/")
    assert "Anticipatory bail" in items[0]["text"]


def test_only_judgments_on_the_topic_are_picked(monkeypatch):
    monkeypatch.setattr(feeds.scraper, "_polite_get", lambda *a, **k: httpx.Response(200, text=FEED))
    assert [h["url"][-4:-1] for h in feeds.matching(TOPIC["topic"], feeds.latest(["bombay"]))] == ["/11"]


def test_daily_run_uses_the_feeds_when_claude_has_no_credit(monkeypatch, tmp_path):
    def no_credit(*a, **k):
        r = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com"))
        raise anthropic.BadRequestError("Your credit balance is too low", response=r, body=None)

    added = []
    monkeypatch.setattr(autoimport, "STATE", tmp_path / "s.json")
    monkeypatch.setattr(autoimport.lawchanges, "refresh", no_credit)
    monkeypatch.setattr(autoimport.issues, "every", lambda: [TOPIC])
    monkeypatch.setattr(autoimport.updates, "check", no_credit)
    monkeypatch.setattr(autoimport.scraper, "_polite_get", lambda *a, **k: httpx.Response(200, text=FEED))
    monkeypatch.setattr(autoimport, "_wanted", lambda url: True)
    monkeypatch.setattr(autoimport, "_import", lambda hit, issue, **k: added.append((hit["url"], issue)) or {"title": hit["title"]})
    autoimport.run_once()
    assert added == [("https://indiankanoon.org/doc/11/", 11)]
