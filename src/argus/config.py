"""Settings loader: config/settings.toml plus environment overrides.

Environments (ARGUS_ENV, default "dev"):
  dev / demo → config/settings.toml        — the DEMO account, always
  prod       → config/settings.prod.toml   — the money era; deliberately
               refuses to start until that file exists, which happens only
               at the Stage 7 gate (see control/stage-gates.md)

The real settings files are gitignored; config/settings.example.toml
documents the shape. Secrets may also come from the environment, which wins
over the file: ARGUS_SUPABASE_URL, ARGUS_SUPABASE_SERVICE_KEY.
"""

import os
import tomllib
from pathlib import Path

from . import credentials

REPO_ROOT = Path(__file__).resolve().parents[2]


def environment() -> str:
    env = os.environ.get("ARGUS_ENV", "dev").lower()
    if env not in ("dev", "demo", "prod"):
        raise SystemExit(f"ARGUS_ENV must be dev|demo|prod, got {env!r}")
    return env


def _config_path(env: str) -> Path:
    if env == "prod":
        return REPO_ROOT / "config" / "settings.prod.toml"
    return REPO_ROOT / "config" / "settings.toml"


def load() -> dict:
    env = environment()
    config_path = _config_path(env)

    if env == "prod" and not config_path.exists():
        raise SystemExit(
            "PROD IS NOT PROVISIONED. config/settings.prod.toml does not exist - "
            "and must not, until the Stage 7 go-live gate passes "
            "(control/stage-gates.md). dev/demo always run the demo account."
        )

    data: dict = {}
    if config_path.exists():
        data = tomllib.loads(config_path.read_text())
    data["env"] = env

    supabase = data.setdefault("supabase", {})
    supabase["url"] = os.environ.get("ARGUS_SUPABASE_URL", supabase.get("url", ""))
    supabase["service_role_key"] = os.environ.get(
        "ARGUS_SUPABASE_SERVICE_KEY", supabase.get("service_role_key", "")
    )

    bot = data.setdefault("bot", {})
    bot.setdefault("heartbeat_interval_seconds", 15)

    if not supabase["url"] or not supabase["service_role_key"]:
        raise SystemExit(
            "Supabase credentials missing. Copy config/settings.example.toml to "
            "config/settings.toml and fill in [supabase], or set "
            "ARGUS_SUPABASE_URL / ARGUS_SUPABASE_SERVICE_KEY."
        )

    # A MetaApi key pasted into the portal outranks the one in settings.toml
    # (unless expired). Done here so every consumer sees the same token.
    credentials.overlay_portal_token(data)
    return data
