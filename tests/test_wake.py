"""A session opened with a Claude session id is woken by a fleet message when
a question is queued for it (wake.py), so no watcher has to run.

A fake fleet.py (WEBCOMPANION_FLEET) records each call and answers like the
real `_deliver-session` and `_session-state` do."""
from __future__ import annotations

import json
import sys
import textwrap
import time
from pathlib import Path

import pytest

from webcompanion import wake

CLAUDE = "0f4b8c1e-2d3a-4b5c-8d9e-112233445566"

FAKE = textwrap.dedent("""\
    import json, os, sys
    log = os.environ["FAKE_FLEET_LOG"]
    verb = sys.argv[1]
    stdin = sys.stdin.read() if verb == "_deliver-session" else ""
    with open(log, "a") as f:
        f.write(json.dumps({"argv": sys.argv[1:], "stdin": stdin,
                            "session_env": os.environ.get("CLAUDE_CODE_SESSION_ID")}) + "\\n")
    if verb == "_deliver-session":
        print(json.dumps({"id": 7, "state": "delivered", "delivery": "confirmed", "name": "rev"}))
    else:
        print(json.dumps({"member": True, "name": "rev", "alive": os.environ.get("FAKE_ALIVE") == "1"}))
""")


@pytest.fixture
def fleet(tmp_path, monkeypatch):
    script = tmp_path / "fleet.py"
    script.write_text(FAKE)
    log = tmp_path / "fleet.log"
    monkeypatch.setenv("WEBCOMPANION_FLEET", str(script))
    monkeypatch.setenv("FAKE_FLEET_LOG", str(log))
    monkeypatch.setenv("FAKE_ALIVE", "1")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "the-daemons-own-parent-session")

    class F:
        def calls(self, verb=None, wait=3.0):
            end = time.time() + wait
            while True:
                try:
                    got = [json.loads(x) for x in log.read_text().splitlines()]
                except OSError:
                    got = []
                got = [c for c in got if verb is None or c["argv"][0] == verb]
                if got or time.time() > end:
                    return got
                time.sleep(0.05)
    return F()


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


def test_a_queued_question_wakes_the_claude_session_through_fleet(call, fleet, daemon):
    s = _open(call)
    event_id = _ask(call, s)
    [c] = fleet.calls("_deliver-session")
    sent = json.loads(c["stdin"])
    assert sent["session"] == CLAUDE and sent["sender"] == "webcompanion"
    assert sent["body"].splitlines()[0] == (
        f"WEBCOMPANION_EVENT skill=interactive-review sid={s['sid']} event_id={event_id}")
    assert f"webcompanion ack --sid {s['sid']} --event-id {event_id}" in sent["body"]
    # The daemon is no session: a session id in its environment never reaches fleet.
    assert c["session_env"] is None
    # The event is still queued on disk, for `webcompanion event` and `ack`.
    status, _ = call("GET", f"/s/{s['sid']}/poll")
    assert status == 200


def test_wake_to_answers_with_what_fleet_says_about_the_session(call, fleet):
    _, s = call("POST", "/api/sessions", {"kind": "walkthrough", "cwd": "/proj"})
    status, body = call("POST", f"/s/{s['sid']}/api/wake-to", {"claude_session_id": CLAUDE})
    assert status == 200
    assert body["listener"]["member"] is True and body["listener"]["alive"] is True


@pytest.mark.parametrize("bad", ["", "x", "../../etc", 5, None])
def test_wake_to_refuses_what_is_not_a_session_id(call, bad):
    _, s = call("POST", "/api/sessions", {"kind": "walkthrough", "cwd": "/proj"})
    assert call("POST", f"/s/{s['sid']}/api/wake-to", {"claude_session_id": bad})[0] == 400


def test_create_takes_the_claude_session_id_too(call, fleet):
    _, s = call("POST", "/api/sessions", {"kind": "deck", "cwd": "/proj", "claude_session_id": CLAUDE})
    _ask(call, s)
    assert json.loads(fleet.calls("_deliver-session")[0]["stdin"])["session"] == CLAUDE
    assert call("POST", "/api/sessions", {"kind": "deck", "cwd": "/p", "claude_session_id": "../x"})[0] == 400


def test_a_session_without_a_claude_session_is_not_woken(call, fleet):
    s = _open(call, claude=None)
    _ask(call, s)
    assert fleet.calls(wait=0.5) == []


def test_a_listening_watcher_gets_the_event_itself_and_no_message_is_sent(call, fleet, daemon):
    s = _open(call)
    dirs = daemon.registry.lookup(s["sid"])
    (Path(dirs["state_dir"]) / "watcher_heartbeat").write_text(f"{int(time.time())}\n")
    _ask(call, s)
    assert fleet.calls("_deliver-session", wait=0.5) == []
    # A heartbeat gone stale is no listener: the next question is a message.
    (Path(dirs["state_dir"]) / "watcher_heartbeat").write_text(f"{int(time.time()) - 600}\n")
    _ask(call, s, "and now?")
    assert len(fleet.calls("_deliver-session")) == 1


def test_an_end_the_user_makes_wakes_the_session_and_claudes_own_end_does_not(call, fleet):
    s = _open(call)
    call("POST", f"/s/{s['sid']}/api/finish", {"by": "claude"})
    assert fleet.calls("_deliver-session", wait=0.5) == []
    t = _open(call)
    call("POST", f"/s/{t['sid']}/api/cancel")
    [c] = fleet.calls("_deliver-session")
    assert json.loads(c["stdin"])["body"].startswith(
        f"WEBCOMPANION_CANCELLED skill=interactive-review sid={t['sid']}")
    # Ended already: a second end says nothing more.
    call("POST", f"/s/{t['sid']}/api/finish")
    time.sleep(0.3)
    assert len(fleet.calls("_deliver-session")) == 1


def test_an_ended_session_queues_no_wake(call, fleet):
    s = _open(call)
    call("POST", f"/s/{s['sid']}/api/finish", {"by": "claude"})
    call("PUT", f"/s/{s['sid']}/items/a-1", {"t": "x"})
    call("POST", f"/s/{s['sid']}/api/submit", {"anchor": "a-1", "text": "late"})
    assert fleet.calls("_deliver-session", wait=0.5) == []


def test_poll_carries_the_listener_and_reads_it_in_the_background(call, fleet, monkeypatch):
    s = _open(call)
    _, p = call("GET", f"/s/{s['sid']}/poll")
    assert p["listener"]["via"] == "message" and p["listener"]["alive"] is True
    _, plain = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/proj"})
    assert call("GET", f"/s/{plain['sid']}/poll")[1]["listener"] is None


def test_listeners_keep_an_answer_for_the_ttl_and_never_block_a_poll():
    asked = []

    def fetch(sid):
        asked.append(sid)
        time.sleep(0.2)
        return {"member": True, "alive": len(asked) == 1}

    lis = wake.Listeners(ttl=0.5, fetch=fetch)
    first = lis.get(CLAUDE)
    assert first["alive"] is None  # nothing known yet, and the call did not wait
    time.sleep(0.3)
    assert lis.get(CLAUDE)["alive"] is True
    assert asked == [CLAUDE]
    time.sleep(0.4)
    assert lis.get(CLAUDE)["alive"] is True  # stale: the old answer, a new one asked behind it
    time.sleep(0.3)
    assert lis.get(CLAUDE)["alive"] is False and len(asked) == 2


def test_a_missing_fleet_is_logged_and_never_raises(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBCOMPANION_FLEET", str(tmp_path / "nope.py"))
    res = wake.send(tmp_path, CLAUDE, "x", what="event", background=False)
    assert res["code"] == 127 and "fleet not found" in res["error"]
    assert json.loads((tmp_path / "wake.log").read_text())["what"] == "event"


def test_the_client_sends_by_claude_on_end(monkeypatch):
    from webcompanion.client import Client
    seen = []
    c = Client("http://127.0.0.1:1", "t")
    monkeypatch.setattr(c, "_request", lambda m, p, b=None: seen.append((p, b)) or (200, {}))
    c.finish("s1")
    c.cancel("s1")
    assert seen == [("/s/s1/api/finish", {"by": "claude"}), ("/s/s1/api/cancel", {"by": "claude"})]
