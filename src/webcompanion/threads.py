"""Per-anchor append-only thread persistence for interactive-review.

Each thread lives in <state_dir>/threads/<encoded_anchor>.json with shape:
    {
      "anchor": "<path>:<side>:<line>",
      "version": <int>,
      "messages": [{role, ts, text, ...}, ...]
    }

Threads are append-only; dedup is by source_event_id stored in each message.

Concurrency: thread files are written via webcompanion.atomic.write_text_atomic
(unique temp name + os.replace), and every read-modify-write is serialized by an
exclusive flock on a per-anchor sidecar lock file so concurrent writers (the
server worker handling /api/submit and the in-session agent appending its reply)
cannot lose each other's messages.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
from pathlib import Path

from webcompanion.atomic import write_text_atomic
from webcompanion.items import encode_anchor, valid_anchor as _items_valid_anchor

GENERAL_ANCHOR = "__general__"


def valid_anchor(anchor: str) -> bool:
    """Any anchor a client can address an item by.

    This used to enforce interactive-review's `path:L|R:line` grammar, which
    is meaningless to a client whose anchors are slide ids or graph nodes.
    The daemon's only requirement is that the anchor cannot walk out of the
    threads directory once encoded.
    """
    return anchor == GENERAL_ANCHOR or _items_valid_anchor(anchor)


def _path_for(threads_dir: Path, anchor: str) -> Path:
    return Path(threads_dir) / f"{encode_anchor(anchor)}.json"


@contextlib.contextmanager
def _anchor_lock(threads_dir: Path, anchor: str):
    # Lock files live in a sibling `.locks/` dir, never inside threads_dir, so
    # consumers that iterate threads_dir see only thread `.json` files.
    locks_dir = Path(threads_dir).parent / ".locks"
    locks_dir.mkdir(parents=True, exist_ok=True)
    lock_path = locks_dir / f"{encode_anchor(anchor)}.lock"
    fd = lock_path.open("w")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        fd.close()


def _parsed(path: Path) -> dict | None:
    """The thread in a file, or None when the file does not hold one. OSError
    is the caller's: a file that cannot be read now is not an empty thread."""
    try:
        t = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(t, dict) or not isinstance(t.get("anchor"), str):
        return None
    messages, version = t.get("messages"), t.get("version", 0)
    if not isinstance(messages, list) or not all(isinstance(m, dict) for m in messages):
        return None
    if not isinstance(version, int):
        return None
    return t


def _empty(anchor: str) -> dict:
    return {"anchor": anchor, "version": 0, "messages": []}


def load(threads_dir: Path, anchor: str) -> dict:
    try:
        return _parsed(_path_for(threads_dir, anchor)) or _empty(anchor)
    except OSError:
        return _empty(anchor)


def _load_to_change(threads_dir: Path, anchor: str) -> dict:
    """The thread about to be written back; the caller holds its lock.

    `load` answers "no messages" for any failure, and saving that answer
    would wipe the conversation. Here a file that cannot be read raises, and
    one that holds no thread is moved aside before a new one takes its place.
    """
    p = _path_for(threads_dir, anchor)
    try:
        t = _parsed(p)
    except FileNotFoundError:
        return _empty(anchor)
    if t is None:
        os.replace(p, p.with_name(f"{p.name}.unreadable"))
        return _empty(anchor)
    return t


def _floor_path(threads_dir: Path, anchor: str) -> Path:
    """Where the version of a deleted thread is kept, beside the lock files."""
    threads_dir = Path(threads_dir)
    return (threads_dir.parent / ".locks"
            / f"{threads_dir.name}--{encode_anchor(anchor)}.version")


def _floor(threads_dir: Path, anchor: str) -> int:
    """The last version a deleted thread on this anchor had, or 0. A new
    thread goes on from it: starting at 1 again gives new comments a number
    a page has already seen, and the page never fetches them."""
    try:
        return int(_floor_path(threads_dir, anchor).read_text())
    except (OSError, ValueError):
        return 0


def save_atomic(threads_dir: Path, thread: dict) -> None:
    write_text_atomic(_path_for(threads_dir, thread["anchor"]), json.dumps(thread, indent=2))


def append_message(threads_dir: Path, anchor: str, msg: dict, title: str | None = None) -> bool:
    """Append a message; dedup by source_event_id.  Returns True if appended.

    If `title` is a non-empty string, set the thread's top-level `title`
    (last-write-wins) — the agent's short headline shown in the IDE panel.
    """
    with _anchor_lock(threads_dir, anchor):
        t = _load_to_change(threads_dir, anchor)
        seid = msg.get("source_event_id")
        if seid is not None:
            for existing in t["messages"]:
                if existing.get("source_event_id") == seid:
                    return False
        t["messages"].append(msg)
        t["version"] = max(t.get("version", 0), _floor(threads_dir, anchor)) + 1
        if title:
            t["title"] = title
        save_atomic(threads_dir, t)
        return True


def set_anchor_text_if_absent(threads_dir: Path, anchor: str, text: str) -> None:
    """Record the anchored line's text once, on first creation (first-write-wins).

    No-op if the thread already has a non-empty anchor_text, or if `text` is
    empty. Used to re-locate a drifted annotation later, client-side.
    """
    if not text:
        return
    with _anchor_lock(threads_dir, anchor):
        t = _load_to_change(threads_dir, anchor)
        if t.get("anchor_text"):
            return
        t["anchor_text"] = text
        save_atomic(threads_dir, t)


def delete(threads_dir: Path, anchor: str) -> bool:
    """Remove the thread file for `anchor`.  Returns True if a file was removed."""
    with _anchor_lock(threads_dir, anchor):
        version = max(load(threads_dir, anchor)["version"], _floor(threads_dir, anchor))
        try:
            _path_for(threads_dir, anchor).unlink()
        except FileNotFoundError:
            return False
        if version:
            write_text_atomic(_floor_path(threads_dir, anchor), str(version))
        return True


def list_versions(threads_dir: Path) -> dict[str, int]:
    return {anchor: t.get("version", 0) for anchor, t in snapshot(threads_dir).items()}


def snapshot(threads_dir: Path) -> dict[str, dict]:
    """Every thread in this session, keyed by anchor.

    Mirrors `items.snapshot`: one call gets a client everything it needs to
    render, instead of one request per anchor. A file that will not parse is
    skipped rather than failing the whole snapshot -- one corrupt thread
    must not hide the other ninety-four.
    """
    threads_dir = Path(threads_dir)
    if not threads_dir.is_dir():
        return {}
    out: dict[str, dict] = {}
    for p in sorted(threads_dir.iterdir()):
        if p.suffix != ".json":
            continue
        try:
            t = _parsed(p)
        except OSError:
            continue
        if t is not None:
            out[t["anchor"]] = t
    return out
