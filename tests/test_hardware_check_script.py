import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "hardware_check.py"


@pytest.fixture
def stub():
    seen = {}
    state = {"body": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen["path"] = self.path
            seen["pin"] = self.headers.get("X-Hub-Pin")
            data = json.dumps(state["body"]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", state, seen
    server.shutdown()
    server.server_close()


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def test_all_pass(stub):
    url, state, seen = stub
    state["body"] = [{"device_id": 1, "name": "Strip", "ok": True, "detail": "ok"},
                     {"device_id": 2, "name": "Plug", "ok": True, "detail": "ok"}]
    r = run("--url", url, "--pin", "1234")
    assert r.returncode == 0
    assert r.stdout.splitlines() == ["PASS Strip", "PASS Plug"]
    assert seen == {"path": "/api/hardware-check", "pin": "1234"}


def test_failure_sets_exit_code(stub):
    url, state, _ = stub
    state["body"] = [{"device_id": 1, "name": "Strip", "ok": True, "detail": "ok"},
                     {"device_id": 2, "name": "Plug", "ok": False, "detail": "needs key refresh"}]
    r = run("--url", url)
    assert r.returncode == 1
    assert r.stdout.splitlines() == ["PASS Strip", "FAIL Plug: needs key refresh"]


def test_unreachable_hub_exits_1():
    r = run("--url", "http://127.0.0.1:1")
    assert r.returncode == 1
    assert "FAIL" in r.stderr or "FAIL" in r.stdout


def test_default_timeout_allows_slow_offline_devices(monkeypatch):
    import importlib.util
    import pathlib
    path = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "hardware_check.py"
    spec = importlib.util.spec_from_file_location("hardware_check_t", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    seen = {}

    def urlopen(req, timeout):
        seen["timeout"] = timeout
        raise OSError("stop")

    monkeypatch.setattr(mod.urllib.request, "urlopen", urlopen)
    assert mod.main([]) == 1
    assert seen["timeout"] == 600
