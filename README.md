# Home Lighting Hub

A small Python hub that controls Tuya smart lights locally (FastAPI, SQLite),
designed to run on a 32-bit ARM Tinker Board.

## Development

```
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

Data lives in `HUB_DATA_DIR` (default `/var/lib/lighting-hub`).
