import os
import shutil
import sqlite3
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backup.sh"

pytestmark = pytest.mark.skipif(shutil.which("sqlite3") is None,
                                reason="sqlite3 CLI not installed")


def test_backup_keeps_newest_14_and_writes_today(tmp_path):
    db = sqlite3.connect(tmp_path / "hub.db")
    db.executescript("CREATE TABLE t(x); INSERT INTO t VALUES (1);")
    db.close()
    backups = tmp_path / "backups"
    backups.mkdir()
    for n in range(1, 17):
        f = backups / f"hub-{(date.today() - timedelta(days=n)).strftime('%Y%m%d')}.db"
        f.write_text("old")
        mtime = f.stat().st_mtime - n * 86400
        os.utime(f, (mtime, mtime))
    subprocess.run(["bash", str(SCRIPT)], check=True, env={"HUB_DATA_DIR": str(tmp_path),
                                                           "PATH": "/usr/bin:/bin:/usr/local/bin"})
    files = sorted(p.name for p in backups.iterdir())
    assert len(files) == 14
    today = backups / f"hub-{date.today().strftime('%Y%m%d')}.db"
    assert today.exists()
    copy = sqlite3.connect(today)
    try:
        assert copy.execute("SELECT x FROM t").fetchone() == (1,)
    finally:
        copy.close()
    assert f"hub-{(date.today() - timedelta(days=16)).strftime('%Y%m%d')}.db" not in files
