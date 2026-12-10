import json
import subprocess
import sys

import pytest

PIL = pytest.importorskip("PIL.Image")


def run(*a):
    return subprocess.run([sys.executable, "-m", "webcompanion.canvas.cli", *a], capture_output=True, text=True)


def manifest(tmp):
    PIL.new("RGB", (1600, 1000), (200, 220, 240)).save(tmp / "a.png")
    m = {"title": "T", "id": "t", "groups": [{"name": "G", "id": "g", "status": "passed", "boards": [
        {"number": 1, "title": "One", "shots": [{"label": "Desktop", "file": "a.png", "viewport": {"width": 1600, "height": 1000}}]}]}]}
    (tmp / "canvas.json").write_text(json.dumps(m))
    return tmp / "canvas.json"


def test_check_and_build(tmp_path, monkeypatch):
    monkeypatch.setenv("CANVAS_NO_SESSION", "1")
    man = manifest(tmp_path)
    ok = run("check", str(man))
    assert ok.returncode == 0 and ok.stdout.strip() == "ok"
    bad = json.loads(man.read_text())
    bad["groups"][0]["boards"][0]["shots"][0]["file"] = "missing.png"
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    no = run("check", str(tmp_path / "bad.json"))
    assert no.returncode == 1 and "missing.png does not exist" in no.stderr
    out = run("build", str(man), "--out", str(tmp_path / "o"))
    assert out.returncode == 0, out.stderr
    assert (tmp_path / "o" / "index.html").is_file()


def test_console_script_is_declared():
    import re
    from pathlib import Path
    t = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    assert re.search(r'webcompanion-canvas\s*=\s*"webcompanion\.canvas\.cli:main"', t)


def test_the_journey_command_is_declared_and_lists_its_verbs():
    import re
    from pathlib import Path
    t = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text()
    assert re.search(r'webcompanion-journey\s*=\s*"webcompanion\.journey\.cli:main"', t)
    out = subprocess.run([sys.executable, "-m", "webcompanion.journey.cli", "--help"], capture_output=True, text=True)
    assert out.returncode == 0
    for verb in ("register", "progress", "apps", "attach"):
        assert verb in out.stdout
