"""Paths resolved at access time so HUB_DATA_DIR can change per test."""
import os
from pathlib import Path

_DEFAULT_DATA_DIR = "/var/lib/lighting-hub"


def __getattr__(name: str) -> Path:
    if name == "DATA_DIR":
        return Path(os.environ.get("HUB_DATA_DIR", _DEFAULT_DATA_DIR))
    if name == "DB_PATH":
        return __getattr__("DATA_DIR") / "hub.db"
    if name == "SECRETS_PATH":
        return __getattr__("DATA_DIR") / "secrets.json"
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
