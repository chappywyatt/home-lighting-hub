"""JSON secrets file (mode 600). Path is read at call time."""
import json
import os

from hub import config


def load() -> dict:
    try:
        with open(config.SECRETS_PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save(data: dict) -> None:
    path = config.SECRETS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def local_key(tuya_id: str) -> str | None:
    return load().get("local_keys", {}).get(tuya_id)


def set_local_key(tuya_id: str, key: str) -> None:
    data = load()
    data.setdefault("local_keys", {})[tuya_id] = key
    save(data)
