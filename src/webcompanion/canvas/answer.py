"""Answering a canvas: the Claude Code session a person attached reads what they Send and replies in its threads.

Any canvas built with a `session` (`webcompanion-canvas build`) can be answered this way; a journey canvas is one
case, with its own keys and Re-run on top (`webcompanion.journey.cli`). The canvas is a notepad: the person pins
comments, then presses Send, which marks every comment not sent yet with one send time (`sentAt`) and posts one
`comments` event. A batch is the comments sent at the same time and still waiting for Claude: it lives in the
comments, so it waits as long as it takes, the event is only a doorbell, and nothing is lost when nobody listens.
Only a session the person started answers: `attach`, then `watch`. Nothing here wakes a session or builds anything.

Every build records its canvas here (`remember`): ~/.local/state/webcompanion/canvases/<slug>/canvas.json, with
its session's kind, its folder, its comments id and the command that attaches a session. The attached session is
`owner.json` beside it. `WEBCOMPANION_CANVAS_STATE` moves the folder.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

from webcompanion import atomic
from webcompanion import api as wc
from webcompanion.canvas import store

LISTENING_S = 90  # a watcher heartbeat younger than this is someone listening
SESSION_ID = re.compile(r"^[0-9a-f-]{36}$")
SLUG_OK = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
WC_STATE = Path.home() / ".claude" / "webcompanion"


class Refused(Exception):
    """A command that cannot go on; its message is for the person."""


def state_root() -> Path:
    return Path(os.environ.get("WEBCOMPANION_CANVAS_STATE") or Path.home() / ".local" / "state" / "webcompanion" / "canvases")


def now_iso() -> str:
    return store.now_iso()


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def write_json(p: Path, data) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_text_atomic(p, json.dumps(data, indent=2) + "\n", mode=0o644)


def default_attach(kind: str, slug: str) -> str:
    """What a person types to attach a session: a journey's own skill, else the canvas skill."""
    return f"/journey {slug}" if kind == "journey" else f"/canvas attach {slug}"


# ── the canvases this machine built ────────────────────────────────────────

def remember(kind: str, slug: str, folder: str, canvas_id: str | None, attach: str, title: str = "") -> dict:
    """Record a built canvas, so `list` finds it and a session can answer it by its slug."""
    if not SLUG_OK.match(slug or ""):
        raise Refused(f"not a canvas slug: {slug!r}")
    p = state_root() / slug / "canvas.json"
    old = read_json(p, {})
    rec = {"kind": kind, "slug": slug, "folder": folder, "canvas": canvas_id, "attach": attach, "title": title,
           "at": now_iso(), "since": old.get("since") or now_iso()}
    write_json(p, rec)
    return rec


def record(slug: str) -> dict:
    return read_json(state_root() / slug / "canvas.json", {}) if SLUG_OK.match(slug or "") else {}


def need(slug: str) -> dict:
    rec = record(slug)
    if not rec:
        known = ", ".join(slugs()) or "none yet"
        raise Refused(f"no canvas {slug!r} was built on this machine with a session (known: {known})")
    return rec


def slugs() -> list[str]:
    root = state_root()
    return sorted(p.parent.name for p in root.glob("*/canvas.json")) if root.is_dir() else []


# ── a canvas's webcompanion session ────────────────────────────────────────

def find_session(kind: str, slug: str) -> dict | None:
    rows = [r for r in wc.all_sessions(kind) if r.get("slug") == slug]
    return next((r for r in rows if r.get("state", "live") == "live"), rows[0] if rows else None)


def sid_of(slug: str) -> str:
    rec = need(slug)
    row = find_session(rec["kind"], slug)
    if row is None:
        raise Refused(f"{slug} has no webcompanion session: build the canvas again")
    if row.get("state", "live") != "live":
        wc.request("POST", f"/s/{row['sid']}/api/unfinish")
    return row["sid"]


def session_dirs(sid: str) -> dict:
    d = read_json(WC_STATE / "sessions.json", {}).get(sid)
    if not d:
        raise Refused(f"webcompanion's registry has no session {sid}")
    return d


def heartbeat_age(dirs: dict) -> float | None:
    """Seconds since the session's watcher last beat; None when no watcher runs."""
    st = Path(dirs["state_dir"])
    try:
        beat = int((st / "watcher_heartbeat").read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        if (st / "watcher_stopped").stat().st_mtime >= beat:
            return None
    except OSError:
        pass
    return max(0.0, time.time() - beat)


def pending_events(dirs: dict) -> list[tuple[str, dict]]:
    """Events in the queue that no one has acked, oldest first."""
    ev, done = Path(dirs["events_dir"]), Path(dirs["consumed_dir"])
    return [(p.stem, read_json(p, {})) for p in (sorted(ev.glob("*.json")) if ev.is_dir() else [])
            if not (done / f"{p.stem}.ack").exists()]


def event_body(rec: dict) -> dict:
    """The canvas's envelope inside an event record's `text`."""
    try:
        body = json.loads(rec.get("text") or "")
    except ValueError:
        return {"type": "text", "text": rec.get("text") or ""}
    return body if isinstance(body, dict) else {"type": "text", "text": rec.get("text")}


def find_event(dirs: dict, event_id: str) -> dict:
    if "/" in event_id or event_id in ("", ".", ".."):
        raise Refused(f"not an event id: {event_id!r}")
    for d in (dirs["events_dir"], dirs["consumed_dir"]):
        p = Path(d) / f"{event_id}.json"
        if p.exists():
            return {"event_id": event_id, "acked": (Path(dirs["consumed_dir"]) / f"{event_id}.ack").exists(),
                    **event_body(read_json(p, {}))}
    raise Refused(f"no event {event_id}")


def ack_event(dirs: dict, event_id: str) -> dict:
    """The event is read. With no watcher running, nothing else moves it out of the queue, so it is moved here."""
    if "/" in event_id or event_id in ("", ".", ".."):
        raise Refused(f"not an event id: {event_id!r}")
    done = Path(dirs["consumed_dir"])
    done.mkdir(parents=True, exist_ok=True)
    (done / f"{event_id}.ack").touch()
    archived = False
    age = heartbeat_age(dirs)
    src = Path(dirs["events_dir"]) / f"{event_id}.json"
    if (age is None or age >= LISTENING_S) and src.exists():
        try:
            os.replace(src, done / f"{event_id}.json")
            (done / f"{event_id}.attempts").unlink(missing_ok=True)
            archived = True
        except OSError:
            pass
    return {"acked": event_id, "archived": archived}


# ── the attached Claude session ────────────────────────────────────────────

def owner(state: Path) -> dict:
    return read_json(state / "owner.json", {})


def claude_session(state: Path) -> str | None:
    """The attached session's id: owner.json's, else the older one-line `claude-session` file."""
    v = owner(state).get("session")
    if not v:
        try:
            v = (state / "claude-session").read_text().strip()
        except OSError:
            return None
    return v if SESSION_ID.match(v or "") else None


def attach_owner(state: Path, session_id: str, machine: str, cwd: str) -> dict:
    """Make `session_id` (a Claude Code session the person started) the one that answers. Returns the session it
    replaces, whose watch ends by itself."""
    if not SESSION_ID.match(session_id or ""):
        raise Refused(f"not a Claude session id: {session_id!r} (run this inside a Claude Code session)")
    before = claude_session(state)
    prev = owner(state)
    history = prev.get("history", [])[-9:]
    if before and before != session_id:
        history.append({"session": before, "until": now_iso()})
    state.mkdir(parents=True, exist_ok=True)
    atomic.write_text_atomic(state / "claude-session", session_id + "\n", mode=0o644)
    write_json(state / "owner.json", {"session": session_id, "machine": machine, "cwd": cwd, "since": now_iso(),
                                      "history": history})
    return {"previous": before if before != session_id else None}


def claude_state(state: Path, dirs: dict, attach_cmd: str) -> dict:
    """Attached (a watcher of the attached session beats) or not; the page reads the heartbeat itself too."""
    o = owner(state)
    age = heartbeat_age(dirs)
    if age is not None and age < LISTENING_S and o.get("session"):
        where = o.get("machine") or "?"
        return {"state": "attached", "label": f"attached · session {o['session'][:8]} on {where}",
                "session": o["session"][:8], "machine": where, "since": o.get("since"), "attach": attach_cmd}
    return {"state": "detached", "label": f"no session attached · Send keeps the comments until one runs {attach_cmd}",
            "attach": attach_cmd}


def publish_state(sid: str, state: Path, dirs: dict, attach_cmd: str, force: bool = False) -> dict:
    """claude/status on the canvas, written only when it changes."""
    st = claude_state(state, dirs, attach_cmd)
    key = json.dumps(st, sort_keys=True)
    marker = state / "status.last"
    try:
        same = marker.read_text() == key
    except OSError:
        same = False
    if force or not same:
        wc.put_item(sid, "claude/status", {**st, "at": now_iso()})
        state.mkdir(parents=True, exist_ok=True)
        marker.write_text(key)
    return st


class _Stop(Exception):
    pass


def stop_on_signals() -> None:
    """SIGTERM (TaskStop) and SIGHUP (a closed ssh link) end a watch through its `finally`, so the canvas says at once
    that nobody is attached."""
    def stop(_signum, _frame):
        raise _Stop()
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)


def watch_session(sid: str, kind: str, state: Path, session_id: str, attach_cmd: str, superseded: str,
                  dirs_of=None) -> int:
    """`webcompanion watch` for the session, its lines passed through, ended with `<superseded> by=<id>` once another
    Claude session attaches. The canvas's Claude pill follows it."""
    dirs_of = dirs_of or (lambda s: session_dirs(s))  # looked up at call time, not when this was defined
    stop_on_signals()
    wcbin = shutil.which("webcompanion") or str(Path.home() / ".local" / "bin" / "webcompanion")
    child = subprocess.Popen([wcbin, "watch", "--kind", kind, "--sid", sid], stdout=sys.stdout)
    try:
        while child.poll() is None:
            try:
                publish_state(sid, state, dirs_of(sid), attach_cmd)
            except (Refused, wc.DaemonError, OSError):
                pass
            now_owner = claude_session(state)
            if session_id and now_owner and now_owner != session_id:
                child.terminate()
                child.wait(10)
                print(f"{superseded} by={now_owner}", flush=True)
                return 0
            time.sleep(2)
        return child.returncode or 0
    except _Stop:
        return 0
    finally:
        if child.poll() is None:
            child.terminate()
        try:
            (Path(dirs_of(sid)["state_dir"]) / "watcher_stopped").touch()
            publish_state(sid, state, dirs_of(sid), attach_cmd)
        except (Refused, wc.DaemonError, OSError):
            pass


# ── comments and batches ───────────────────────────────────────────────────

def sent_waiting(c: dict) -> bool:
    """Sent with Send and still waiting for Claude: nothing written on it since it was sent."""
    return store.waiting(c) and bool(c.get("sentAt")) and c["sentAt"] >= c.get("askedAt", "")


def batches_of(comments) -> list[dict]:
    """The batches waiting for Claude, oldest first: the comments sent at the same time ({sentAt, comments})."""
    by: dict[str, list[dict]] = {}
    for c in comments:
        if sent_waiting(c):
            by.setdefault(c["sentAt"], []).append(c)
    return [{"sentAt": t, "comments": sorted(cs, key=lambda c: c["number"])} for t, cs in sorted(by.items())]


def comments_in(threads: dict, canvas_id: str | None) -> dict[str, dict]:
    """The canvas's comments by id; a session's threads may hold another canvas's ops, which are left out."""
    st, _ = store.fold(threads)
    return {c["id"]: c for c in st["comments"] if canvas_id is None or c["app"] == canvas_id}


def post_reply(sid: str, c: dict, text: str, event_id: str = "") -> dict:
    """Claude's answer in the comment's thread. The same answer to the same comment for the same event is one reply."""
    text = (text or "").strip()
    if not text:
        raise Refused("the reply is empty")
    key = f"{event_id or 'none'}:{c['id']}:{hashlib.sha1(text.encode()).hexdigest()[:8]}"
    rid = "r" + hashlib.sha1(key.encode()).hexdigest()[:14]
    op = {"kind": "reply", "id": c["id"], "at": now_iso(), "uid": rid, "reply": {"id": rid, "text": text, "by": "claude"}}
    anchor = c["board"] if isinstance(c["board"], str) else f"board-{c['board']}"
    res = wc.request("POST", f"/s/{sid}/threads/{urllib.parse.quote(anchor, safe='')}",
                     {"text": text, "role": "agent", "op": op, "source_event_id": key})
    return {"appended": res.get("appended"), "comment": c["number"], "board": c["board"]}


def link(slug: str) -> str:
    from webcompanion.canvas.canvas import public_url
    return public_url(slug)


def board_files(folder: Path, board) -> list[str]:
    """The image files of a board, from the built canvas's data (its shots' files under the folder)."""
    data = page_data(folder)
    for g in data.get("groups") or []:
        for b in g.get("boards") or []:
            if str(b.get("id", b.get("number"))) == str(board):
                return [str(folder / s["file"]) for s in b.get("shots") or [] if s.get("file") and (folder / s["file"]).exists()]
    return []


def page_data(folder: Path) -> dict:
    """The boards a build wrote beside its page (`canvas-boards.json`): groups, boards and their shots' files."""
    return read_json(folder / "canvas-boards.json", {})


def describe(slug: str, folder: Path, c: dict) -> dict:
    return {
        "id": c["id"], "number": c["number"], "board": c["board"], "boardTitle": c.get("boardTitle"),
        "group": c.get("chapter"), "shot": c["shot"], "point": [c["fx"], c["fy"]], "status": c["status"],
        "text": c["text"], "createdAt": c["createdAt"], "sentAt": c.get("sentAt"),
        "replies": [{"by": r.get("by", "user"), "text": r["text"], "at": r["createdAt"]} for r in c["replies"]],
        "waiting": store.waiting(c), "images": board_files(folder, c["board"]),
        "link": f"{link(slug)}#board-{c['board']}",
    }


# ── one canvas, by its slug ────────────────────────────────────────────────

def _state(slug: str) -> Path:
    return state_root() / slug


def _comments(slug: str, sid: str) -> dict[str, dict]:
    rec = need(slug)
    return comments_in(wc.get_threads(sid, kind=rec["kind"]), rec.get("canvas"))


def attach(slug: str, session_id: str, machine: str, cwd: str) -> dict:
    rec = need(slug)
    sid = sid_of(slug)
    res = attach_owner(_state(slug), session_id, machine, cwd)
    return {**res, "slug": slug, "sid": sid, "attached": session_id, "machine": machine, "link": link(slug),
            "watch": f"webcompanion-canvas watch {slug}", "attach": rec["attach"]}


def watch(slug: str, session_id: str) -> int:
    rec = need(slug)
    return watch_session(sid_of(slug), rec["kind"], _state(slug), session_id, rec["attach"],
                         f"CANVAS_SUPERSEDED slug={slug}")


def pending(slug: str) -> dict:
    rec = need(slug)
    sid = sid_of(slug)
    dirs = session_dirs(sid)
    folder = Path(rec["folder"])
    comments = list(_comments(slug, sid).values())
    return {"slug": slug, "sid": sid, "link": link(slug), "attached": owner(_state(slug)).get("session"),
            "events": [{"event_id": eid, **event_body(r)} for eid, r in pending_events(dirs)],
            "batches": [{"sentAt": b["sentAt"], "count": len(b["comments"]),
                         "comments": [describe(slug, folder, c) for c in b["comments"]]} for b in batches_of(comments)],
            "not_sent": sorted(c["number"] for c in comments if store.waiting(c) and not sent_waiting(c))}


def comment(slug: str, comment_id: str) -> dict:
    rec = need(slug)
    sid = sid_of(slug)
    c = _comments(slug, sid).get(comment_id)
    if c is None:
        raise Refused(f"no comment {comment_id} on {slug}")
    return describe(slug, Path(rec["folder"]), c)


def reply(slug: str, comment_id: str, text: str, event_id: str = "") -> dict:
    sid = sid_of(slug)
    c = _comments(slug, sid).get(comment_id)
    if c is None:
        raise Refused(f"no comment {comment_id} on {slug}")
    return post_reply(sid, c, text, event_id)


def event(slug: str, event_id: str) -> dict:
    return find_event(session_dirs(sid_of(slug)), event_id)


def ack(slug: str, event_id: str) -> dict:
    return ack_event(session_dirs(sid_of(slug)), event_id)


def status(slug: str) -> dict:
    rec = need(slug)
    sid = sid_of(slug)
    dirs = session_dirs(sid)
    st = publish_state(sid, _state(slug), dirs, rec["attach"], force=True)
    return {**st, "slug": slug, "owner": owner(_state(slug)), "watcher_age_s": heartbeat_age(dirs),
            "events_waiting": len(pending_events(dirs)), "link": link(slug)}


def listing() -> list[dict]:
    rows = []
    for slug in slugs():
        rec = record(slug)
        state = _state(slug)
        row = {"slug": slug, "kind": rec.get("kind"), "title": rec.get("title"), "folder": rec.get("folder"),
               "attached": claude_session(state), "machine": owner(state).get("machine"), "attach": rec.get("attach")}
        try:
            sid = sid_of(slug)
            dirs = session_dirs(sid)
            comments = list(_comments(slug, sid).values())
            row.update({"link": link(slug), "listening": (heartbeat_age(dirs) or LISTENING_S) < LISTENING_S,
                        "batches": len(batches_of(comments))})
        except (Refused, wc.DaemonError, OSError) as e:
            row["error"] = str(e)
        rows.append(row)
    return rows
