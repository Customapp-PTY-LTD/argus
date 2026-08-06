#!/bin/zsh
# One movie = one training session.
# Run this when you sit down to watch something; argus spends the runtime
# sweeping configurations over all accumulated history (which grows every
# day) and adopts whatever survives walk-forward validation.
#   ./scripts/movie.sh
cd "$(dirname "$0")/.."
STAMP=$(date +%Y%m%d-%H%M)
echo "🏛  argus is training — enjoy the movie."
echo "    log: logs/sweep-$STAMP.log ; report lands in control/reports/"
PYTHONPATH=src nohup caffeinate -i .venv/bin/python -m argus sweep \
    > "logs/sweep-$STAMP.log" 2>&1 &
echo "    pid $! — check progress: tail -f logs/sweep-$STAMP.log"
