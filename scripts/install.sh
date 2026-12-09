#!/usr/bin/env bash
# Install or update the lighting hub on the board. Run as root; safe to run again.
set -euo pipefail

if [ "${EUID:-$(id -u)}" -ne 0 ]; then
    echo "Run this as root: sudo scripts/install.sh" >&2
    exit 1
fi

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP=/opt/lighting-hub
DATA=/var/lib/lighting-hub

if ! command -v sqlite3 >/dev/null 2>&1; then
    apt-get update
    apt-get install -y sqlite3
fi

id lighthub >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin lighthub
install -d -m 700 -o lighthub -g lighthub "$DATA" "$DATA/backups"

install -d -m 755 "$APP" "$APP/bin"
[ -x "$APP/venv/bin/python" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install --upgrade pip
"$APP/venv/bin/pip" install --upgrade "$REPO"
# Same version number after a git pull: make sure the new code is what gets installed.
"$APP/venv/bin/pip" install --force-reinstall --no-deps "$REPO"

# The app serves the built phone app from here (HUB_STATIC_DIR in the service unit).
rm -rf "$APP/web"
install -d -m 755 "$APP/web"
cp -r "$REPO/web/dist" "$APP/web/dist"
install -m 755 "$REPO/scripts/backup.sh" "$APP/bin/backup.sh"

install -m 644 "$REPO/scripts/lighting-hub.service" "$REPO/scripts/lighting-hub-backup.service" \
    "$REPO/scripts/lighting-hub-backup.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now lighting-hub.service lighting-hub-backup.timer
systemctl restart lighting-hub.service

echo "Open http://$(hostname -I | awk '{print $1}'):8080"
