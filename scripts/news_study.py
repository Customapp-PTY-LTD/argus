"""Deep news-correlation study: 26 weeks of GDELT headlines vs index moves.

Network-bound, so it runs alongside a CPU-heavy sweep without contention.
Extends the 5-week finding (60.2% sign hit rate at 4h lag) to six months —
either news earns its place as an evidence input, or the 60% was luck.

Run: .venv/bin/python scripts/news_study.py
"""

import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.backtest import sweep as sw  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

WEEKS = 26

settings = config.load()
supabase = SupabaseClient(settings["supabase"]["url"],
                          settings["supabase"]["service_role_key"])
for symbol in sw.SYMBOLS:
    sw._DATA[(symbol, "1h")] = sw.load_candles_tf(
        supabase, symbol, "1h", WEEKS * 7 + 14)
    print(f"loaded {symbol} 1h: {len(sw._DATA[(symbol, '1h')])} bars")

report = sw.news_correlation(supabase, weeks=WEEKS)
stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d%H%M%S")
if report:
    lines = [f"# Deep news correlation — {WEEKS} weeks (GDELT, our lexicon)",
             f"{report['headlines']} sentiment-bearing headlines, "
             f"{report['buckets']} hourly buckets.", ""]
    for lag, v in report["lags"].items():
        lines.append(f"- {lag} lag: sign hit rate {v['hit_rate']} (n={v['n']})")
    Path(f"control/reports/news-study-{stamp}.md").write_text("\n".join(lines))
    best = max(report["lags"].items(), key=lambda kv: kv[1]["hit_rate"] or 0)
    supabase.insert("decisions", {
        "instrument": "ALL", "action": "hold",
        "detail": (f"NEWS STUDY ({WEEKS} weeks, {report['headlines']} headlines): "
                   + ", ".join(f"{lag} lag {v['hit_rate']:.1%} (n={v['n']})"
                               for lag, v in report["lags"].items())
                   + f" — best {best[0]}. "
                   + ("News holds up at depth - candidate for an evidence "
                      "weight." if (best[1]['hit_rate'] or 0) >= 0.55 else
                      "The 5-week signal did not survive depth - news stays "
                      "record-only.")),
    })
    print("\n".join(lines))
else:
    print("insufficient GDELT data — no verdict")
