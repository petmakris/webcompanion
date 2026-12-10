"""Wake the Claude session that opened a session, by a message to its inbox.

A session created with `claude_session_id` does not need a running
`webcompanion watch`. When a question is queued for it, the daemon writes one
message into that Claude session's inbox socket. A message reaches an idle
session with nothing running in it, so there is no Monitor to expire and no
heartbeat to go stale.

The socket is found from Claude Code's own per-process session files
(`~/.claude*/sessions/<pid>.json`, each holding `pid`, `sessionId` and
`messagingSocketPath`). The line written is the one fleet's `post()` writes
(the fleet repository `fleet/fleet.py`), copied here so webcompanion needs no fleet.

When the Claude session is not running, nothing is sent: the event stays
queued in the session's state dir, and the skill reads it with
`webcompanion event` and acks it with `webcompanion ack` when it runs again.
Each attempt is a line of `wake.log` in the session's state dir.
"""
from __future__ import annotations

import glob
import json
import os
import re
import socket
import sys
import threading
import time
import uuid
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
SOCKET_TIMEOUT_S = 5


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


def sessions_dirs() -> list[Path]:
    """Where Claude Code keeps its per-process session files:
    WEBCOMPANION_SESSIONS_DIRS (paths joined by os.pathsep), else every
    `~/.claude*/sessions` (one per account's config dir)."""
    given = os.environ.get("WEBCOMPANION_SESSIONS_DIRS")
    if given is not None:
        return [Path(d) for d in given.split(os.pathsep) if d]
    out, seen = [], set()
    for d in sorted(glob.glob(str(Path.home() / ".claude*" / "sessions"))):
        real = os.path.realpath(d)  # account dirs often link one shared folder
        if real not in seen:
            seen.add(real)
            out.append(Path(d))
    return out


def pid_running(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, ValueError, TypeError, OverflowError):
        return isinstance(pid, int) and pid > 0
    return True


def session_records(claude_session_id: str) -> list[dict]:
    """Every session file naming this Claude session, newest first."""
    out = []
    for d in sessions_dirs():
        for f in d.glob("*.json"):
            try:
                info = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(info, dict) and info.get("sessionId") == claude_session_id:
                out.append(info)
    out.sort(key=lambda i: i.get("updatedAt") or 0, reverse=True)
    return out


def find_session(claude_session_id: str) -> dict:
    """{known, alive, pid, socket}: whether a session file names the session,
    whether its process runs, and the inbox socket a wake would be written to
    (None when it is not running)."""
    records = session_records(claude_session_id)
    for info in records:
        sock = info.get("messagingSocketPath")
        if pid_running(info.get("pid")) and isinstance(sock, str) and sock and os.path.exists(sock):
            return {"known": True, "alive": True, "pid": info.get("pid"), "socket": sock}
    return {"known": bool(records), "alive": False, "pid": None, "socket": None}


def _attr(s) -> str:
    return str(s).replace('"', "'").replace("<", "(").replace(">", ")").replace("\n", " ")


ERROR_TYPES = ("error", "refused", "rejected", "denied", "held", "not_sent")


def reply_problem(raw: bytes) -> str | None:
    """Why a socket reply says the message was not taken, or None. Only an
    explicit refusal counts: a JSON line with `error`, `ok` false or an
    error-like `type` (fleet's `reply_problem`)."""
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict):
            continue
        if r.get("error"):
            e = r["error"]
            return str(e.get("message") or e if isinstance(e, dict) else e)[:200]
        if r.get("ok") is False or str(r.get("type") or r.get("status") or "").lower() in ERROR_TYPES:
            return str(r.get("message") or r.get("reason") or r.get("type") or r.get("status"))[:200]
    return None


def message_line(text: str, sender: str = SENDER) -> str:
    """The one JSON line an inbox socket takes, as fleet's `post()` writes it.
    < > & in the text are escaped so it cannot close the wrapper."""
    body = '<cross-session-message from="%s" from-name="%s">\n%s\n</cross-session-message>' % (
        _attr(sender), _attr(sender),
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    msg = {"msgV": 1, "msg_id": str(uuid.uuid4()), "type": "user",
           "message": {"role": "user", "content": body}, "priority": "next", "from": sender}
    return json.dumps(msg) + "\n"


def post(path: str, text: str) -> tuple[bool, str]:
    """Write one message into an inbox socket -> (written, why not). The socket
    takes it without an auth line on macOS and Linux, so none is sent."""
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(SOCKET_TIMEOUT_S)
    raw = b""
    try:
        s.connect(path)
        s.sendall(message_line(text).encode())
        try:
            s.shutdown(socket.SHUT_WR)
            s.settimeout(0.5)
            raw = s.recv(4096)
        except OSError:
            pass
    except OSError as e:
        return False, f"the inbox socket refused the connection ({e})"
    finally:
        s.close()
    why = reply_problem(raw)
    return (False, why) if why else (True, "")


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


WAKE_NOTE = ("(Sent by the webcompanion daemon straight to this session, "
             "not through fleet: there is no fleet message to ack.)")


def send(state_dir: Path, claude_session_id: str, body: str, *, what: str,
         background: bool = True):
    """Write `body` into the Claude session's inbox socket. A session that is
    not running gets nothing: its event stays queued for `webcompanion event`.
    In a thread by default, so a route answers at once."""
    def run():
        result: dict = {"what": what, "session": claude_session_id}
        found = find_session(claude_session_id)
        if not found["alive"]:
            result.update(state="queued", reason="the session is not running")
        else:
            written, why = post(found["socket"], body + "\n" + WAKE_NOTE)
            result.update(pid=found["pid"], socket=found["socket"])
            if written:
                result["state"] = "delivered"
            else:
                result.update(state="failed", error=why)
                print(f"webcompanion: could not wake {claude_session_id}: {why}", file=sys.stderr)
        _log(state_dir, result)
        return result
    if not background:
        return run()
    t = threading.Thread(target=run, daemon=True, name="webcompanion-wake")
    t.start()
    return t


class Listeners:
    """Whether the Claude session behind a session would get a message now,
    read from the session files (`find_session`). Read in the background and
    kept for STATE_TTL_S, so a /poll never waits on a disk scan."""

    def __init__(self, ttl: float = STATE_TTL_S, fetch=None):
        self.ttl = ttl
        self.fetch = fetch or self._fetch
        self.lock = threading.Lock()
        self.seen: dict[str, dict] = {}
        self.busy: set[str] = set()

    @staticmethod
    def _fetch(claude_session_id: str) -> dict:
        found = find_session(claude_session_id)
        # `member` stays in the answer for old readers. It is never False:
        # the fleet skill's push reads False as "run `fleet join`", and no
        # join is needed now. A session file naming the session is True.
        return {"member": True if found["known"] else None, "alive": found["alive"]}

    def _refresh(self, claude_session_id: str) -> None:
        asked = time.monotonic()
        state = self.fetch(claude_session_id)
        with self.lock:
            last = self.seen.get(claude_session_id)
            # A read that began earlier and ended later knows less.
            if last is None or last["asked"] <= asked:
                self.seen[claude_session_id] = dict(state, checked_at=time.time(), asked=asked)

    def _refresh_behind(self, claude_session_id: str) -> None:
        try:
            self._refresh(claude_session_id)
        finally:
            with self.lock:
                self.busy.discard(claude_session_id)

    def get(self, claude_session_id: str, *, wait: bool = False) -> dict:
        """The last answer (alive None while none came yet), asking again
        behind it when it is older than the ttl. `wait` reads it fresh now."""
        with self.lock:
            last = self.seen.get(claude_session_id)
            stale = last is None or time.monotonic() - last["asked"] > self.ttl
            start = stale and not wait and claude_session_id not in self.busy
            if start:
                self.busy.add(claude_session_id)
        if wait:
            self._refresh(claude_session_id)
        elif start:
            threading.Thread(target=self._refresh_behind, args=(claude_session_id,),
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
