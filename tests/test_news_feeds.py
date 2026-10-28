"""News feeds: the Yahoo Finance rssindex URL died (404 on every poll) and
nothing but a log line said so.

Run:  .venv/bin/python -m unittest discover -s tests -v
No network: urlopen is patched; the XML is the shape Yahoo's headline feed
returned on 2026-10-28.
"""

import io
import pathlib
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "src"))

from argus.news import ingest  # noqa: E402

YAHOO_XML = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<rss version="2.0"><channel>
  <description>Latest Financial News for ^GSPC</description>
  <image><title>Yahoo! Finance: ^GSPC News</title></image>
  <item>
    <description>The S&amp;P 500 reclaimed a key level.</description>
    <link>https://finance.yahoo.com/m/7066/dow-jones-futures.html?.tsrc=rss</link>
    <pubDate>Wed, 28 Oct 2026 12:12:27 +0000</pubDate>
    <title>Stocks surge as S&amp;P 500 rallies to a record</title>
  </item>
  <item>
    <link>https://finance.yahoo.com/m/a49c/growth.html?.tsrc=rss</link>
    <title>6 Stocks Will Be This Year's Growth Stunners</title>
  </item>
</channel></rss>"""


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FeedListTests(unittest.TestCase):
    def test_the_retired_yahoo_urls_are_gone(self):
        for name, url in ingest.FEEDS:
            self.assertNotIn("/news/rssindex", url, name)
            self.assertNotIn("/rss/topstories", url, name)
            self.assertTrue(url.startswith("https://"), name)

    def test_yahoo_keeps_its_name_so_the_signal_history_stays_continuous(self):
        yahoo = [url for name, url in ingest.FEEDS if name == "Yahoo Finance"]
        self.assertEqual(len(yahoo), 1)
        self.assertIn("feeds.finance.yahoo.com/rss/2.0/headline", yahoo[0])


class FetchFeedTests(unittest.TestCase):
    def test_parses_titles_and_links_from_the_yahoo_shape(self):
        with mock.patch.object(ingest.urllib.request, "urlopen",
                               return_value=_Resp(YAHOO_XML)):
            items = ingest.fetch_feed("https://example.test/rss")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0][0], "Stocks surge as S&P 500 rallies to a record")
        self.assertTrue(items[0][1].startswith("https://finance.yahoo.com/m/"))

    def test_a_404_page_raises_instead_of_returning_nothing(self):
        err = urllib.error.HTTPError("u", 404, "Not Found", {}, io.BytesIO(b""))
        with mock.patch.object(ingest.urllib.request, "urlopen", side_effect=err):
            with self.assertRaises(urllib.error.HTTPError):
                ingest.fetch_feed("https://example.test/gone")


class FakeSupabase:
    def __init__(self):
        self.inserted = []

    def select(self, *a, **k):
        return []

    def insert(self, table, row):
        self.inserted.append((table, row))


class PollTests(unittest.TestCase):
    def test_one_dead_feed_does_not_stop_the_others(self):
        def fake_fetch(url, timeout=10.0):
            if "dead" in url:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))
            return [("Stocks surge as S&P 500 rallies to a record", "https://x/1")]

        db = FakeSupabase()
        feeds = [("Dead", "https://dead.test/rss"), ("Alive", "https://alive.test/rss")]
        with mock.patch.object(ingest, "FEEDS", feeds), \
                mock.patch.object(ingest, "fetch_feed", fake_fetch):
            logged = ingest.NewsIngestor(db).poll()
        self.assertEqual(logged, 1)
        self.assertEqual(db.inserted[0][1]["source"], "news · Alive")

    def test_the_failure_is_printed_with_the_feed_name(self):
        def dead(url, timeout=10.0):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))

        out = io.StringIO()
        with mock.patch.object(ingest, "FEEDS", [("Yahoo Finance", "https://x/rss")]), \
                mock.patch.object(ingest, "fetch_feed", dead), \
                mock.patch("sys.stdout", out):
            ingest.NewsIngestor(FakeSupabase()).poll()
        self.assertIn("news feed Yahoo Finance", out.getvalue())
        self.assertIn("404", out.getvalue())


if __name__ == "__main__":
    unittest.main()
