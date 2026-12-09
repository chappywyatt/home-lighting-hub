#!/usr/bin/env bash
# Daily online backup of the hub database; keeps the newest 14 copies.
set -euo pipefail

DATA_DIR="${HUB_DATA_DIR:-/var/lib/lighting-hub}"
BACKUP_DIR="$DATA_DIR/backups"

mkdir -p "$BACKUP_DIR"
sqlite3 "$DATA_DIR/hub.db" ".backup '$BACKUP_DIR/hub-$(date +%Y%m%d).db'"
cd "$BACKUP_DIR"
ls -1t hub-*.db | tail -n +15 | xargs -r rm --
