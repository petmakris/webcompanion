"""The write token falls back to the owner's shared password file, and a token in the config overrides it."""
import json

from webcompanion import config as cfgmod


def _home(tmp_path, monkeypatch, shared=None, own=None):
    monkeypatch.setenv("HOME", str(tmp_path))
    if shared is not None:
        (tmp_path / ".config").mkdir()
        (tmp_path / ".config" / "shared-token").write_text(shared)
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"port": 1234, "token": own or ""}))
    return path


def test_the_shared_password_is_the_token_when_the_config_names_none(tmp_path, monkeypatch):
    path = _home(tmp_path, monkeypatch, shared="blue-river\n")
    cfg = cfgmod.load(path)
    assert cfg.token == "blue-river"


def test_a_token_in_the_config_overrides_the_shared_password(tmp_path, monkeypatch):
    path = _home(tmp_path, monkeypatch, shared="blue-river", own="own-token")
    cfg = cfgmod.load(path)
    assert cfg.token == "own-token"


def test_writing_the_config_never_copies_the_shared_password_into_it(tmp_path, monkeypatch):
    path = _home(tmp_path, monkeypatch, shared="blue-river")
    cfgmod.write(cfgmod.load(path), path)
    assert json.loads(path.read_text())["token"] == ""


def test_no_shared_file_and_no_token_leaves_the_token_empty(tmp_path, monkeypatch):
    path = _home(tmp_path, monkeypatch)
    cfg = cfgmod.load(path)
    assert cfg.token == ""
