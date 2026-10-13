#!/usr/bin/env bash
# Provision the argus host on an existing af-south-1 box.
#
# Idempotent: safe to re-run to pick up new commits. Secrets come from SSM
# Parameter Store via the instance role, never from this file and never
# from user-data (which anything on the box can read).
#
# Run as root on the target instance.
set -euo pipefail

REGION="${REGION:-af-south-1}"
REPO="Customapp-PTY-LTD/argus"
BRANCH="${BRANCH:-prod}"
APP=/opt/argus

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3 python3-venv python3-pip git curl

id -u argus >/dev/null 2>&1 || useradd --system --create-home --shell /usr/sbin/nologin argus
mkdir -p "$APP" /var/log/argus
chown -R argus:argus "$APP" /var/log/argus

# ── code ────────────────────────────────────────────────────────────────
# Private repo, pulled with a READ-ONLY deploy key scoped to this repo
# alone - not a personal access token, which would carry the owner's whole
# GitHub estate onto a shared box. The key lives in SSM and is written to
# a root-only file with a tight umask.
install -d -m 700 /root/.ssh
( umask 077
  aws ssm get-parameter --region "$REGION" --name /argus/deploy_key \
      --with-decryption --query Parameter.Value --output text > /root/.ssh/argus_deploy_key )
ssh-keyscan -t ed25519 github.com > /root/.ssh/known_hosts 2>/dev/null
export GIT_SSH_COMMAND="ssh -i /root/.ssh/argus_deploy_key -o IdentitiesOnly=yes -o UserKnownHostsFile=/root/.ssh/known_hosts"

if [ -d "$APP/.git" ]; then
  git -C "$APP" fetch --all
  git -C "$APP" reset --hard "origin/$BRANCH"
else
  git clone --branch "$BRANCH" "git@github.com:$REPO.git" "$APP"
fi

# ── python ──────────────────────────────────────────────────────────────
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install --upgrade pip
"$APP/.venv/bin/pip" install -r "$APP/requirements.txt"
# pydantic is imported by critic_review.py and report.py but is absent from
# requirements.txt - on the Mac it arrives as an anthropic dependency. Named
# explicitly so a resolver change cannot silently kill the report's AI read,
# which already spent weeks broken without anyone noticing.
"$APP/.venv/bin/pip" install pydantic

# ── settings ────────────────────────────────────────────────────────────
# config/settings.toml is gitignored (broker password, service key, API
# keys), so it comes from SSM.
mkdir -p "$APP/config"
aws ssm get-parameter --region "$REGION" --name /argus/settings_toml \
    --with-decryption --query Parameter.Value --output text > "$APP/config/settings.toml"
chmod 600 "$APP/config/settings.toml"
chown -R argus:argus "$APP"

# ── services ────────────────────────────────────────────────────────────
install -m 644 "$APP/deploy/argus-runner.service" /etc/systemd/system/
install -m 644 "$APP/deploy/argus-report.service" /etc/systemd/system/
install -m 644 "$APP/deploy/argus-report.timer"   /etc/systemd/system/
install -m 644 "$APP/deploy/argus-healthcheck.service" /etc/systemd/system/
install -m 644 "$APP/deploy/argus-healthcheck.timer"   /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now argus-runner.service
systemctl enable --now argus-report.timer
systemctl enable --now argus-healthcheck.timer

# ── log rotation ────────────────────────────────────────────────────────
# Non-negotiable on a shared box: the Mac's runner.log reached 3.8 GB
# because nothing ever rotated it. Here that would fill the disk and take
# the co-tenant down with it.
cat > /etc/logrotate.d/argus <<'ROT'
/var/log/argus/*.log {
    daily
    rotate 14
    maxsize 200M
    compress
    missingok
    notifempty
    copytruncate
}
ROT

systemctl is-active argus-runner.service
echo "argus bootstrap complete on $(hostname) tracking origin/$BRANCH"
