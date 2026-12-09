#!/usr/bin/env bash
# Verify the Tinker Board can run the hub's runtime dependencies.
set -euo pipefail

python3 --version
uname -m

python3 -m venv /tmp/hubcheck
/tmp/hubcheck/bin/pip install --upgrade pip
/tmp/hubcheck/bin/pip install fastapi uvicorn tinytuya astral cryptography
/tmp/hubcheck/bin/python -c "import fastapi, tinytuya, astral, cryptography; print('BOARD OK')"

timedatectl | grep -i -E 'synchronized|NTP' || timedatectl
