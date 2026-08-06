"""Admin tool: create a portal user (Supabase Auth, email + password).

Run:  .venv/bin/python scripts/create_user.py someone@customapp.co.za

Generates a temporary password and prints it once — hand it to the user
over a private channel; they should change it after first sign-in (a
change-password flow is future work). Requires the service role key in
config/settings.toml, so only operators with repo + config access can
create users.
"""

import json
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from argus import config  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        sys.exit("usage: create_user.py email@domain")
    email = sys.argv[1]

    settings = config.load()
    url = settings["supabase"]["url"]
    key = settings["supabase"]["service_role_key"]
    password = "Panoptes-" + secrets.token_urlsafe(9)

    req = urllib.request.Request(
        f"{url}/auth/v1/admin/users",
        data=json.dumps({
            "email": email,
            "password": password,
            "email_confirm": True,
        }).encode(),
        headers={
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req) as resp:
            data = json.loads(resp.read())
        print(f"user created: {data.get('email')}")
        print(f"temporary password (share privately, change after first sign-in):")
        print(f"  {password}")
    except urllib.error.HTTPError as e:
        sys.exit(f"failed: HTTP {e.code} {e.read().decode()[:300]}")


if __name__ == "__main__":
    main()
