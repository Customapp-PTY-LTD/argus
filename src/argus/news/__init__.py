"""News ingestion and sentiment scoring (Stage 2).

Pulls headlines from configured sources, scores them, and logs scores to
storage. Runs standalone - no trading logic in this package.
"""

from .ingest import NewsIngestor, fetch_feed, instruments_for, score_headline

__all__ = ["NewsIngestor", "fetch_feed", "score_headline", "instruments_for"]
