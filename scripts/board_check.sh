#!/usr/bin/env bash
# Verify the Tinker Board can run the hub's runtime dependencies (pinned versions).
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

python3 --version
uname -m

# Fresh Armbian has python3 without venv/ensurepip.
if ! python3 -c 'import ensurepip' >/dev/null 2>&1; then
    if [ "${EUID:-$(id -u)}" -ne 0 ]; then
        echo "python3-venv is missing: run this as root (sudo bash scripts/board_check.sh)" >&2
        exit 1
    fi
    apt-get update
    apt-get install -y python3-venv
fi

CHECK="$(mktemp -d)"
trap 'rm -rf "$CHECK"' EXIT
python3 -m venv "$CHECK/venv"
"$CHECK/venv/bin/pip" install --upgrade pip
"$CHECK/venv/bin/pip" install -c "$REPO/constraints.txt" fastapi uvicorn tinytuya astral cryptography
"$CHECK/venv/bin/python" -c "import fastapi, tinytuya, astral, cryptography; print('BOARD OK')"

timedatectl | grep -i -E 'synchronized|NTP' || timedatectl
