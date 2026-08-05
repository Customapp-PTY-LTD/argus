"""SQLite persistence: sentiment scores, decisions, trades, outcomes.

The trade log is the raw material for offline retraining (Stage 6) -
every row must carry enough context to reconstruct why a decision was made.
"""
