from hub import events


def test_log_and_recent_newest_first(conn):
    a = events.log(conn, "hub_started", True)
    b = events.log(conn, "schedule_fired", True, detail="x", schedule_id=3)
    rows = events.recent(conn)
    assert [r["id"] for r in rows] == [b, a]
    assert rows[0]["detail"] == "x" and rows[0]["schedule_id"] == 3
    assert rows[0]["ok"] in (1, True)
    assert rows[0]["ts"].endswith("+00:00") or rows[0]["ts"].endswith("Z")


def test_recent_limit(conn):
    for _ in range(5):
        events.log(conn, "hub_started", True)
    assert len(events.recent(conn, limit=2)) == 2


def test_unacknowledged_failures_and_acknowledge(conn):
    events.log(conn, "hub_started", True)
    f1 = events.log(conn, "command_failed", False, device_id=None)
    f2 = events.log(conn, "key_invalid", False)
    assert [r["id"] for r in events.unacknowledged_failures(conn)] == [f2, f1]
    events.acknowledge(conn, f2)
    assert [r["id"] for r in events.unacknowledged_failures(conn)] == [f1]
