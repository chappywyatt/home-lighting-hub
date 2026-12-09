import json

import pytest

from hub import secrets_store
from hub.devices import discovery
from hub.devices.discovery import CloudError, CredentialsMissing


class FakeCloud:
    def __init__(self, devices):
        self.devices = devices

    def getdevices(self):
        return self.devices


def cloud_dev(id, name, key, category):
    return {"id": id, "name": name, "key": key, "category": category}


CONN = [None]


def scanner_for(mapping):
    return lambda: mapping


@pytest.fixture
def creds(conn):
    CONN[0] = conn
    secrets_store.save({"tuya_cloud": {"region": "us", "access_id": "ID", "access_secret": "SEC"}})


def sync(devs):
    return discovery.sync_keys(CONN[0], cloud=FakeCloud(devs))


def test_sync_stores_keys_and_hides_them(conn, creds):
    out = sync([cloud_dev("abc", "Lamp", "k1", "dj")])
    assert out == [{"tuya_id": "abc", "name": "Lamp", "category": "dj"}]
    assert secrets_store.local_key("abc") == "k1"
    assert "k1" not in json.dumps(conn.execute("SELECT * FROM settings").fetchall() and
                                  [tuple(r) for r in conn.execute("SELECT * FROM settings")])


def test_sync_missing_credentials(conn):
    with pytest.raises(CredentialsMissing):
        discovery.sync_keys(conn, cloud=FakeCloud([]))


def test_sync_cloud_error_has_no_secrets(conn, creds):
    err = {"Error": "Cloud API error", "Err": "1004", "Payload": "sign invalid SEC"}
    with pytest.raises(CloudError) as e:
        discovery.sync_keys(conn, cloud=FakeCloud(err))
    assert "SEC" not in str(e.value)


def test_classify_known_and_unknown():
    assert discovery.classify("dj") == "color_light"
    assert discovery.classify("cz") == "plug"
    assert discovery.classify("wg2") == "unsupported"


def test_sync_clears_needs_key_for_every_synced_device_with_a_key(conn, creds, add_device):
    secrets_store.set_local_key("tuya1", "old")
    secrets_store.set_local_key("tuya2", "same")
    add_device(id=1, needs_key=1)
    add_device(id=2, needs_key=1)
    add_device(id=3, needs_key=1)  # synced without a key
    add_device(id=4, needs_key=1)  # not in the cloud reply
    sync([cloud_dev("tuya1", "A", "new", "dj"), cloud_dev("tuya2", "B", "same", "dj"),
          cloud_dev("tuya3", "C", "", "dj")])
    rows = {r["id"]: r["needs_key"] for r in conn.execute("SELECT id, needs_key FROM devices")}
    assert rows == {1: 0, 2: 0, 3: 1, 4: 1}


def test_candidates_excludes_added(conn, creds, add_device):
    add_device(id=1, tuya_id="abc")
    sync([cloud_dev("abc", "A", "k", "dj"), cloud_dev("def", "B", "k2", "cz"),
          cloud_dev("ghi", "C", "k3", "wg2")])
    scan = {"192.168.1.5": {"id": "def", "version": "3.4"}}
    out = discovery.candidates(conn, scanner=scanner_for(scan))
    assert out == [
        {"tuya_id": "def", "name": "B", "kind": "plug", "address": "192.168.1.5", "version": "3.4"},
        {"tuya_id": "ghi", "name": "C", "kind": "unsupported", "address": None, "version": None},
    ]


def test_add_fails_when_not_on_network(conn, creds):
    sync([cloud_dev("abc", "A", "k", "dj")])
    with pytest.raises(ValueError, match="not found on network"):
        discovery.add(conn, "abc", scanner=scanner_for({}), probe=lambda d: {})


def test_add_unsupported_device_is_stored_as_unsupported(conn, creds):
    sync([cloud_dev("gw", "Hub", "k", "wg2")])
    dev = discovery.add(conn, "gw", scanner=scanner_for({"10.0.0.2": {"gwId": "gw", "version": "3.3"}}))
    assert dev.kind == "unsupported" and dev.name == "Hub" and dev.address == "10.0.0.2"
    assert conn.execute("SELECT kind FROM devices WHERE tuya_id='gw'").fetchone()[0] == "unsupported"


def test_add_color_light_with_and_without_colour_dp(conn, creds):
    sync([cloud_dev("a", "A", "k", "dj"), cloud_dev("b", "B", "k", "dj"),
          cloud_dev("c", "C", "k", "dj"), cloud_dev("d", "D", "k", "dj")])
    scan = {f"10.0.0.{i}": {"id": t, "version": "3.3"} for i, t in enumerate("abcd")}
    s = scanner_for(scan)
    assert discovery.add(conn, "a", scanner=s, probe=lambda d: {"20": True, "24": "x"}).kind == "color_light"
    assert discovery.add(conn, "b", scanner=s, probe=lambda d: {"1": True, "3": 100}).kind == "white_light"
    assert discovery.add(conn, "c", scanner=s, probe=lambda d: {"5": "abc"}).kind == "color_light"

    def boom(d):
        raise OSError("x")
    assert discovery.add(conn, "d", scanner=s, probe=boom).kind == "color_light"


def test_add_plug_and_duplicate(conn, creds):
    sync([cloud_dev("p", "Plug", "k", "cz")])
    s = scanner_for({"10.0.0.9": {"id": "p", "version": "3.3"}})
    d = discovery.add(conn, "p", scanner=s)
    assert d.kind == "plug" and d.id > 0
    with pytest.raises(ValueError, match="already added"):
        discovery.add(conn, "p", scanner=s)


def test_add_unknown_tuya_id(conn):
    with pytest.raises(ValueError, match="unknown device"):
        discovery.add(conn, "zzz", scanner=scanner_for({}))


def test_relocate_updates_address(conn, add_device):
    add_device(id=1, tuya_id="abc", address="1.1.1.1")
    ok = discovery.relocate(conn, 1, scanner=scanner_for({"2.2.2.2": {"id": "abc", "version": "3.4"}}))
    assert ok is True
    r = conn.execute("SELECT address, version FROM devices WHERE id=1").fetchone()
    assert (r["address"], r["version"]) == ("2.2.2.2", "3.4")
    assert discovery.relocate(conn, 1, scanner=scanner_for({})) is False


def test_scan_error_on_one_device_does_not_abort():
    raw = {"1.1.1.1": {"gwId": "a", "version": "3.3"}, "bad": None, "": {"gwId": "x"},
           "2.2.2.2": {"version": "3.3"}, "3.3.3.3": "junk", "4.4.4.4": {"id": "d", "version": 3.4}}
    out = discovery.scan_lan(scanner=lambda: raw)
    assert out == {"a": {"address": "1.1.1.1", "version": "3.3"},
                   "d": {"address": "4.4.4.4", "version": "3.4"}}
