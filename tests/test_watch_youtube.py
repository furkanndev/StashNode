"""YouTube channels read from their public feed."""

import urllib.error
from datetime import datetime, timezone

import pytest

from app.watch.fetch import FeedFetchError, make_fetcher
from app.watch.youtube import fetch_youtube

CHANNEL = "UCLA_DiR1FfKNvjuUpBHmylQ"
FEED_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL}"
PAGE = f'<html><link rel="canonical" href="https://www.youtube.com/channel/{CHANNEL}"></html>'.encode()
FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <entry>
  <yt:videoId>blvm-NcYuoA</yt:videoId><title>Ay yürüyüşü</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=blvm-NcYuoA"/>
  <published>2026-12-22T18:50:34+00:00</published>
  <media:group><media:thumbnail url="https://i3.ytimg.com/vi/blvm-NcYuoA/hqdefault.jpg" width="480" height="360"/></media:group>
 </entry>
 <entry>
  <yt:videoId>AAAAAAAAAAA</yt:videoId><title>Kısa</title>
  <link rel="alternate" href="https://www.youtube.com/shorts/AAAAAAAAAAA"/>
  <published>2026-12-21T10:00:00+00:00</published>
 </entry>
</feed>""".encode()


class Web:
    def __init__(self, **answers) -> None:
        self.answers = {"page": PAGE, "feed": FEED, **answers}
        self.urls: list[str] = []

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        answer = self.answers["feed" if "/feeds/" in url else "page"]
        if isinstance(answer, Exception):
            raise answer
        return answer


def http(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://www.youtube.com/", code, "x", {}, None)


def test_feed_entries() -> None:
    first, second = fetch_youtube("ornek", opener=Web(), channel_ids={})
    assert (first.key, first.kind, first.caption) == ("posts:blvm-NcYuoA", "posts", "Ay yürüyüşü")
    assert first.url == "https://www.youtube.com/watch?v=blvm-NcYuoA"
    assert first.thumbnail == "https://i3.ytimg.com/vi/blvm-NcYuoA/hqdefault.jpg"
    assert first.date == datetime(2026, 12, 22, 18, 50, 34, tzinfo=timezone.utc)
    assert second.url == "https://www.youtube.com/shorts/AAAAAAAAAAA" and second.thumbnail is None


def test_channel_page_is_asked_once() -> None:
    web, ids = Web(), {}
    fetch_youtube("ünlü", opener=web, channel_ids=ids)
    fetch_youtube("ünlü", opener=web, channel_ids=ids)
    assert web.urls == ["https://www.youtube.com/@%C3%BCnl%C3%BC", FEED_URL, FEED_URL]


def test_channel_link_needs_no_page() -> None:
    web = Web()
    fetch_youtube(f"channel/{CHANNEL}", opener=web, channel_ids={})
    assert web.urls == [FEED_URL]


def test_page_without_canonical_link() -> None:
    web = Web(page=f'{{"externalId":"{CHANNEL}"}}'.encode())
    assert len(fetch_youtube("ornek", opener=web, channel_ids={})) == 2


@pytest.mark.parametrize("answers", [
    {"page": http(404)}, {"feed": http(500)}, {"page": b"<html>"}, {"feed": b"<html"}, {"feed": b""},
    {"page": urllib.error.URLError("down")}, {"feed": TimeoutError("slow")},
])
def test_failures_are_feed_errors(answers) -> None:
    with pytest.raises(FeedFetchError) as caught:
        fetch_youtube("ornek", opener=Web(**answers), channel_ids={})
    assert caught.value.auth is False and str(caught.value)


def test_channel_is_looked_up_again_after_its_feed_failed() -> None:
    ids = {}
    with pytest.raises(FeedFetchError):
        fetch_youtube("ornek", opener=Web(feed=http(404)), channel_ids=ids)
    web = Web()
    fetch_youtube("ornek", opener=web, channel_ids=ids)
    assert len(web.urls) == 2


def test_fetcher_sends_youtube_to_the_feed(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("app.watch.youtube._open", Web())
    entries = make_fetcher(tmp_path / "cache.sqlite3")("youtube", "ornek", "posts", None)
    assert [e.key for e in entries] == ["posts:blvm-NcYuoA", "posts:AAAAAAAAAAA"]
