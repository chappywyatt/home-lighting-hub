"""M2: a dead background thread takes the process down so systemd restarts it."""
import threading

from hub import main


def test_thread_exception_is_logged_and_exits_nonzero(caplog):
    codes = []

    def boom():
        raise RuntimeError("db gone")

    main._guarded("scheduler", boom, threading.Event(), exit=codes.append)
    assert codes == [1]
    assert "scheduler thread died" in caplog.text


def test_thread_returning_early_exits_nonzero():
    codes = []
    main._guarded("fades", lambda: None, threading.Event(), exit=codes.append)
    assert codes == [1]


def test_thread_returning_after_stop_is_normal():
    codes = []
    stop = threading.Event()
    stop.set()
    main._guarded("fades", lambda: None, stop, exit=codes.append)
    assert codes == []
