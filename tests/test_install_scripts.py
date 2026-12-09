"""I4: install and board check use pinned versions and work on a fresh Armbian."""
import re
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("install.sh", "board_check.sh")


def pins() -> dict[str, str]:
    out = {}
    for line in (ROOT / "constraints.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            name, _, version = line.partition("==")
            assert version, f"not an exact pin: {line}"
            out[re.sub(r"[-_.]+", "-", name).lower()] = version
    return out


def test_constraints_pin_every_runtime_dependency():
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    pinned = pins()
    for dep in deps:
        name = re.split(r"[<>=!~\[; ]", dep, maxsplit=1)[0].lower()
        assert name in pinned, f"{name} not pinned in constraints.txt"
    assert "pytest" not in pinned  # runtime closure only


def test_scripts_use_constraints_and_install_venv_support():
    for script in SCRIPTS:
        text = (ROOT / "scripts" / script).read_text()
        assert "constraints.txt" in text and " -c " in text, script
        assert "import ensurepip" in text and "python3-venv" in text, script
        subprocess.run(["bash", "-n", str(ROOT / "scripts" / script)], check=True)


def test_install_builds_from_a_temporary_copy_with_umask():
    text = (ROOT / "scripts" / "install.sh").read_text()
    assert "umask 022" in text
    assert "mktemp -d" in text
    assert not re.search(r'pip" install [^\n]*"\$REPO"', text)  # never builds inside the repo


def test_gitignore_covers_build_output():
    lines = (ROOT / ".gitignore").read_text().splitlines()
    assert "build/" in lines and "*.egg-info/" in lines
