"""Backtesting harness (Stage 3).

Tests whether logged sentiment signals predicted historical price moves.
Stage 4 does not start until this shows a defensible edge.
"""

from .replay import run

__all__ = ["run"]
