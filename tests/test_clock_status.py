"""I5: NTP sync status from timedatectl, cached, None when unavailable."""
import subprocess

from hub.clock import ClockStatus, read_ntp_synced


def runner(out=None, exc=None, code=0):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if exc:
            raise exc
        return subprocess.CompletedProcess(cmd, code, stdout=out, stderr="")
    run.calls = calls
    return run


def test_read_yes_no_and_unavailable():
    assert read_ntp_synced(runner("yes\n")) is True
    assert read_ntp_synced(runner("no\n")) is False
    assert read_ntp_synced(runner("", code=1)) is None
    assert read_ntp_synced(runner("weird")) is None
    assert read_ntp_synced(runner(exc=FileNotFoundError("timedatectl"))) is None
    assert read_ntp_synced(runner(exc=subprocess.TimeoutExpired("t", 5))) is None
    run = runner("yes")
    read_ntp_synced(run)
    assert run.calls == [["timedatectl", "show", "-p", "NTPSynchronized", "--value"]]


def test_cached_for_sixty_seconds():
    t = {"now": 100.0}
    values = iter([False, True])
    reads = []

    def reader():
        reads.append(1)
        return next(values)

    status = ClockStatus(reader=reader, monotonic=lambda: t["now"])
    assert status() is False
    t["now"] += 59
    assert status() is False and len(reads) == 1
    t["now"] += 2
    assert status() is True and len(reads) == 2
