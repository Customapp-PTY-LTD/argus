"""Heartbeat watchdog: if the runner's heartbeat is older than 5 minutes,
kick it. Runs every 2 minutes via launchd (za.co.customapp.argus.watchdog).

The runner already self-heals from every failure mode we know about; this
catches the ones we don't know about yet. It checks the SAME heartbeat the
portal shows, so if the portal would say STALE, this restarts the bot.
"""

import datetime
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402
from argus.storage.supabase_client import SupabaseClient  # noqa: E402

STALE_AFTER_SECONDS = 300

settings = config.load()
supabase = SupabaseClient(settings["supabase"]["url"],
                          settings["supabase"]["service_role_key"])
row = supabase.select_one("bot_status", {"id": 1}, "last_heartbeat") or {}
beat = row.get("last_heartbeat")
now = datetime.datetime.now(datetime.timezone.utc)
age = (now - datetime.datetime.fromisoformat(
    beat.replace("Z", "+00:00"))).total_seconds() if beat else 1e9

if age > STALE_AFTER_SECONDS:
    print(f"heartbeat {age:.0f}s old — kicking the runner")
    subprocess.run(["launchctl", "kickstart", "-k",
                    "gui/501/za.co.customapp.argus.runner"], check=False)
else:
    print(f"heartbeat fresh ({age:.0f}s)")
