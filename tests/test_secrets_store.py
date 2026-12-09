import stat

from hub import secrets_store


def test_save_sets_mode_600(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    secrets_store.save({"a": 1})
    path = tmp_path / "secrets.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_local_key_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    assert secrets_store.local_key("abc") is None
    secrets_store.set_local_key("abc", "k1")
    assert secrets_store.local_key("abc") == "k1"
    secrets_store.set_local_key("def", "k2")
    assert secrets_store.local_key("abc") == "k1"


def test_load_missing_file_returns_empty_dict(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    assert secrets_store.load() == {}
