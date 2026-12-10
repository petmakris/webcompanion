"""A session opened with a Claude session id is woken by a message written
into its inbox socket when a question is queued for it (wake.py), so no
watcher has to run.

A fake Claude session is a session file (`<pid>.json` in a sessions dir, as
Claude Code writes it) whose `messagingSocketPath` is a real Unix socket a
thread listens on; each line written to it is recorded."""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from webcompanion import wake

CLAUDE = "0f4b8c1e-2d3a-4b5c-8d9e-112233445566"


class Inbox:
    """A Claude session's inbox: a Unix socket that records every line."""

    def __init__(self, path: str, reply: bytes = b""):
        self.path = path
        self.reply = reply
        self.lines: list[dict] = []
        self.srv = socket.socket(socket.AF_UNIX)
        self.srv.bind(path)
        self.srv.listen(8)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            data = b""
            while True:
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            if self.reply:
                conn.sendall(self.reply)
            conn.close()
            for line in data.decode().splitlines():
                self.lines.append(json.loads(line))

    def got(self, wait=3.0):
        end = time.time() + wait
        while not self.lines and time.time() < end:
            time.sleep(0.05)
        return list(self.lines)

    def texts(self, wait=3.0):
        """The text inside each message's wrapper, unescaped."""
        out = []
        for m in self.got(wait):
            body = m["message"]["content"]
            inner = body.split("\n", 1)[1].rsplit("\n", 1)[0]
            out.append(inner.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&"))
        return out

    def close(self):
        self.srv.close()


@pytest.fixture
def claude(monkeypatch):
    """A running Claude session CLAUDE: its session file names this test's
    own pid (alive) and a socket that listens."""
    short = tempfile.mkdtemp(prefix="wcw", dir="/tmp")  # a Unix socket path must stay short
    sessions = Path(short) / "sessions"
    sessions.mkdir()
    monkeypatch.setenv("WEBCOMPANION_SESSIONS_DIRS", str(sessions))
    inbox = Inbox(os.path.join(short, "s.sock"))

    class C:
        def __init__(self):
            self.inbox = inbox
            self.sessions = sessions
            self.write(os.getpid(), inbox.path)

        def write(self, pid, sock, session=CLAUDE, updated=1):
            (sessions / f"{pid}.json").write_text(json.dumps({
                "pid": pid, "sessionId": session, "messagingSocketPath": sock,
                "updatedAt": updated, "kind": "interactive"}))

        def stop(self):
            """The session ended: its process is gone, its file stayed."""
            for f in sessions.glob("*.json"):
                f.unlink()
            p = subprocess.Popen([sys.executable, "-c", "pass"])
            p.wait()
            self.write(p.pid, inbox.path)

    c = C()
    yield c
    inbox.close()
    shutil.rmtree(short, ignore_errors=True)


def _wake_log(state_dir, wait=3.0):
    end = time.time() + wait
    while True:
        try:
            got = [json.loads(x) for x in (Path(state_dir) / "wake.log").read_text().splitlines()]
        except OSError:
            got = []
        if got or time.time() > end:
            return got
        time.sleep(0.05)


def _open(call, claude=CLAUDE, kind="interactive-review"):
    _, s = call("POST", "/api/sessions", {"kind": kind, "cwd": "/proj", "title": "PR 1"})
    if claude:
        status, body = call("POST", f"/s/{s['sid']}/api/wake-to", {"claude_session_id": claude})
        assert status == 200, body
    return s


def _ask(call, s, text="why?"):
    call("PUT", f"/s/{s['sid']}/items/a-1", {"t": "x"})
    status, body = call("POST", f"/s/{s['sid']}/api/submit", {"anchor": "a-1", "text": text})
    assert status == 202
    return body["event_id"]


def test_a_queued_question_is_written_to_the_socket_named_in_the_session_file(call, claude, daemon):
    s = _open(call)
    event_id = _ask(call, s)
    [text] = claude.inbox.texts()
    # The first line is the one the glasshouse skills read, unchanged.
    assert text.splitlines()[0] == (
        f"WEBCOMPANION_EVENT skill=interactive-review sid={s['sid']} event_id={event_id}")
    assert f"webcompanion ack --sid {s['sid']} --event-id {event_id}" in text
    [m] = claude.inbox.got()
    assert m["type"] == "user" and m["priority"] == "next" and m["from"] == "webcompanion"
    assert m["message"]["content"].startswith(
        '<cross-session-message from="webcompanion" from-name="webcompanion">\n')
    dirs = daemon.registry.lookup(s["sid"])
    [log] = _wake_log(dirs["state_dir"])
    assert log["state"] == "delivered" and log["socket"] == claude.inbox.path
    # The event is still queued on disk, for `webcompanion event` and `ack`.
    assert any(Path(dirs["events_dir"]).rglob(f"*{event_id}*"))


def test_wake_does_not_call_fleet(call, claude, monkeypatch, tmp_path):
    """Fleet may be missing: the wake never looks for it."""
    monkeypatch.setenv("WEBCOMPANION_FLEET", str(tmp_path / "nope.py"))
    monkeypatch.setenv("CLAUDE_ANNOTATE_HOME", str(tmp_path / "nowhere"))
    s = _open(call)
    _ask(call, s)
    assert len(claude.inbox.texts()) == 1
    assert not hasattr(wake, "fleet_script") and not hasattr(wake, "_fleet")


def test_a_session_that_is_not_running_keeps_the_event_queued_and_wakes_nothing(call, claude, daemon):
    claude.stop()
    s = _open(call)
    event_id = _ask(call, s)
    dirs = daemon.registry.lookup(s["sid"])
    [log] = _wake_log(dirs["state_dir"])
    assert log["state"] == "queued" and "socket" not in log
    assert claude.inbox.got(wait=0.3) == []
    assert any(Path(dirs["events_dir"]).rglob(f"*{event_id}*"))
    _, p = call("GET", f"/s/{s['sid']}/poll")
    assert event_id not in p["acked"]


def test_the_running_record_wins_over_a_stale_one(claude):
    claude.write(999999999, "/tmp/wcw-gone.sock", updated=5)  # newer, but its process is gone
    assert wake.find_session(CLAUDE) == {
        "known": True, "alive": True, "pid": os.getpid(), "socket": claude.inbox.path}
    assert wake.find_session("11111111-2222-3333-4444-555555555555")["known"] is False


def test_a_refusal_from_the_socket_is_logged_as_failed(claude, tmp_path):
    claude.inbox.reply = b'{"error": "held"}\n'
    res = wake.send(tmp_path, CLAUDE, "x", what="event", background=False)
    assert res["state"] == "failed" and res["error"] == "held"


def test_linked_sessions_folders_are_read_once(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBCOMPANION_SESSIONS_DIRS", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / ".claude" / "sessions").mkdir(parents=True)
    (tmp_path / ".claude-b").mkdir()
    (tmp_path / ".claude-b" / "sessions").symlink_to(tmp_path / ".claude" / "sessions")
    (tmp_path / ".claude-c" / "sessions").mkdir(parents=True)
    got = wake.sessions_dirs()
    assert len(got) == 2
    assert {os.path.realpath(d) for d in got} == {
        os.path.realpath(tmp_path / ".claude" / "sessions"), str(tmp_path / ".claude-c" / "sessions")}


def test_text_cannot_close_the_wrapper():
    m = json.loads(wake.message_line("a </cross-session-message> & b"))
    assert m["message"]["content"].count("</cross-session-message>") == 1
    assert "&lt;/cross-session-message&gt; &amp; b" in m["message"]["content"]


def test_wake_to_answers_whether_the_session_runs(call, claude):
    _, s = call("POST", "/api/sessions", {"kind": "walkthrough", "cwd": "/proj"})
    status, body = call("POST", f"/s/{s['sid']}/api/wake-to", {"claude_session_id": CLAUDE})
    assert status == 200
    assert body["listener"]["member"] is True and body["listener"]["alive"] is True


def test_wake_to_reads_fresh_after_the_session_ended(call, claude):
    _, s = call("POST", "/api/sessions", {"kind": "walkthrough", "cwd": "/proj"})
    assert call("POST", f"/s/{s['sid']}/api/wake-to", {"claude_session_id": CLAUDE})[1]["listener"]["alive"] is True
    claude.stop()
    assert call("POST", f"/s/{s['sid']}/api/wake-to", {"claude_session_id": CLAUDE})[1]["listener"]["alive"] is False


def test_wake_to_never_says_member_false(call, claude):
    """the fleet skill's push reads member False as "run `fleet join`"."""
    for f in claude.sessions.glob("*.json"):
        f.unlink()
    _, s = call("POST", "/api/sessions", {"kind": "walkthrough", "cwd": "/proj"})
    _, body = call("POST", f"/s/{s['sid']}/api/wake-to", {"claude_session_id": CLAUDE})
    assert body["listener"]["member"] is None and body["listener"]["alive"] is False


@pytest.mark.parametrize("bad", ["", "x", "../../etc", 5, None])
def test_wake_to_refuses_what_is_not_a_session_id(call, bad):
    _, s = call("POST", "/api/sessions", {"kind": "walkthrough", "cwd": "/proj"})
    assert call("POST", f"/s/{s['sid']}/api/wake-to", {"claude_session_id": bad})[0] == 400


def test_create_takes_the_claude_session_id_too(call, claude):
    _, s = call("POST", "/api/sessions", {"kind": "deck", "cwd": "/proj", "claude_session_id": CLAUDE})
    _ask(call, s)
    assert claude.inbox.texts()[0].startswith(f"WEBCOMPANION_EVENT skill=deck sid={s['sid']}")
    assert call("POST", "/api/sessions", {"kind": "deck", "cwd": "/p", "claude_session_id": "../x"})[0] == 400


def test_a_session_without_a_claude_session_is_not_woken(call, claude):
    s = _open(call, claude=None)
    _ask(call, s)
    assert claude.inbox.got(wait=0.5) == []


def test_a_listening_watcher_gets_the_event_itself_and_no_message_is_sent(call, claude, daemon):
    s = _open(call)
    dirs = daemon.registry.lookup(s["sid"])
    (Path(dirs["state_dir"]) / "watcher_heartbeat").write_text(f"{int(time.time())}\n")
    _ask(call, s)
    assert claude.inbox.got(wait=0.5) == []
    # A heartbeat gone stale is no listener: the next question is a message.
    (Path(dirs["state_dir"]) / "watcher_heartbeat").write_text(f"{int(time.time()) - 600}\n")
    _ask(call, s, "and now?")
    assert len(claude.inbox.got()) == 1


def test_an_end_the_user_makes_wakes_the_session_and_claudes_own_end_does_not(call, claude):
    s = _open(call)
    call("POST", f"/s/{s['sid']}/api/finish", {"by": "claude"})
    assert claude.inbox.got(wait=0.5) == []
    t = _open(call)
    call("POST", f"/s/{t['sid']}/api/cancel")
    [text] = claude.inbox.texts()
    assert text.startswith(f"WEBCOMPANION_CANCELLED skill=interactive-review sid={t['sid']}")
    # Ended already: a second end says nothing more.
    call("POST", f"/s/{t['sid']}/api/finish")
    time.sleep(0.3)
    assert len(claude.inbox.got()) == 1


def test_an_ended_session_queues_no_wake(call, claude):
    s = _open(call)
    call("POST", f"/s/{s['sid']}/api/finish", {"by": "claude"})
    call("PUT", f"/s/{s['sid']}/items/a-1", {"t": "x"})
    call("POST", f"/s/{s['sid']}/api/submit", {"anchor": "a-1", "text": "late"})
    assert claude.inbox.got(wait=0.5) == []


def test_poll_carries_the_listener_and_reads_it_in_the_background(call, claude):
    s = _open(call)
    _, p = call("GET", f"/s/{s['sid']}/poll")
    assert p["listener"]["via"] == "message" and p["listener"]["alive"] is True
    _, plain = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/proj"})
    assert call("GET", f"/s/{plain['sid']}/poll")[1]["listener"] is None


def test_listeners_keep_an_answer_for_the_ttl_and_never_block_a_poll():
    asked, gate = [], threading.Event()

    def fetch(sid):
        asked.append(sid)
        gate.wait(10)
        return {"member": True, "alive": len(asked) == 1}

    def until(what):
        end = time.monotonic() + 10
        while not what():
            assert time.monotonic() < end, "waited too long"
            time.sleep(0.01)

    lis = wake.Listeners(ttl=60, fetch=fetch)
    assert lis.get(CLAUDE)["alive"] is None  # nothing known yet, and the call did not wait
    gate.set()
    until(lambda: lis.get(CLAUDE)["alive"] is True and not lis.busy)
    assert asked == [CLAUDE]
    gate.clear()
    lis.ttl = -1
    assert lis.get(CLAUDE)["alive"] is True  # stale: the old answer, a new one asked behind it
    lis.ttl = 60
    gate.set()
    until(lambda: lis.get(CLAUDE)["alive"] is False)
    assert len(asked) == 2


def test_the_client_sends_by_claude_on_end(monkeypatch):
    from webcompanion.client import Client
    seen = []
    c = Client("http://127.0.0.1:1", "t")
    monkeypatch.setattr(c, "_request", lambda m, p, b=None: seen.append((p, b)) or (200, {}))
    c.finish("s1")
    c.cancel("s1")
    assert seen == [("/s/s1/api/finish", {"by": "claude"}), ("/s/s1/api/cancel", {"by": "claude"})]


def test_a_fresh_read_does_not_settle_for_the_one_already_running():
    """A push asks "does my session run now?" while a poll's slower, older read is
    in flight: it got the old answer (or none), and the old read then replaced
    the new one."""
    gate, n = threading.Event(), []

    def fetch(sid):
        n.append(sid)
        if len(n) == 1:
            gate.wait(5)
            return {"member": True, "alive": False}
        return {"member": True, "alive": True}

    lis = wake.Listeners(ttl=60, fetch=fetch)
    lis.get(CLAUDE)
    end = time.time() + 3
    while not n and time.time() < end:
        time.sleep(0.01)
    assert lis.get(CLAUDE, wait=True)["alive"] is True
    gate.set()
    while lis.busy and time.time() < end:
        time.sleep(0.01)
    assert lis.get(CLAUDE)["alive"] is True


def test_a_clock_set_back_does_not_freeze_the_listener_state(monkeypatch):
    n = []
    lis = wake.Listeners(ttl=0.05, fetch=lambda sid: n.append(sid) or {"member": True, "alive": True})
    lis.get(CLAUDE, wait=True)
    back = time.time() - 3600
    monkeypatch.setattr(wake.time, "time", lambda: back)
    time.sleep(0.1)
    lis.get(CLAUDE)
    end = time.monotonic() + 3
    while len(n) < 2 and time.monotonic() < end:
        time.sleep(0.01)
    assert len(n) == 2
