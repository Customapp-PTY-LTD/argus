#!/bin/zsh
# Stage 6 — the weekly retraining ritual, in the required order:
#   1. REVIEW   the week's record, written up honestly
#   2. RETRAIN  full wide sweep over the ever-deepening archive
#   3. REFINE   fine pass (incl. exits) around whatever survived
# Nothing deploys without walk-forward survival. Demo only.
# Scheduled Saturdays via launchd; run by hand anytime.
cd "$(dirname "$0")/.."
STAMP=$(date +%Y%m%d-%H%M)
LOG="logs/week-ritual-$STAMP.log"
echo "🏛  weekly ritual begins — log: $LOG"
{
    .venv/bin/python scripts/weekly_review.py
    PYTHONPATH=src caffeinate -i .venv/bin/python -m argus sweep
    PYTHONPATH=src caffeinate -i .venv/bin/python -m argus sweep --refine
    echo "ritual complete: $(date)"
} >> "$LOG" 2>&1 &
echo "    running detached (pid $!) — reports land in control/reports/"
