"""Wake the Claude session that opened a session, by a fleet message.

A session created with `claude_session_id` does not need a running
`webcompanion watch`. When a question is queued for it, the daemon asks fleet
(claude-annotate's `fleet/fleet.py`, the code that delivers a fleet tell) to
post one message to that Claude session's inbox socket. A message reaches an
idle session with nothing running in it, so there is no Monitor to expire and
no heartbeat to go stale. Fleet stores the message; when the session is not
running it waits and is delivered when the session joins the fleet again.

This module never posts to a socket itself: delivery, its check in the
transcript and its fallback are fleet's (`fleet _deliver-session`), so there is
one copy of that code. It only finds fleet, runs it in the background, and
keeps a log of what fleet answered (`wake.log` in the session's state dir).

The skill reads the event exactly as before (`webcompanion event`) and acks it
(`webcompanion ack`); the message is only the doorbell.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from webcompanion.atomic import write_text_atomic

CLAUDE_SESSION_FILE = "claude_session"
WAKE_LOG = "wake.log"
SENDER = "webcompanion"
# A Claude Code session id is a UUID; a bit of slack for other forms.
SESSION_ID_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]{7,63}$")
# A watcher that beat this recently is listening: it prints the event itself,
# so a message on top would make the session answer twice.
WATCHER_FRESH_S = 15
STATE_TTL_S = 10.0
FLEET_TIMEOUT_S = 60


def valid_session_id(value) -> bool:
    return isinstance(value, str) and bool(SESSION_ID_RE.match(value))


def remember(state_dir: Path, claude_session_id: str) -> None:
    write_text_atomic(Path(state_dir) / CLAUDE_SESSION_FILE, claude_session_id + "\n")


def claude_session_of(state_dir: Path) -> str | None:
    try:
        value = (Path(state_dir) / CLAUDE_SESSION_FILE).read_text().strip()
    except OSError:
        return None
    return value if valid_session_id(value) else None


def fleet_script() -> str | None:
    """fleet.py: WEBCOMPANION_FLEET, else the claude-annotate checkout
    ($CLAUDE_ANNOTATE_HOME, else ~/projects/claude-annotate). The service runs
    without a login PATH, so `fleet` on PATH is not looked for."""
    given = os.environ.get("WEBCOMPANION_FLEET")
    if given:
        return given if Path(given).is_file() else None
    home = os.environ.get("CLAUDE_ANNOTATE_HOME") or str(Path.home() / "projects" / "claude-annotate")
    p = Path(home) / "fleet" / "fleet.py"
    return str(p) if p.is_file() else None


def _env() -> dict:
    env = dict(os.environ)
    # The daemon is no session; a session's ids leaking in would make fleet
    # act as that session.
    for k in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_MESSAGING_SOCKET",
              "CLAUDE_CODE_MESSAGING_TOKEN", "FLEET_JOIN_NAME", "FLEET_AS"):
        env.pop(k, None)
    return env


def _fleet(args: list[str], stdin: str | None = None) -> tuple[int, str, str]:
    script = fleet_script()
    if script is None:
        return 127, "", "fleet not found (set WEBCOMPANION_FLEET or CLAUDE_ANNOTATE_HOME)"
    try:
        r = subprocess.run([sys.executable, script] + args, input=stdin, capture_output=True,
                           text=True, timeout=FLEET_TIMEOUT_S, env=_env())
    except (OSError, subprocess.SubprocessError) as e:
        return 1, "", f"could not run fleet: {e}"
    return r.returncode, r.stdout, r.stderr


def _log(state_dir: Path, entry: dict) -> None:
    entry = dict(entry, at=int(time.time()))
    try:
        with open(Path(state_dir) / WAKE_LOG, "a") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass


def event_text(kind: str, sid: str, event_id: str) -> str:
    return (f"WEBCOMPANION_EVENT skill={kind} sid={sid} event_id={event_id}\n"
            f"A question was asked on the {kind} page. Read it with "
            f"`webcompanion event --sid {sid} --event-id {event_id}`, answer it as the "
            f"skill says, then `webcompanion ack --sid {sid} --event-id {event_id}`.")


def end_text(kind: str, sid: str, cancelled: bool) -> str:
    word = "CANCELLED" if cancelled else "FINISHED"
    return (f"WEBCOMPANION_{word} skill={kind} sid={sid}\n"
            f"The user ended the {kind} session from its page. Handle it as the skill says.")


def send(state_dir: Path, claude_session_id: str, body: str, *, what: str,
         background: bool = True):
    """Post `body` to the Claude session through fleet. In a thread by
    default, so a route answers at once: fleet waits up to a few seconds to
    see the message in the transcript."""
    def run():
        payload = json.dumps({"session": claude_session_id, "sender": SENDER, "body": body})
        code, out, err = _fleet(["_deliver-session"], payload)
        result: dict = {"what": what, "session": claude_session_id, "code": code}
        try:
            result.update(json.loads(out.strip().splitlines()[-1]))
        except (ValueError, IndexError):
            result["error"] = (err or out).strip()[-500:]
        if code != 0 and "error" not in result:
            result["error"] = (err or out).strip()[-500:]
        _log(state_dir, result)
        if code != 0:
            print(f"webcompanion: could not wake {claude_session_id}: "
                  f"{result.get('error')}", file=sys.stderr)
        return result
    if not background:
        return run()
    t = threading.Thread(target=run, daemon=True, name="webcompanion-wake")
    t.start()
    return t


class Listeners:
    """Whether the Claude session behind a session would get a message now,
    as fleet says (`fleet _session-state`). Read in the background and kept
    for STATE_TTL_S, so a /poll never waits on `claude agents --json`."""

    def __init__(self, ttl: float = STATE_TTL_S, fetch=None):
        self.ttl = ttl
        self.fetch = fetch or self._fetch
        self.lock = threading.Lock()
        self.seen: dict[str, dict] = {}
        self.busy: set[str] = set()

    @staticmethod
    def _fetch(claude_session_id: str) -> dict:
        code, out, err = _fleet(["_session-state", claude_session_id])
        if code != 0:
            return {"member": None, "alive": None, "error": (err or out).strip()[-300:]}
        try:
            return json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"member": None, "alive": None, "error": "unreadable answer from fleet"}

    def _refresh(self, claude_session_id: str) -> None:
        try:
            state = self.fetch(claude_session_id)
        finally:
            with self.lock:
                self.busy.discard(claude_session_id)
        with self.lock:
            self.seen[claude_session_id] = dict(state, checked_at=time.time())

    def get(self, claude_session_id: str, *, wait: bool = False) -> dict:
        """The last answer (alive None while none came yet), asking again
        behind it when it is older than the ttl."""
        with self.lock:
            last = self.seen.get(claude_session_id)
            stale = last is None or time.time() - last["checked_at"] > self.ttl
            start = stale and claude_session_id not in self.busy
            if start:
                self.busy.add(claude_session_id)
        if start:
            if wait:
                self._refresh(claude_session_id)
            else:
                threading.Thread(target=self._refresh, args=(claude_session_id,),
                                 daemon=True, name="webcompanion-listener").start()
        with self.lock:
            last = self.seen.get(claude_session_id)
        if last is None:
            return {"via": "message", "member": None, "alive": None, "checked_at": None}
        out = {"via": "message", "member": last.get("member"), "alive": last.get("alive"),
               "checked_at": int(last["checked_at"])}
        if last.get("error"):
            out["error"] = last["error"]
        return out
