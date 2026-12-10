from __future__ import annotations

import json

import pytest

from webcompanion.commands import end, push, unfinish, update


def test_push_creates_a_session_and_prints_the_url(wired, tmp_path, capsys):
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {"b-1": {"text": "hello"}}}))
    rc = push.run(["--kind", "annotate", "--cwd", str(tmp_path),
                   "--title", "My Plan", "--items", str(doc)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "/s/" in out


def test_push_prints_shell_evaluable_output(wired, tmp_path, capsys):
    # The reference docs used to parse curl output with hand-rolled
    # `python3 -c 'import json...'` one-liners. This is what removes them.
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {}}))
    push.run(["--kind", "annotate", "--cwd", str(tmp_path), "--title", "T",
              "--items", str(doc), "--eval"])
    out = capsys.readouterr().out
    assert "WC_SID=" in out and "WC_URL=" in out and "WC_SLUG=" in out


def test_update_replaces_one_item(wired, tmp_path, capsys):
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {"b-1": {"text": "before"}}}))
    push.run(["--kind", "annotate", "--cwd", str(tmp_path), "--title", "T",
              "--items", str(doc), "--eval"])
    sid = [l for l in capsys.readouterr().out.splitlines() if l.startswith("WC_SID=")][0][7:]
    body = tmp_path / "one.json"
    body.write_text(json.dumps({"text": "after"}))
    assert update.run(["--sid", sid, "--anchor", "b-1", "--body", str(body)]) == 0


def test_end_finishes_the_session(wired, tmp_path, capsys):
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {}}))
    push.run(["--kind", "annotate", "--cwd", str(tmp_path), "--title", "T",
              "--items", str(doc), "--eval"])
    sid = [l for l in capsys.readouterr().out.splitlines() if l.startswith("WC_SID=")][0][7:]
    assert end.run(["--sid", sid]) == 0


def test_unfinish_reopens_a_finished_session(wired, tmp_path, capsys):
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {}}))
    push.run(["--kind", "annotate", "--cwd", str(tmp_path), "--title", "T",
              "--items", str(doc), "--eval"])
    sid = [l for l in capsys.readouterr().out.splitlines() if l.startswith("WC_SID=")][0][7:]
    assert end.run(["--sid", sid]) == 0
    assert unfinish.run(["--sid", sid]) == 0


def test_a_payload_over_the_limit_is_refused_before_it_is_sent(wired, tmp_path, capsys):
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {"b-1": {"t": "x" * (6 * 1024 * 1024)}}}))
    rc = push.run(["--kind", "annotate", "--cwd", str(tmp_path), "--title", "T",
                   "--items", str(doc)])
    assert rc != 0
    assert "too large" in capsys.readouterr().err


def test_no_config_never_opens_a_socket_at_all(tmp_path, monkeypatch, capsys):
    """The regression this exists for: `config.load()` falls back to the
    default host and port for a missing file, which is right for the daemon's
    own boot and wrong for a client. An unconfigured client therefore aimed
    every request at whatever was listening on the default port and -- since
    the daemon trusts any loopback caller as its owner -- did not merely read
    it, it created sessions on it. This suite's own "no daemon" tests wrote 19
    real sessions into the real daemon on this machine before it was noticed.

    Asserting the message is not enough: a client that connects, fails for
    some other reason, and prints the same text would pass. So this asserts
    the stronger property the fix actually provides -- no socket is opened.
    """
    import webcompanion.client as clientmod
    from webcompanion import config as cfgmod

    monkeypatch.setattr(cfgmod, "config_path", lambda: tmp_path / "nope.json")

    def explode(*a, **k):
        raise AssertionError(
            "an unconfigured client opened a socket; it must refuse first")

    monkeypatch.setattr(clientmod.urllib.request, "urlopen", explode)

    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {}}))
    rc = push.run(["--kind", "annotate", "--cwd", str(tmp_path), "--title", "T",
                   "--items", str(doc)])

    assert rc != 0, "a push with no configuration must fail, not go looking"
    assert "not installed" in capsys.readouterr().err


def test_a_missing_daemon_prints_the_install_command_and_never_starts_one(
        tmp_path, monkeypatch, capsys):
    from webcompanion import config as cfgmod
    p = tmp_path / "config.json"
    monkeypatch.setattr(cfgmod, "config_path", lambda: p)
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {}}))
    rc = push.run(["--kind", "annotate", "--cwd", str(tmp_path), "--title", "T",
                   "--items", str(doc)])
    err = capsys.readouterr().err
    assert rc != 0
    assert "webcompanion install-service" in err


def test_a_contract_mismatch_names_which_side_is_old(wired, tmp_path, monkeypatch, capsys):
    import webcompanion.client as clientmod
    monkeypatch.setattr(clientmod, "CONTRACT", 99)
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {}}))
    rc = push.run(["--kind", "annotate", "--cwd", str(tmp_path), "--title", "T",
                   "--items", str(doc)])
    assert rc != 0
    assert "daemon" in capsys.readouterr().err


def test_push_eval_output_includes_the_state_dir(wired, tmp_path, capsys):
    doc = tmp_path / "doc.json"
    doc.write_text(json.dumps({"items": {}}))
    push.run(["--kind", "show-diff", "--cwd", str(tmp_path), "--title", "T",
              "--items", str(doc), "--eval"])
    out = capsys.readouterr().out
    lines = {l.split("=", 1)[0]: l.split("=", 1)[1] for l in out.splitlines() if "=" in l}
    assert "WC_STATE_DIR" in lines
    from pathlib import Path
    assert Path(lines["WC_STATE_DIR"].strip("'\"")).is_dir()


# ── a daemon that answers garbage, or is not the daemon at all ──────────

import socket
import threading

import pytest


@pytest.fixture
def raw_server():
    """A server that answers every request with the given bytes and hangs up."""
    servers = []

    def start(answer: bytes):
        srv = socket.create_server(("127.0.0.1", 0))
        servers.append(srv)
        got = []

        def serve():
            while True:
                try:
                    conn, _ = srv.accept()
                except OSError:
                    return
                got.append(conn.recv(65536))
                conn.sendall(answer)
                conn.close()
        threading.Thread(target=serve, daemon=True).start()
        return f"http://127.0.0.1:{srv.getsockname()[1]}", got
    yield start
    for srv in servers:
        srv.close()


def _answer(body: bytes, status="200 OK", length=None) -> bytes:
    n = len(body) if length is None else length
    return b"HTTP/1.1 %s\r\nContent-Length: %d\r\n\r\n" % (status.encode(), n) + body


@pytest.mark.parametrize("answer", [
    b"not http at all\r\n\r\n",
    _answer(b"{\"a\":", length=500),
    _answer(b"{ not json"),
    _answer(b"{\xff\xfe"),
    _answer(b"cut", status="500 Oops", length=500),
])
def test_a_garbage_answer_is_one_of_the_four_errors(raw_server, answer):
    from webcompanion.client import Client
    from webcompanion.commands._common import REPORTABLE
    url, _ = raw_server(answer)
    with pytest.raises(REPORTABLE):
        Client(url).list_sessions("/x")


@pytest.mark.parametrize("answer", [_answer(b"<html>hello</html>"), _answer(b"{}"), _answer(b"[]")])
def test_another_server_on_the_port_is_not_the_daemon(raw_server, answer):
    from webcompanion.client import Client, HttpError
    url, _ = raw_server(answer)
    with pytest.raises(HttpError, match="not the webcompanion daemon"):
        Client(url).health()


@pytest.mark.parametrize("sid", ["my plan", "σχέδιο", "a?b#c"])
def test_a_sid_typed_wrong_is_a_404_and_not_a_traceback(wired, sid, capsys):
    from webcompanion.commands import end
    assert end.run(["--sid", sid]) == 1
    assert "404" in capsys.readouterr().err


def test_a_password_outside_latin1_still_reaches_the_daemon(wired):
    from webcompanion.client import Client
    assert Client(wired.url, "κωδικός").health()["contract"]


def test_a_proxy_never_sees_a_call_to_the_daemon(wired, raw_server, monkeypatch):
    from webcompanion.client import Client
    url, seen = raw_server(_answer(b"{}"))
    monkeypatch.setenv("http_proxy", url)
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    # urlopen keeps its first opener, built before this test set the proxy.
    monkeypatch.setattr("urllib.request._opener", None)
    assert Client(wired.url, "secret").health()["contract"]
    assert seen == []


def test_forget_prints_the_answer_as_one_object(wired, tmp_path, capsys):
    from webcompanion.client import Client
    from webcompanion.commands import forget
    sid = Client(wired.url).create("deck", str(tmp_path))["sid"]
    assert forget.run(["--sid", sid, "--force"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "sid": sid, "kind": "deck"}


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_the_log_an_error_names_is_the_one_the_service_writes(monkeypatch, platform):
    import sys

    from webcompanion import client
    from webcompanion.commands import install_service as svc
    monkeypatch.setattr(sys, "platform", platform)
    assert client._log_path() == str(svc.default_log_path())


def test_help_is_not_an_error(capsys):
    from webcompanion import cli
    assert cli.main(["--help"]) == 0
    assert cli.main(["no-such-command"]) == 2


@pytest.mark.parametrize("command,flag", [("update", "--body"), ("push", "--items"), ("reply", "--text")])
def test_an_input_file_that_is_not_utf8_is_reported(wired, tmp_path, capsys, command, flag):
    from webcompanion import cli
    bad = tmp_path / "in"
    bad.write_bytes(b"{\"items\": \"\xff\xfe\"}")
    rest = ["--kind", "deck", "--cwd", "/x"] if command == "push" else ["--sid", "s", "--anchor", "a"]
    assert cli.main([command, flag, str(bad)] + rest) == 1
    assert str(bad) in capsys.readouterr().err
