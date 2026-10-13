"""Restore a backup from scripts/backup_db into a fresh Supabase project.

Pairs with the dump taken before any migration. Schema first (the 34 files
in supabase/migrations, applied in order through the SQL editor or the
CLI), then this loads the rows.

Order matters: config tables before the tables that reference them, and
market_candles last because it is 96% of the volume and the slowest.

Idempotent on conflict so a half-finished run can simply be re-run.

Run:  .venv/bin/python scripts/restore_db.py \\
          --dir backups/argus-db-<stamp> \\
          --url https://<new-ref>.supabase.co \\
          --key <service_role_key> [--dry-run]
"""

import argparse
import gzip
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

# Config and reference data first; the big append-only tables last. Each
# entry carries the conflict target so a re-run updates rather than fails.
ORDER = [
    ("risk_settings", "id"),
    ("brain_settings", "id"),
    ("bot_status", "id"),
    ("brain_state", "symbol"),
    ("playbook", "setup_key"),
    ("trades", "id"),
    # signals BEFORE decisions and reviews: both carry signal_id as a
    # foreign key, so loading them first fails on 23503.
    ("signals", "id"),
    ("decisions", "id"),
    ("reviews", "id"),
    ("account_snapshots", "id"),
    ("commands", "id"),
    ("market_candles", "symbol,timeframe,time"),
]
CHUNK = 500


def post(url, key, table, rows, on_conflict):
    body = json.dumps(rows).encode()
    q = f"?on_conflict={on_conflict}" if on_conflict else ""
    req = urllib.request.Request(
        f"{url.rstrip('/')}/rest/v1/{table}{q}", data=body, method="POST",
        headers={"apikey": key, "Authorization": f"Bearer {key}",
                 "Content-Type": "application/json",
                 "Prefer": "resolution=merge-duplicates,return=minimal"})
    urllib.request.urlopen(req, timeout=180)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="backup directory")
    ap.add_argument("--url", required=True, help="target Supabase URL")
    ap.add_argument("--key", required=True, help="target service_role key")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    d = pathlib.Path(a.dir)
    if not (d / "manifest.json").exists():
        sys.exit(f"no manifest.json in {d} - is that a backup directory?")
    manifest = json.loads((d / "manifest.json").read_text())
    print(f"source: {manifest.get('_meta', {}).get('source', '?')}")
    print(f"taken : {manifest.get('_meta', {}).get('taken_at', '?')}\n")

    total = 0
    t0 = time.time()
    for table, conflict in ORDER:
        f = d / f"{table}.json.gz"
        if not f.exists():
            print(f"  {table:20s} (not in backup, skipped)")
            continue
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            rows = json.load(fh)
        if not rows:
            print(f"  {table:20s} empty")
            continue
        if a.dry_run:
            print(f"  {table:20s} {len(rows):>8,d} rows would load "
                  f"(on_conflict={conflict})")
            total += len(rows)
            continue
        sent = 0
        for i in range(0, len(rows), CHUNK):
            batch = rows[i:i + CHUNK]
            try:
                post(a.url, a.key, table, batch, conflict)
            except urllib.error.HTTPError as e:
                detail = e.read().decode()[:300]
                sys.exit(f"\n{table}: HTTP {e.code} at row {i}\n{detail}\n"
                         f"Schema applied first? Re-run is safe once fixed.")
            sent += len(batch)
            if len(rows) > 5000 and sent % 50000 < CHUNK:
                print(f"    {table}: {sent:,}/{len(rows):,}", flush=True)
        print(f"  {table:20s} {sent:>8,d} rows loaded")
        total += sent

    verb = "would load" if a.dry_run else "loaded"
    print(f"\n{verb} {total:,} rows in {time.time() - t0:.0f}s")
    if not a.dry_run:
        print("Verify counts against manifest.json before repointing the bot.")


if __name__ == "__main__":
    main()
