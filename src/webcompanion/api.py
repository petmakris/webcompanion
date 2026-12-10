"""The function-style client every Claude Code skill talks to the daemon through.

`webcompanion.client.Client` is the CLI's own object-style client. This module is
the other face of the same contract: plain functions (`request`, `put_items`,
`create_or_attach`, `wake_to`, ...) and one `DaemonError` hierarchy, so a skill
catches one class and `run_cli` reports one message with one exit code.

A skill reaches the daemon only through this module, run under uv:
`uv run --with 'webcompanion>=1.1'` or a PEP 723 `# /// script` header naming it.
Standard library only, like the rest of the package.

Every failure to talk to the daemon raises a `DaemonError`. Nothing else escapes
`request()` except a bug.

Contract reference: docs/contract.md (version 1).
"""
from __future__ import annotations

import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from webcompanion import CONTRACT
from webcompanion import config as _config

_CONFIG_PATH = Path(os.path.expanduser("~/.claude/webcompanion/config.json"))
TIMEOUT_S = 15

# No proxy, whatever `http_proxy` says: the daemon is on this machine, and the
# write token in the headers is not for a proxy to see.
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

# What every CLI here exits with when the daemon (or its input) refused.
EXIT_FAILURE = 1


class DaemonError(Exception):
    """Any failure to get an answer out of the daemon."""


class DaemonNotConfigured(DaemonError):
    """~/.claude/webcompanion/config.json does not exist."""


class DaemonConfigInvalid(DaemonError):
    """config.json exists but is not JSON, or is not a JSON object."""


class DaemonUnreachable(DaemonError):
    """The config exists but the daemon did not answer (connection/timeout)."""


class ContractMismatch(DaemonError):
    """The daemon returned 426 — client and daemon disagree on the wire contract."""


class SlugMismatch(DaemonError):
    """The daemon gave the session another slug than the one asked for, or the slug names a
    session that is no longer live: the caller and the daemon disagree on which session it is."""


class DaemonHTTPError(DaemonError):
    """The daemon answered with any other 4xx/5xx."""

    def __init__(self, method: str, path: str, status: int, detail: str):
        super().__init__("%s %s -> %d %s" % (method, path, status, detail))
        self.method, self.path, self.status, self.detail = method, path, status, detail


def load_config() -> dict:
    if not _CONFIG_PATH.exists():
        raise DaemonNotConfigured(
            "webcompanion is not configured on this machine "
            f"({_CONFIG_PATH} is missing).\n"
            "  uv tool install webcompanion && webcompanion install-service")
    try:
        cfg = json.loads(_CONFIG_PATH.read_text())
        if not isinstance(cfg, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        raise DaemonConfigInvalid(
            "%s is unreadable (%s).\n"
            "  fix or delete it, then: webcompanion install-service" % (_CONFIG_PATH, e)) from None
    # Read as the daemon reads it, or the two talk past each other: its default for a
    # port that is missing or no number, its bind address, the owner's shared password.
    read = _config.load(_CONFIG_PATH)
    return dict(cfg, port=read.port, bind=read.bind, token=read.token)


def _base_url(cfg: dict) -> str:
    host = cfg.get("bind") or ""
    if host in ("", "0.0.0.0", "::"):
        host = "127.0.0.1"
    elif ":" in host:
        host = "[%s]" % host
    return "http://%s:%d" % (host, int(cfg["port"]))


def _sid(sid: str) -> str:
    return urllib.parse.quote(sid, safe="")


def request(method: str, path: str, body: dict | list | None = None, *,
            cfg: dict | None = None, allow_missing: bool = False,
            timeout: float = TIMEOUT_S):
    """One call to the daemon; the decoded JSON answer ({} when empty).

    `cfg` saves a re-read for a caller that already holds the config.
    `allow_missing` turns a 404 into None, for a READ where "not there yet"
    is the ordinary case. Never pass it on a write: there a 404 means the
    session id is wrong, and swallowing it makes a typo look like success.
    """
    cfg = load_config() if cfg is None else cfg
    url = _base_url(cfg) + path
    data = None
    headers = {"X-WebCompanion-Contract": str(CONTRACT)}
    if cfg.get("token"):
        # Bytes, or a password outside Latin-1 fails before it is sent.
        headers["X-WebCompanion-Token"] = str(cfg["token"]).encode("utf-8")
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _open(req, timeout=timeout) as r:
            raw = r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        if e.code == 404 and allow_missing:
            return None
        try:
            detail = e.read().decode(errors="replace").strip()
        except (OSError, http.client.HTTPException):
            detail = ""  # the status alone still says what happened
        if e.code == 426:
            raise ContractMismatch("contract mismatch: %s" % detail) from None
        raise DaemonHTTPError(method, path, e.code, detail) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        raise DaemonUnreachable(
            "cannot reach the webcompanion daemon on port %s (%s).\n"
            "  webcompanion status   # is the service running?\n"
            "  webcompanion doctor   # full check"
            % (cfg["port"], getattr(e, "reason", e))) from None
    try:
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise DaemonHTTPError(method, path, 200, "answer is not JSON: %.200s" % raw) from None


def run_cli(prog: str, fn, *args, also: tuple = (), **kwargs):
    """Call `fn`, reporting a DaemonError (or one of `also`) as `prog: ...`.

    Returns `(result, 0)`, or `(None, EXIT_FAILURE)` after printing the
    error on stderr: one message, never a traceback, and the same exit code
    from every skill's CLI.
    """
    try:
        return fn(*args, **kwargs), 0
    except (DaemonError,) + tuple(also) as e:
        print("%s: %s" % (prog, e), file=sys.stderr)
        return None, EXIT_FAILURE


def _kind_qs(kind: str) -> str:
    return "?kind=" + urllib.parse.quote(kind)


SID_RE = re.compile(r"^\d{6}-\d{6}-[0-9a-f]{16}$")


def slugify(text: str) -> str:
    """A requested slug as the daemon stores it (registry._slugify): lowercase, every run of other
    characters one '-', no '-' at either end, at most 40 characters."""
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:40].strip("-")


def _rows(answer) -> list:
    return answer if isinstance(answer, list) else (answer or {}).get("sessions", [])


def finish_session(sid: str, kind: str | None = None) -> None:
    """End a session. Pass `kind` when it is known, like every other session route here."""
    # `by: claude`: an end Claude makes itself does not wake Claude (the daemon's `_wake_on_end`).
    request("POST", f"/s/{urllib.parse.quote(sid, safe='')}/api/finish" + (_kind_qs(kind) if kind else ""),
            {"by": "claude"})


def wake_to(sid: str, *, kind: str, claude_session_id: str | None = None) -> dict:
    """Name the Claude session the daemon wakes by a message when a question is queued for `sid`
    (webcompanion's `wake.py`; the whole design is "Waking a session by message" in this repository's `docs/waking-a-session.md`): this session's own id (`CLAUDE_CODE_SESSION_ID`) unless one is given.
    Sent on create and on attach alike, so a session reopened from another conversation wakes that one.

    Returns the daemon's `listener` ({via, member, alive, checked_at}) and adds `note` when this session
    cannot be woken: no session id at all, or a daemon too old for it. Fleet plays no part since 7 December 2026,
    so a `member` the daemon reports is never a reason to act."""
    claude = claude_session_id or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not claude:
        return {"member": None, "alive": None,
                "note": "no CLAUDE_CODE_SESSION_ID here, so nothing can wake this session"}
    try:
        res = request("POST", f"/s/{urllib.parse.quote(sid, safe='')}/api/wake-to" + _kind_qs(kind),
                      {"claude_session_id": claude})
    except DaemonHTTPError as e:
        if e.status != 404 or "no such session" in e.detail:
            raise  # the daemon knows the route; it is the session id that is wrong
        return {"member": None, "alive": None,
                "note": "the daemon is older than wake by message: run `webcompanion install-service`"}
    return dict((res or {}).get("listener") or {})


def create_or_attach(kind: str, cwd: str, *, title: str | None = None,
                     slug: str | None = None, supersede: bool = False) -> dict:
    """Resolve `slug` (a slug, normalised as the daemon does, or a sid) to a live session if given
    and found; otherwise create one. A slug that names an ended session, a session in another
    folder, or that the daemon would store under another name raises SlugMismatch instead of
    quietly creating a second session.

    Attach-before-create, the same order annotate's push uses: a slug is
    unique only within a kind, so resolving it here (rather than trusting the
    slug string onward to the caller) avoids a later ambiguous-slug 409 at the
    worst possible moment (e.g. inside `webcompanion ack`).

    `supersede`, when creating, ends every other live session of this same
    `(kind, cwd)` pair (the daemon's `_supersede_siblings`) — it is scoped
    coarser than a single Claude conversation, so it is never sent on the
    attach-by-slug path, which does not create anything and would have no
    effect there anyway.
    """
    want = slugify(slug) if slug else ""
    if slug:
        try:
            rows = request("GET", "/api/sessions" + "?cwd=%s&kind=%s"
                           % (urllib.parse.quote(cwd), urllib.parse.quote(kind)))
        except (DaemonNotConfigured, DaemonUnreachable):
            rows = []
        rows = _rows(rows)
        named = [r for r in rows if r.get("slug") == want or r.get("sid") == slug]
        live = next((r for r in named if r.get("state", "live") == "live"), None)
        if live is not None:
            return live
        if named:
            raise SlugMismatch("%s session %s in %s was ended (%s): reopen it with "
                               "'webcompanion unfinish --sid %s', or pass another slug"
                               % (kind, named[0].get("slug"), cwd, named[0].get("state"), named[0].get("sid")))
        if SID_RE.match(slug):
            raise SlugMismatch("no %s session with sid %s in %s" % (kind, slug, cwd))
        if not want:
            raise SlugMismatch("slug %r has no letters or digits" % slug)
        try:
            others = all_sessions(kind)
        except DaemonHTTPError:
            others = []
        elsewhere = [r for r in others if r.get("slug") == want]
        if elsewhere:
            r = elsewhere[0]
            raise SlugMismatch("%s session %s is in %s (%s), not in %s: pass that folder, or another slug"
                               % (kind, want, r.get("cwd"), r.get("state", "live"), cwd))
    body: dict = {"kind": kind, "cwd": cwd}
    if title:
        body["title"] = title
    if slug:
        body["slug"] = slug
    if supersede:
        body["supersede"] = True
    row = request("POST", "/api/sessions", body)
    if want and row.get("slug") != want:
        try:
            finish_session(row["sid"], kind)
        except (DaemonError, KeyError):
            pass
        raise SlugMismatch("asked the daemon for %s session %s and got %s: that slug is already taken "
                           "in another folder or by an ended session" % (kind, want, row.get("slug")))
    return row


def list_sessions(cwd: str, kind: str) -> list[dict]:
    """GET /api/sessions?cwd=&kind= -- every session in `kind` at `cwd`.

    A bare JSON array, `_row()`'s shape per entry (`{sid, slug, kind, cwd,
    title, url}`) -- not sorted, not filtered to live/non-terminal sessions.
    A caller that needs "the" session applies its own selection on top of
    this (e.g. `create_or_attach`'s own slug scan just above, which predates
    this function and keeps its own identical query rather than depending on
    it, to avoid a `list`-vs-empty-list `except` mismatch on the exact same
    call two functions rely on differently).
    """
    return request("GET", "/api/sessions" + "?cwd=%s&kind=%s"
                   % (urllib.parse.quote(cwd), urllib.parse.quote(kind)))


def all_sessions(kind: str | None = None) -> list[dict]:
    """GET /api/sessions?scope=all -- every session of `kind` (every kind when None), any cwd,
    in any state. For a lookup by slug, which is unique within a kind and so
    needs no cwd."""
    rows = _rows(request("GET", "/api/sessions?scope=all"))
    return [r for r in rows if kind is None or r.get("kind") == kind]


def put_items(sid: str, items: dict, *, kind: str, replace: bool = False,
              keep: list[str] | None = None) -> dict:
    """PATCH the item set. With `replace`, anchors not in `items` are deleted
    -- except those named in `keep`, which the daemon leaves exactly as
    stored, decided under its own write lock."""
    body: dict = {"items": items, "replace": replace}
    if keep is not None:
        body["keep"] = keep
    return request("PATCH", f"/s/{_sid(sid)}/items" + _kind_qs(kind), body)


def get_items(sid: str, *, kind: str) -> dict:
    return request("GET", f"/s/{_sid(sid)}/items" + _kind_qs(kind))


def get_item(sid: str, anchor: str, *, allow_missing: bool = False,
             timeout: float = TIMEOUT_S) -> dict | None:
    """One item's envelope (`{body, version, ...}`); None for a missing one
    when `allow_missing`."""
    return request("GET", f"/s/{_sid(sid)}/items/{urllib.parse.quote(anchor, safe='')}",
                   allow_missing=allow_missing, timeout=timeout)


def put_item(sid: str, anchor: str, body, *, timeout: float = TIMEOUT_S) -> dict:
    return request("PUT", f"/s/{_sid(sid)}/items/{urllib.parse.quote(anchor, safe='')}",
                   body, timeout=timeout)


def register_assets(sid: str, static_root: str, entry: str, *, kind: str) -> None:
    request("POST", f"/s/{_sid(sid)}/api/assets" + _kind_qs(kind),
            {"static_root": static_root, "entry": entry})


def get_threads(sid: str, *, kind: str) -> dict:
    return request("GET", f"/s/{_sid(sid)}/threads" + _kind_qs(kind))


def append_thread(sid: str, anchor: str, text: str, *, kind: str, role: str = "agent",
                  source_event_id: str | None = None, title: str | None = None,
                  anchor_text: str | None = None) -> dict:
    body: dict = {"text": text, "role": role}
    if source_event_id is not None:
        body["source_event_id"] = source_event_id
    if title is not None:
        body["title"] = title
    if anchor_text is not None:
        body["anchor_text"] = anchor_text
    return request("POST", f"/s/{_sid(sid)}/threads/{urllib.parse.quote(anchor, safe='')}"
                   + _kind_qs(kind), body)


def delete_thread(sid: str, anchor: str, *, kind: str) -> bool:
    res = request("POST", f"/s/{_sid(sid)}/api/threads/delete" + _kind_qs(kind), {"anchor": anchor})
    return bool(res.get("deleted"))


def submit_event(sid: str, anchor: str, text: str, *, kind: str,
                 images: list[str] | None = None) -> str:
    body: dict = {"anchor": anchor, "text": text}
    if images:
        body["images"] = images
    res = request("POST", f"/s/{_sid(sid)}/api/submit" + _kind_qs(kind), body)
    return res["event_id"]


def register_mount(sid: str, name: str, root: str, *, kind: str) -> dict:
    """Serve `root` (a directory inside the session's cwd) at the page-relative `mounts/<name>/`."""
    return request("POST", f"/s/{_sid(sid)}/api/mounts" + _kind_qs(kind), {"name": name, "root": root})


def delete_item(sid: str, anchor: str, *, kind: str) -> None:
    request("DELETE", f"/s/{_sid(sid)}/items/{urllib.parse.quote(anchor, safe='')}" + _kind_qs(kind))
