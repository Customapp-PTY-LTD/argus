"""Stage 2: news ingestion + sentiment scoring. v1 = RSS + lexicon.

Free, keyless RSS feeds polled on a schedule; each headline scored by a
small financial sentiment lexicon and logged as a `signals` row
(kind='news') with a 60-minute prediction horizon — graded against the
market by the same grader as the chart signals.

Deliberately crude by design: the lexicon is v1, the upgrade path is LLM
scoring (docs/plan.md), and the honest grading tells us exactly how crude.
ZERO trading on news — its accuracy record accumulates first (Stage 3
decides if it earns a trigger).
"""

import datetime
import re
import urllib.request
import xml.etree.ElementTree as ET

NEWS_HORIZON_MINUTES = 60
MIN_ABS_SCORE = 0.2         # headlines with no sentiment are noise, skip
ALL_INSTRUMENTS = ["US500m", "USTECm", "US30m"]

FEEDS = [
    ("CNBC Markets", "https://www.cnbc.com/id/20910258/device/rss/rss.html"),
    # finance.yahoo.com/news/rssindex (and /rss/topstories, /rss/) 404 since
    # at least 2026-10-27 - Yahoo retired them, so every poll logged
    # "HTTP Error 404". The per-ticker headline feed still serves fresh
    # RSS (checked 2026-10-28); ^GSPC is the S&P 500, the book argus trades.
    # Same feed NAME on purpose: signals.source stays continuous.
    ("Yahoo Finance",
     "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC&region=US&lang=en-US"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
]

POSITIVE = {
    "surge", "surges", "rally", "rallies", "beats", "beat", "jumps", "jump",
    "gains", "gain", "soars", "soar", "record", "upgrade", "upgrades",
    "bullish", "growth", "strong", "boom", "optimism", "optimistic", "rises",
    "rise", "recovery", "rebound", "rebounds", "profit", "profits", "expands",
    "breakthrough", "cools", "eases", "easing", "cut rates", "rate cut",
    "stimulus", "deal", "agreement", "resolves", "wins", "win", "climbs",
}
NEGATIVE = {
    "falls", "fall", "plunge", "plunges", "misses", "miss", "cuts", "cut",
    "recession", "fears", "fear", "tumbles", "tumble", "downgrade",
    "downgrades", "bearish", "layoffs", "war", "crash", "selloff", "slump",
    "slumps", "warns", "warning", "crisis", "sinks", "sink", "drops", "drop",
    "losses", "loss", "weak", "inflation surge", "rate hike", "hikes",
    "default", "bankruptcy", "tariff", "tariffs", "sanctions", "escalates",
    "slides", "slide", "declines", "decline", "worries", "turmoil", "panic",
}
TECH_HINTS = ("nasdaq", "tech", "nvidia", "apple", "microsoft", "amazon",
              "meta", "google", "alphabet", "tesla", "chip", "semiconductor",
              "software", " ai ", "openai")
DOW_HINTS = ("dow",)
SPX_HINTS = ("s&p", "sp 500", "s&p 500")


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def fetch_feed(url: str, timeout: float = 10.0) -> list:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (argus watch desk; RSS reader)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        root = ET.fromstring(resp.read())
    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if title:
            items.append((title, link))
    return items


def score_headline(title: str) -> float:
    """Lexicon sentiment in [-1, 1]. Crude v1 — graded honestly."""
    text = " " + re.sub(r"[^a-z0-9&\s]", " ", title.lower()) + " "
    words = text.split()
    pos = sum(1 for w in words if w in POSITIVE)
    neg = sum(1 for w in words if w in NEGATIVE)
    # phrase hits the tokenizer misses
    for phrase in ("rate cut", "cut rates"):
        if phrase in text:
            pos += 1
    for phrase in ("rate hike", "inflation surge"):
        if phrase in text:
            neg += 1
    raw = (pos - neg) / 2.0
    return max(-1.0, min(1.0, round(raw, 2)))


def instruments_for(title: str) -> list:
    text = " " + title.lower() + " "
    hits = []
    if any(h in text for h in TECH_HINTS):
        hits.append("USTECm")
    if any(h in text for h in DOW_HINTS):
        hits.append("US30m")
    if any(h in text for h in SPX_HINTS):
        hits.append("US500m")
    return hits or list(ALL_INSTRUMENTS)


class NewsIngestor:
    def __init__(self, supabase):
        self._supabase = supabase
        self._seen: set = set()

    def _already_logged(self, headline: str) -> bool:
        if headline in self._seen:
            return True
        rows = self._supabase.select(
            "signals", {"kind": "news", "headline": f"eq.{headline}"},
            "id", limit=1) or []
        if rows:
            self._seen.add(headline)
            return True
        return False

    def poll(self) -> int:
        """Fetch all feeds, score, log sentiment-bearing headlines.
        Returns count of new signals; raises nothing (per-feed guarded)."""
        logged = 0
        for feed_name, url in FEEDS:
            try:
                items = fetch_feed(url)
            except Exception as e:
                print(f"  news feed {feed_name}: {e}")
                continue
            for title, link in items[:25]:
                score = score_headline(title)
                if abs(score) < MIN_ABS_SCORE:
                    continue
                if self._already_logged(title):
                    continue
                self._supabase.insert("signals", {
                    "source": f"news · {feed_name}",
                    "kind": "news",
                    "headline": title,
                    "instruments": instruments_for(title),
                    "score": score,
                    "horizon_minutes": NEWS_HORIZON_MINUTES,
                    "raw": {"link": link, "feed": feed_name,
                            "scorer": "lexicon-v1"},
                })
                self._seen.add(title)
                logged += 1
                print(f"  news: [{score:+.2f}] {title[:90]}")
        return logged
