"""The daemon: one threaded HTTP server on loopback, running until stopped.

Deliberately absent, and each absence is load-bearing:

  * No idle shutdown. The five servers this replaces exited after 24 hours
    idle, which under a supervisor becomes a daily restart that drops every
    open SSE stream and every IntelliJ client — and the runtime has no
    reconnect logic.
  * No source fingerprinting and no self-restart. A running daemon cannot
    notice that its own package was upgraded underneath it, so it does not
    pretend to; /health reports its version and the CLI compares.
  * No environment reads. See config.py.
  * No file watching.
"""
from __future__ import annotations

import json
import mimetypes
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
from html import escape as _html_escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import as_file, files
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from webcompanion import CONTRACT, __version__
from webcompanion import anchors, build, cleanup, events, gate, hosts, items, paths, speech, stream, threads, uploads, wake
from webcompanion.atomic import write_text_atomic
from webcompanion.config import Config
from webcompanion.registry import Registry

BANNER = f"webcompanion v{__version__}"

# Resolved once, at import: hashing the package on every /health would put
# a directory walk on the one route every client polls.
_BUILD_ID = build.build_id()

# Path patterns for the sid-scoped routes. Kept at module scope, next to the
# dispatch that uses them, rather than folded into a computed dispatch dict —
# the audit that ships with glasshouse greps for a literal
# `_require_owner()` call sitting directly inside each mutating route's
# handler, so the routing stays a flat if/elif chain rather than a table of
# functions.
_SID_POLL_RE = re.compile(r"^/s/([^/]+)/poll$")
_SID_STREAM_RE = re.compile(r"^/s/([^/]+)/stream$")
_SID_FINISH_RE = re.compile(r"^/s/([^/]+)/api/finish$")
_SID_CANCEL_RE = re.compile(r"^/s/([^/]+)/api/cancel$")
_SID_UNFINISH_RE = re.compile(r"^/s/([^/]+)/api/unfinish$")
_SID_WAKE_TO_RE = re.compile(r"^/s/([^/]+)/api/wake-to$")
_SID_ITEMS_RE = re.compile(r"^/s/([^/]+)/items$")
_SID_ITEM_RE = re.compile(r"^/s/([^/]+)/items/(.+)$")
_SID_ASSETS_REGISTER_RE = re.compile(r"^/s/([^/]+)/api/assets$")
_SID_ASSET_RE = re.compile(r"^/s/([^/]+)/assets/(.+)$")
_SID_MOUNTS_REGISTER_RE = re.compile(r"^/s/([^/]+)/api/mounts$")
_SID_MOUNT_RE = re.compile(r"^/s/([^/]+)/mounts/([^/]+)/(.+)$")
_MOUNT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_MOUNTS_MARKER = "mounts.json"
_SID_UPLOAD_RE = re.compile(r"^/s/([^/]+)/api/upload$")
_SID_SUBMIT_RE = re.compile(r"^/s/([^/]+)/api/submit$")
_SID_THREADS_RE = re.compile(r"^/s/([^/]+)/threads$")
_SID_THREAD_RE = re.compile(r"^/s/([^/]+)/threads/(.+)$")
_SID_THREAD_DELETE_RE = re.compile(r"^/s/([^/]+)/api/threads/delete$")
_SID_ROOT_RE = re.compile(r"^/s/([^/]+)/$")
_SID_MANIFEST_RE = re.compile(r"^/s/([^/]+)/manifest\.webmanifest$")

# finished/cancelled are FILES in state_dir, not server memory: the daemon
# restarts on every package upgrade, and Task 15's watcher (and Task 12's
# stream.serve is_terminal check) run as a SEPARATE process that polls the
# filesystem, not this process's memory. A dict here would resurrect every
# finished session on restart and would be invisible to that watcher.
_FINISHED_MARKER = "finished"
_CANCELLED_MARKER = "cancelled"

# The durable record of a startup sweep that failed or was refused. `doctor`
# reads this exact filename.
SWEEP_MARKER = "startup_sweep_failed.json"

# The idle-expiry sweep's own poll interval -- deliberately much coarser than
# `cfg.idle_expiry_hours` (default 12h): this is a background hygiene pass,
# not a latency-sensitive one, so checking every 30 minutes is more than
# enough resolution against a threshold measured in hours. A constructor
# parameter (below), not a Config field: docs/2026-09-02-session-lifecycle-
# design.md leaves the interval to the implementation, not the user, and a
# fixed default here is what lets tests pass a near-zero interval instead.
DEFAULT_SWEEP_INTERVAL_SECONDS = 30 * 60


# A JSON body larger than this is refused (413) rather than read into memory.
# Far above any real push: one item is at most 2 MB.
MAX_JSON_BYTES = 64 * 1024 * 1024

# How long a connection may be silent in the middle of a read or a write. A
# phone that loses its network sends no FIN, so without a limit its idle
# keep-alive connection holds a thread and a file descriptor for good.
CONNECTION_TIMEOUT_SECONDS = 300

# What is read, and for how long, of a body no route wanted. Past either limit
# the connection is closed instead of being used again.
DRAIN_MAX_BYTES = 16 * 1024 * 1024
DRAIN_TIMEOUT_SECONDS = 2


class _BodyReader:
    """One request's body: never reads past it, and knows what is left of it.

    The connection is keep-alive, so a byte of the body left unread is parsed
    as the next request. A refused cross-site POST could carry a whole second
    request in its body, one with no Origin header, and have it run as the
    owner's."""

    def __init__(self, raw, length: int):
        self._raw = raw
        self.left = length

    def read(self, size: int = -1) -> bytes:
        want = self.left if size is None or size < 0 else min(size, self.left)
        data = self._raw.read(want)
        self.left -= len(data)
        return data

    def drain(self) -> None:
        budget = DRAIN_MAX_BYTES
        while self.left > 0 and budget > 0:
            data = self._raw.read1(min(65536, self.left, budget))
            if not data:
                return
            self.left -= len(data)
            budget -= len(data)


def _refuse_constant(name: str):
    raise ValueError(f"{name} is not valid JSON")


def _is_file(path: Path) -> bool:
    """`path.is_file()`, where a name too long or a folder that may not be
    entered is "no" and not an exception (older Pythons raise)."""
    try:
        return path.is_file()
    except OSError:
        return False


def _mark(state_dir: Path, name: str) -> None:
    write_text_atomic(Path(state_dir) / name, "")


def _is_marked(state_dir: Path, name: str) -> bool:
    return (Path(state_dir) / name).exists()


def _is_terminal(state_dir: Path) -> bool:
    """Finished or cancelled — either one ends a stream. Reads the same
    files a separate watcher process polls; there is no daemon-memory
    shortcut, because a restart must see the same answer the watcher does.

    A workspace that is GONE is terminal too. `forget` deletes the directory
    these markers live in, and a stream still open on that session would
    otherwise keep polling a vanished path for as long as the tab stayed open,
    never reaching the `session-ended` frame that tells the page to stop."""
    if not Path(state_dir).exists():
        return True
    return _is_marked(state_dir, _FINISHED_MARKER) or _is_marked(state_dir, _CANCELLED_MARKER)


# `webcompanion watch` writes this by atomic rename on every poll. It is a
# FILE for the same reason finished/cancelled are: the watcher is a separate
# OS process, so the daemon cannot see its memory and a dict here would
# report None forever -- which is exactly what /poll did.
_HEARTBEAT_FILE = "watcher_heartbeat"


def _watcher_seen_at(state_dir: Path) -> int | None:
    """The unix time of the watcher's last heartbeat, or None if no watcher
    has ever beaten for this session. Never raises: a half-written or
    hand-edited file reads as "no watcher", not as a 500 from /poll."""
    try:
        return int((Path(state_dir) / _HEARTBEAT_FILE).read_text().strip())
    except (OSError, ValueError):  # ValueError: not a number, or not UTF-8
        return None


# `webcompanion watch` writes this when it is stopped (see watch.py
# STOPPED_FILE). Reported next to the heartbeat rather than by deleting it:
# the IDE plugin reads a missing heartbeat as "just armed".
_STOPPED_FILE = "watcher_stopped"


def _watcher_stopped_at(state_dir: Path) -> int | None:
    """When the last watcher was stopped, or None while one is watching or
    none ever stopped. A marker older than the heartbeat belongs to an
    earlier watcher that a newer one has replaced, so it is not reported."""
    try:
        stopped = int((Path(state_dir) / _STOPPED_FILE).read_text().strip())
    except (OSError, ValueError):
        return None
    seen = _watcher_seen_at(state_dir)
    if seen is not None and seen > stopped:
        return None
    return stopped


# Registered renderer roots are a FILE in the session's workspace, not
# daemon memory -- the same fix Task 10 applied to finished/cancelled, for
# the same reason. This daemon restarts on every package upgrade; a dict
# here would 404 every open browser tab's stylesheet and script right after
# an upgrade, with no visible cause. No in-memory cache is kept alongside
# it either: a cache and the disk state can disagree after a restart, and
# the cache would silently win.
_ASSETS_MARKER = "assets.json"


def _static_file(name: str):
    """Context manager yielding a real filesystem Path for a packaged static
    asset (core.js, shell.html). importlib.resources.as_file works whether
    the package is an installed wheel or the zipapp the service ships as in
    Task 16 -- Path(__file__).parent does not survive the latter."""
    # Chained, not joinpath("static", name). Multi-argument joinpath arrived
    # in 3.12 for zipfile.Path, and the installed service is a zipapp — so
    # files() hands back a zipfile.Path, whose 3.9 version takes exactly one
    # segment. The multi-argument form works in every test (a source checkout
    # gives a pathlib.Path) and fails only once installed, on the 3.9 the
    # launchd job actually runs. Chaining is correct on every version of both.
    return as_file(files("webcompanion").joinpath("static").joinpath(name))


ICON_TAGS = (b'<link rel="icon" type="image/png" sizes="192x192" href="/_wc/icon.png">'
             b'<link rel="apple-touch-icon" href="/_wc/icon.png">')


def with_icon(html: bytes) -> bytes:
    """A renderer's HTML page with the daemon's PNG icon linked before </head>, unless it links it already. A
    renderer's page (the journey canvas) is the page a home-screen link to a session lands on, and Chrome on
    Android makes the link's icon only from a PNG."""
    if b"/_wc/icon.png" in html or b"</head>" not in html:
        return html
    return html.replace(b"</head>", ICON_TAGS + b"</head>", 1)


def _write_asset_root(base: Path, static_root: str, entry: str | None) -> None:
    write_text_atomic(Path(base) / _ASSETS_MARKER,
                       json.dumps({"static_root": static_root, "entry": entry}))


def _read_asset_root(base: Path) -> dict | None:
    """The registered {static_root, entry} for this session, or None.

    Re-validates static_root is still an existing directory on every call --
    a persisted value can point at a directory since deleted or replaced,
    and a stale registration must read as "nothing registered", never raise
    inside the request handler.
    """
    try:
        raw = json.loads((Path(base) / _ASSETS_MARKER).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    static_root = raw.get("static_root")
    if not isinstance(static_root, str) or not Path(static_root).is_dir():
        return None
    entry = raw.get("entry")
    return {"root": static_root, "entry": entry if isinstance(entry, str) else None}


def _read_mounts(base: Path) -> dict:
    """{name: root} for this session; {} when none are registered or the file is unreadable."""
    try:
        raw = json.loads((Path(base) / _MOUNTS_MARKER).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}


def _write_mounts(base: Path, mounts: dict) -> None:
    write_text_atomic(Path(base) / _MOUNTS_MARKER, json.dumps(mounts, sort_keys=True))


def _editor_command(target: Path, line: int | None) -> list[str]:
    """Ported from skills/_shared/web_companion/server.py:897 unchanged: an
    IDE launcher wins when present (and takes a line number), otherwise the
    platform's generic file opener."""
    launcher = shutil.which("idea")
    if launcher and line:
        return [launcher, "--line", str(line), str(target)]
    if launcher:
        return [launcher, str(target)]
    if sys.platform == "darwin":
        return ["open", str(target)]
    return ["xdg-open", str(target)]


class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler):
        if ":" in address[0]:  # `bind: "::1"`
            self.address_family = socket.AF_INET6
        super().__init__(address, handler)


class Daemon:
    def __init__(self, cfg: Config, state_root: Path | None = None,
                 sweep_interval_seconds: float = DEFAULT_SWEEP_INTERVAL_SECONDS):
        self.cfg = cfg
        self.state_root = Path(state_root) if state_root else paths.state_root()
        self.registry = Registry(self.state_root)
        # The names a request may come in under.
        self.hosts = hosts.KnownHosts(cfg.allowed_hosts)
        self.started_at = time.time()
        # Whether the Claude session behind a session would get a wake message now.
        self.listeners = wake.Listeners()
        # Ending a session is check-then-mark: two pages ending it at once must
        # not both find it live and wake Claude twice.
        self.end_lock = threading.Lock()
        # mounts.json is read, changed and written back.
        self.mounts_lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        # The second background thread this daemon ever spawns (the HTTP
        # server thread above is the first) -- see the module docstring's
        # "No idle shutdown" note for why nothing here may exit the process.
        # A `threading.Event` for the sleep, not `time.sleep` in a loop, so
        # `stop()` (and a test) can wake it immediately instead of waiting
        # out a real interval.
        self._sweep_interval_seconds = sweep_interval_seconds
        self._sweep_stop_event = threading.Event()
        self._sweep_thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        """The daemon's own base URL, built from the port it actually bound.

        Tests start on port=0 (an ephemeral port chosen by the OS); a `url`
        built from `cfg.port` would report `:0` forever.
        """
        assert self._httpd is not None
        host, port = self._httpd.server_address[:2]
        return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"

    def _record_sweep_problem(self, **fields) -> None:
        """Drop the durable marker `doctor` reads. A stderr line alone means
        nobody learns cleanup stopped running -- launchd's log rotates and
        nobody reads it until something else breaks."""
        try:
            write_text_atomic(
                self.state_root / SWEEP_MARKER,
                json.dumps({"when": time.time(), **fields}, indent=2),
            )
        except OSError:
            pass

    def _clear_sweep_problem(self) -> None:
        """Remove the marker after a boot whose sweep ran clean.

        The marker is durable ON PURPOSE, but durable is not permanent: it
        described one boot, and `doctor` exits 1 while it exists. Left
        forever, one refused boot makes `doctor` fail on every healthy
        machine after it, and its own advice -- "fix the cause and restart"
        -- is then advice that cannot work, because restarting is exactly
        what does not clear it. A boot that rehydrated its registry, swept
        without refusing, and preserved nothing has demonstrated the cause
        is gone; that is the only thing allowed to clear it.
        """
        try:
            (self.state_root / SWEEP_MARKER).unlink()
        except OSError:
            pass

    def start(self) -> None:
        # The status matters as much as the rows: an unreadable sessions.json
        # must not read as "no sessions exist", because the stray sweep
        # deletes precisely what no row points at. See cleanup.sweep.
        registry_status = self.registry.rehydrate()
        # A cleanup failure must never keep the socket from binding: a
        # PermissionError or a directory vanishing mid-scan here, left
        # unguarded, means launchd's KeepAlive respawns forever with every
        # skill seeing connection refused and nothing saying why. A daemon
        # that skips a sweep is strictly better than one that refuses to
        # start.
        problem: dict = {}
        try:
            result = cleanup.sweep(self.cfg, self.registry,
                                   registry_status=registry_status)
        except Exception as exc:
            print("webcompanion: startup cleanup sweep failed, continuing:",
                  file=sys.stderr)
            traceback.print_exc(file=sys.stderr)
            problem["error"] = f"{type(exc).__name__}: {exc}"
        else:
            if result.get("strays_refused"):
                print(f"webcompanion: refused the startup stray sweep: "
                      f"{result['strays_refused']}", file=sys.stderr)
                problem["refused"] = result["strays_refused"]
        # persist() reports whether it had to move an unreadable
        # sessions.json aside. That is a data-loss-adjacent event a human has
        # to be told about, so it goes in the same durable marker -- and it
        # keeps the marker standing on a boot where the sweep itself was
        # clean but the registry was not.
        preserved = None
        try:
            preserved = self.registry.persist()
        except OSError as exc:  # a full disk: the same rule as the sweep above
            print(f"webcompanion: could not write {self.registry.sessions_file}, "
                  f"continuing: {exc}", file=sys.stderr)
            problem.setdefault("error", f"{type(exc).__name__}: {exc}")
        if preserved is not None:
            print(f"webcompanion: {self.registry.sessions_file} could not be "
                  f"parsed; preserved it as {preserved}", file=sys.stderr)
            problem["preserved_unreadable_registry"] = str(preserved)
        if problem:
            self._record_sweep_problem(**problem)
        else:
            self._clear_sweep_problem()
        handler = _make_handler(self)
        self._httpd = _HTTPServer((self.cfg.bind, self.cfg.port), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

        self._sweep_stop_event.clear()
        self._sweep_thread = threading.Thread(target=self._sweep_loop, daemon=True)
        self._sweep_thread.start()

    def _run_idle_sweep(self) -> None:
        """One idle-expiry pass, guarded the same way the startup
        `cleanup.sweep()` call is guarded in `start()`: a bad scan here must
        never be able to kill the background thread and silently stop the
        safety net from running again until the next restart."""
        try:
            cleanup.expire_idle(
                self.cfg, self.registry,
                is_terminal=_is_terminal,
                mark_finished=lambda d: _mark(d, _FINISHED_MARKER),
            )
        except Exception:
            print("webcompanion: idle-expiry sweep failed, continuing:",
                  file=sys.stderr)
            traceback.print_exc(file=sys.stderr)

    def _sweep_loop(self) -> None:
        while not self._sweep_stop_event.is_set():
            self._run_idle_sweep()
            self._sweep_stop_event.wait(self._sweep_interval_seconds)

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._sweep_stop_event.set()
        if self._sweep_thread is not None:
            self._sweep_thread.join(timeout=5)



def _make_handler(daemon: Daemon):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = BANNER
        timeout = CONNECTION_TIMEOUT_SECONDS

        def log_message(self, fmt, *args):
            pass  # the service log is for failures, not an access log

        # ── one request, from its first byte to its last ────────────────
        def parse_request(self) -> bool:
            # One handler serves every request of a keep-alive connection, so
            # what belongs to one request is reset here.
            self._answered = False
            self._cached_body = None
            self._body_problem = None
            if not super().parse_request():
                return False
            lengths = set(self.headers.get_all("Content-Length") or ["0"])
            length = lengths.pop().strip()
            if self.headers.get("Transfer-Encoding"):
                refusal = (411, "a chunked body is not supported: send Content-Length")
            elif lengths or not re.match(r"[0-9]{1,18}\Z", length):
                refusal = (400, "Content-Length must be one whole number")
            else:
                self.rfile = _BodyReader(self.rfile, int(length))
                return True
            # Where this body ends cannot be known, so neither can where the
            # next request begins: answer, and close.
            self.rfile = _BodyReader(self.rfile, sys.maxsize)
            self._refuse(*refusal)
            return False

        def send_response(self, code, message=None):
            self._answered = True
            super().send_response(code, message)

        def handle_one_request(self) -> None:
            connection_file = self.rfile
            self._answered = False
            try:
                super().handle_one_request()
            except (ConnectionError, socket.timeout):
                self.close_connection = True  # the client went away: nobody to tell
            except Exception as exc:
                self.close_connection = True
                traceback.print_exc(file=sys.stderr)
                if not self._answered:
                    try:
                        self._refuse(500, "internal error (%s)" % type(exc).__name__)
                    except Exception:
                        pass
            finally:
                body, self.rfile = self.rfile, connection_file
                if body is not connection_file and body.left:
                    self._drain(body)

        def _drain(self, body: _BodyReader) -> None:
            try:
                self.connection.settimeout(DRAIN_TIMEOUT_SECONDS)
                body.drain()
                self.connection.settimeout(self.timeout)
            except (OSError, ValueError):
                pass
            if body.left:
                self.close_connection = True

        def _refuse(self, status: int, body: str) -> None:
            """`_text`, on a connection that cannot be used again."""
            data = body.encode("utf-8", "replace")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)

        # ── plumbing ────────────────────────────────────────────────────
        def _json(self, status: int, obj) -> None:
            data = json.dumps(obj).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _text(self, status: int, body: str) -> None:
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _html(self, status: int, body: str) -> None:
            # "replace": a title cut inside an emoji holds half a character,
            # which UTF-8 cannot carry.
            data = body.encode("utf-8", "replace")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _serve_file(self, path: Path, no_store: bool = False) -> None:
            try:
                data = path.read_bytes()
            except OSError:
                self._text(404, "no such file")
                return
            self._serve_bytes(data, path.name, no_store)

        def _serve_bytes(self, data: bytes, name: str, no_store: bool = False) -> None:
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript",
                                                      "application/json"):
                # Without a charset a browser reads a .txt or .md as Latin-1,
                # and Greek text as noise. Said only when it is true.
                try:
                    data.decode("utf-8")
                    ctype += "; charset=utf-8"
                except UnicodeDecodeError:
                    pass
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            # no-cache for the reason _serve_html gives: with no cache header
            # a browser may keep a copy from before an upgrade.
            self.send_header("Cache-Control", "no-store" if no_store else "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> dict:
            """The request's JSON object, {} when there is none. When a body
            came and could not be read, `_body_problem` says why; a route that
            stores what it is sent calls `_payload` instead, which refuses."""
            length = self.rfile.left
            if length <= 0:
                return {}
            if length > MAX_JSON_BYTES:
                self._body_problem = (413, f"the body is over {MAX_JSON_BYTES} bytes")
                return {}
            try:
                raw = self.rfile.read(length)
            except socket.timeout:
                self.close_connection = True
                self._body_problem = (408, "the body timed out")
                return {}
            if len(raw) < length:
                self.close_connection = True
                self._body_problem = (400, "the body ended early")
                return {}
            try:
                parsed = json.loads(raw, parse_constant=_refuse_constant)
            except (ValueError, RecursionError) as e:
                # RecursionError's own words say nothing to a client.
                why = e if isinstance(e, ValueError) else "nested too deep"
                self._body_problem = (400, f"the body is not valid JSON: {why}")
                return {}
            if not isinstance(parsed, dict):
                self._body_problem = (400, "the body must be a JSON object")
                return {}
            return parsed

        def _payload(self) -> dict | None:
            """The body, or None once the caller has been told what is wrong
            with it. Never {} for a body that could not be read: an item PUT
            cut off half way would replace the item with an empty one."""
            payload = self._body()
            if self._body_problem is None:
                return payload
            self._text(*self._body_problem)
            return None

        def _require_owner(self) -> bool:
            if gate.is_owner(self, daemon.cfg.token, daemon.cfg.tailscale_owner_login):
                return True
            self._text(403, "forbidden")
            return False

        def _admitted(self) -> bool:
            """What every request passes first, whatever its route."""
            ok, message = gate.check_host(self, daemon.hosts, daemon.cfg.token)
            if not ok:
                self._text(403, message)
                return False
            return self._contract_ok()

        def _contract_ok(self) -> bool:
            ok, message = gate.check_contract(self)
            if not ok:
                self._text(426, message)
            return ok

        def _public_url(self) -> str:
            """The base URL a client can actually use to reach this daemon back.

            `daemon.url` is built from the bind address, which is fine while
            that address is loopback but becomes the literal, unroutable string
            "0.0.0.0" once `bind` is opened up so another machine can reach the
            daemon (e.g. over Tailscale) -- every session's own `url` field
            would then point nowhere, which is exactly the link a browser or
            the CLI hands back to a human. The Host header a client sent is,
            by construction, an address that already worked for THIS request,
            so echoing it back is correct regardless of what the daemon is
            bound to or which interface the request arrived on.
            """
            host = self.headers.get("Host")
            return f"http://{host}" if host else daemon.url

        def _session(self, sid: str):
            """Resolve a sid or slug, honouring `?kind=` when given.

            A slug is unique within a kind, not across them, and three kinds
            sharing one slug is real in practice. `resolve` answers None for
            an ambiguous slug, which used to surface as `404 no such
            session` -- a status that reads as "it is gone" for something
            that very much exists, three times over. `?kind=` picks one, and
            a still-ambiguous slug is a 409 that NAMES the candidates so the
            caller can retry without guessing.
            """
            kind = (parse_qs(urlsplit(self.path).query).get("kind") or [None])[0]
            resolved = daemon.registry.resolve(sid, kind=kind)
            if resolved is not None:
                return resolved, daemon.registry.lookup(resolved)
            kinds = daemon.registry.kinds_for_slug(sid)
            if len(kinds) > 1:
                self._text(409, "the slug %r exists in more than one kind (%s); "
                                "add ?kind=<kind> to say which"
                                % (sid, ", ".join(kinds)))
            else:
                self._text(404, "no such session")
            return None, None

        def _row(self, sid: str) -> dict:
            meta = daemon.registry.get_meta(sid)
            # `state` is additive. Existing clients (two IDE plugins) read the
            # keys they know and ignore the rest, which is why this needs no
            # contract bump -- see docs/contract.md on additive changes.
            dirs = daemon.registry.lookup(sid) or {}
            state_dir = Path(dirs.get("state_dir", "")) if dirs else None
            state = "live"
            if state_dir is not None and _is_marked(state_dir, _CANCELLED_MARKER):
                state = "cancelled"
            elif state_dir is not None and _is_marked(state_dir, _FINISHED_MARKER):
                state = "finished"
            return {
                "sid": sid,
                "slug": meta.get("slug", ""),
                "kind": meta.get("kind", ""),
                "cwd": meta.get("cwd", ""),
                "title": meta.get("title", ""),
                "state": state,
                # Additive, like `state` above: "live" only means "not
                # finished/cancelled", which a reader has no way to tell apart
                # from "the Claude Code session that would answer a comment
                # here is long gone" -- this is the same raw fact /poll
                # already reports per-session, exposed here too so the list
                # view doesn't need one request per row to show it.
                "watcher_seen_at": _watcher_seen_at(state_dir) if state_dir is not None else None,
                "watcher_stopped_at": _watcher_stopped_at(state_dir) if state_dir is not None else None,
                "url": f"{self._public_url()}/s/{sid}/",
            }

        # ── dispatch ────────────────────────────────────────────────────
        def do_GET(self):
            if not self._admitted():
                return
            parsed = urlsplit(self.path)
            path = parsed.path
            if path == "/":
                return self._index()
            if path == "/health":
                return self._health()
            if path == "/api/whoami":
                return self._whoami()
            if path == "/api/speech/status":
                return self._speech_status()
            if path == "/api/sessions":
                return self._list_sessions(parse_qs(parsed.query))
            if path == "/_wc/core.js":
                return self._core_js()
            if path == "/_wc/favicon.svg":
                return self._favicon()
            if path == "/_wc/icon.png":
                return self._icon()
            m = _SID_POLL_RE.match(path)
            if m:
                return self._poll(m.group(1))
            m = _SID_STREAM_RE.match(path)
            if m:
                return self._stream(m.group(1))
            m = _SID_ITEMS_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._list_items(dirs)
            m = _SID_ITEM_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._get_item(resolved, dirs, unquote(m.group(2)))
            m = _SID_THREADS_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._list_threads(dirs)
            m = _SID_THREAD_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._get_thread(dirs, unquote(m.group(2)))
            m = _SID_MOUNT_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._get_mount(dirs, unquote(m.group(2)), unquote(m.group(3)))
            m = _SID_ASSET_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._get_asset(dirs, unquote(m.group(2)))
            m = _SID_MANIFEST_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._manifest(m.group(1), resolved)
            m = _SID_ROOT_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                if resolved != m.group(1) and parse_qs(parsed.query).get("kind") \
                        and daemon.registry.resolve(m.group(1)) is None:
                    # Only `?kind=` picked this session, and the page's own
                    # relative requests do not carry it: on the slug's address
                    # every one of them would be a 409.
                    self.send_response(302)
                    self.send_header("Location", f"/s/{resolved}/")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                return self._get_shell(resolved, dirs)
            self._text(404, "not found")

        def do_POST(self):
            if not self._admitted():
                return
            path = urlsplit(self.path).path
            if path == "/api/sessions":
                return self._create_session()
            if path == "/api/open":
                return self._open_in_editor()
            if path == "/api/speech/token":
                return self._speech_token()
            if path == "/api/speech/script":
                return self._speech_script()
            m = _SID_FINISH_RE.match(path)
            if m:
                return self._finish(m.group(1))
            m = _SID_CANCEL_RE.match(path)
            if m:
                return self._cancel(m.group(1))
            m = _SID_UNFINISH_RE.match(path)
            if m:
                return self._unfinish(m.group(1))
            m = _SID_WAKE_TO_RE.match(path)
            if m:
                return self._wake_to(m.group(1))
            m = _SID_ASSETS_REGISTER_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._register_assets(dirs)
            m = _SID_MOUNTS_REGISTER_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._register_mount(dirs)
            m = _SID_UPLOAD_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._upload(dirs)
            m = _SID_SUBMIT_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._submit(resolved, dirs)
            m = _SID_THREAD_DELETE_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._delete_thread(resolved, dirs)
            m = _SID_THREAD_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._append_to_thread(resolved, dirs, unquote(m.group(2)))
            self._text(404, "not found")

        def do_PUT(self):
            if not self._admitted():
                return
            path = urlsplit(self.path).path
            m = _SID_ITEM_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._put_item(resolved, dirs, unquote(m.group(2)))
            self._text(404, "not found")

        def do_PATCH(self):
            if not self._admitted():
                return
            path = urlsplit(self.path).path
            m = _SID_ITEMS_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._patch_items(resolved, dirs)
            self._text(404, "not found")

        def do_DELETE(self):
            if not self._admitted():
                return
            path = urlsplit(self.path).path
            m = _SID_ITEM_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._delete_item(resolved, dirs, unquote(m.group(2)))
            m = _SID_ROOT_RE.match(path)
            if m:
                resolved, dirs = self._session(m.group(1))
                if resolved is None:
                    return
                return self._forget(resolved, dirs, parse_qs(urlsplit(self.path).query))
            self._text(404, "not found")

        # ── routes ──────────────────────────────────────────────────────
        def _health(self) -> None:
            self._json(200, {
                "banner": BANNER,
                "contract": CONTRACT,
                "version": __version__,
                # Which CODE is running, as opposed to which release it calls
                # itself. A daemon runs a frozen zipapp while the CLI beside
                # it tracks a working tree, so these two can be days apart at
                # the same `version` -- and then a route added in between
                # answers 404 with no explanation. See `webcompanion.build`.
                "build": _BUILD_ID,
                "uptime": time.time() - daemon.started_at,
                "sessions": len(daemon.registry.items()),
            })

        def _whoami(self) -> None:
            writable = gate.is_owner(self, daemon.cfg.token, daemon.cfg.tailscale_owner_login)
            self._json(200, {"writable": writable})

        def _list_sessions(self, query: dict) -> None:
            scope = (query.get("scope") or [""])[0]
            kind = (query.get("kind") or [None])[0]
            cwd = (query.get("cwd") or [None])[0]
            if scope == "all":
                if not self._require_owner():
                    return
                rows = [self._row(sid) for sid, _ in daemon.registry.list_all()]
                self._json(200, rows)
                return
            if not cwd:
                self._text(400, "cwd is required")
                return
            rows = [self._row(sid) for sid, _ in daemon.registry.find(cwd=cwd, kind=kind)]
            self._json(200, rows)

        def _finish(self, sid: str) -> None:
            if not self._require_owner():
                return
            resolved, dirs = self._session(sid)
            if resolved is None:
                return
            state_dir = Path(dirs["state_dir"])
            with daemon.end_lock:
                was_live = not _is_terminal(state_dir)
                _mark(state_dir, _FINISHED_MARKER)
            daemon.registry.note_change(resolved)
            self._wake_on_end(resolved, dirs, state_dir, was_live, cancelled=False)
            self._json(200, {"ok": True})

        def _wake_on_end(self, sid: str, dirs: dict, state_dir: Path, was_live: bool,
                         *, cancelled: bool) -> None:
            """Tell the Claude session that opened it when the USER ended a
            session (the IDE's End or Dismiss). Claude's own `webcompanion
            end` sends `by: claude` and is told nothing: it knows."""
            if not was_live or self._body_cache().get("by") == "claude":
                return
            claude = wake.claude_session_of(state_dir)
            if claude is None:
                return
            kind = daemon.registry.get_meta(sid).get("kind", "")
            wake.send(state_dir, claude, wake.end_text(kind, sid, cancelled),
                      what="cancelled" if cancelled else "finished")

        def _body_cache(self) -> dict:
            """The request body, read once."""
            if self._cached_body is None:
                self._cached_body = self._body()
            return self._cached_body

        def _forget(self, sid: str, dirs: dict, query: dict) -> None:
            """Delete a session outright: its registry row and its whole
            workspace, items, threads, uploads and all.

            Until this existed there was no way to remove a session at all.
            `finish` and `cancel` only write a marker, so a machine accumulated
            every session it had ever served and the only way to drop one was to
            stop the daemon and edit the registry by hand.

            LIVE IS REFUSED, because the one deletion nobody means to make is of
            something still running. `?force=1` says you mean it. A finished or
            cancelled session needs no such flag — naming it is the intent, and a
            wrong name is a 404 rather than the wrong deletion.
            """
            if not self._require_owner():
                return
            state_dir = Path(dirs["state_dir"])
            forced = (query.get("force") or [""])[0] in ("1", "true", "yes")
            if not _is_terminal(state_dir) and not forced:
                self._text(409, "that session is still live; end it first "
                                "(POST /s/{sid}/api/finish) or repeat with ?force=1")
                return
            meta = daemon.registry.get_meta(sid)
            kind = meta.get("kind", "")
            base = Path(paths.base_of(dirs)).resolve()
            # Containment, the same discipline `/api/open` uses: the only path
            # this may remove is the one this kind's own root would have built
            # for this sid. A registry row pointing anywhere else is not a
            # licence to delete what it points at.
            try:
                expected = (paths.kind_root(daemon.cfg, kind) / sid).resolve()
            except ValueError:
                self._text(409, "that session's kind is not one this daemon can address")
                return
            if base != expected:
                self._text(409, "that session's workspace is not where its kind's root "
                                "would have put it; refusing to delete it")
                return
            # Marked before it is removed, so a stream still open on it wakes,
            # sees a terminal session and emits `session-ended` — rather than
            # discovering a directory that is simply gone.
            _mark(state_dir, _FINISHED_MARKER)
            daemon.registry.note_change(sid)
            shutil.rmtree(base, ignore_errors=True)
            if base.exists():
                # Unregistering it now would answer "deleted" for files still
                # on disk, and `persist` would bring the row back.
                self._text(500, "the session's files could not all be deleted: "
                                "%s is still there" % base)
                return
            daemon.registry.unregister(sid)
            daemon.registry.persist()
            self._json(200, {"ok": True, "sid": sid, "kind": kind})

        def _cancel(self, sid: str) -> None:
            if not self._require_owner():
                return
            resolved, dirs = self._session(sid)
            if resolved is None:
                return
            state_dir = Path(dirs["state_dir"])
            with daemon.end_lock:
                was_live = not _is_terminal(state_dir)
                _mark(state_dir, _CANCELLED_MARKER)
            daemon.registry.note_change(resolved)
            self._wake_on_end(resolved, dirs, state_dir, was_live, cancelled=True)
            self._json(200, {"ok": True})

        def _unfinish(self, sid: str) -> None:
            """Undo a `finish`/`cancel` that turns out to have been premature.

            Idempotent: removing a marker that is not there is success, not
            an error, because auto-expiry (and a person) may call this on a
            session that is already live.

            Also removes the watcher heartbeat file, not just the two
            terminal markers. Evidence, not a guess: the IDE plugin's
            `ReviewSessionClient.pollLiveness` (ide-plugin's own
            `ReviewSessionClient.java`) treats a *stale* heartbeat --
            present but older than its 180s `REAP_AFTER_MS` -- as `ended`
            and latches that verdict permanently for the sid ("nothing
            un-freezes the same sid"), whereas a *missing* heartbeat
            (`seenAt <= 0`) is read as "not dead, leave alone", the same
            state a session that never had a watcher is in. A session
            un-finished after sitting idle for days still carries its last
            pre-finish heartbeat, which is already far past that 180s
            cutoff -- leaving it in place would make the client re-latch
            to ended the moment it next polls, undoing the un-finish from
            the client's point of view. Deleting it restores the
            unambiguous "no watcher yet" state instead.
            """
            if not self._require_owner():
                return
            resolved, dirs = self._session(sid)
            if resolved is None:
                return
            state_dir = Path(dirs["state_dir"])
            for marker in (_FINISHED_MARKER, _CANCELLED_MARKER, _HEARTBEAT_FILE, _STOPPED_FILE):
                try:
                    (state_dir / marker).unlink()
                except FileNotFoundError:
                    pass
            daemon.registry.note_change(resolved)
            self._json(200, {"ok": True})

        def _wake_to(self, sid: str) -> None:
            """Name the Claude session to wake by an inbox message when a
            question is queued for this session (wake.py). A push sends it on
            create and on attach alike, so a session reopened from another
            conversation wakes that one. Answers whether the Claude session
            runs now and a wake would reach it (read from its session file)."""
            if not self._require_owner():
                return
            resolved, dirs = self._session(sid)
            if resolved is None:
                return
            payload = self._payload()
            if payload is None:
                return
            claude = payload.get("claude_session_id")
            if not wake.valid_session_id(claude):
                self._text(400, "claude_session_id must be a Claude Code session id")
                return
            wake.remember(Path(dirs["state_dir"]), claude)
            daemon.registry.note_change(resolved)
            self._json(200, {"ok": True, "claude_session_id": claude,
                             "listener": daemon.listeners.get(claude, wait=True)})

        def _supersede_siblings(self, kind: str, cwd: str, sid: str) -> None:
            """End the caller's other live sessions of this kind and cwd.

            Per-request, not a class attribute: this is what replaces the
            per-skill class flag the five servers each set (annotate ends
            its older sessions, deck does not) with one payload field any
            caller can opt into. Scoped to BOTH kind and cwd: a session of a
            different kind, or the same kind in a different cwd, must be
            left alone, or this would silently end a user's unrelated work.
            """
            for other_sid, other_dirs in daemon.registry.find(cwd=cwd, kind=kind):
                if other_sid == sid:
                    continue
                if _is_terminal(Path(other_dirs["state_dir"])):
                    # Ended already. Marking it again would call a cancelled
                    # session finished, bring back the folder of a deleted
                    # one, and restart its retention clock.
                    continue
                _mark(Path(other_dirs["state_dir"]), _FINISHED_MARKER)
                daemon.registry.note_change(other_sid)

        def _create_session(self) -> None:
            if not self._require_owner():
                return
            payload = self._payload()
            if payload is None:
                return
            kind = str(payload.get("kind") or "")
            cwd = str(payload.get("cwd") or "")
            if not paths.VALID_KIND_RE.match(kind):
                self._text(400, "kind is required and must match [a-z][a-z0-9_-]*")
                return
            if not cwd:
                self._text(400, "cwd is required")
                return
            claude = payload.get("claude_session_id")
            if claude in (None, ""):
                claude = None
            elif not wake.valid_session_id(claude):
                self._text(400, "claude_session_id must be a Claude Code session id")
                return
            sid = daemon.registry.make_sid()
            try:
                dirs = paths.make_session_dirs(daemon.cfg, kind, sid)
            except ValueError as e:
                self._text(400, str(e))
                return
            slug = daemon.registry.create(
                kind, sid, dirs,
                {"title": str(payload.get("title") or "")},
                cwd, str(payload.get("slug") or ""),
            )
            paths.write_marker(paths.base_of(dirs), sid, kind, cwd)
            if claude:
                # The session to wake when a question is queued (wake.py).
                wake.remember(Path(dirs["state_dir"]), claude)
            # supersede replaces the per-skill class attribute the five
            # servers each set: annotate ends its older sessions for the same
            # cwd, deck does not.
            if payload.get("supersede"):
                self._supersede_siblings(kind, cwd, sid)
            daemon.registry.persist()
            self._json(201, {
                "sid": sid, "slug": slug, "kind": kind,
                "url": f"{self._public_url()}/s/{sid}/",
                "token": daemon.cfg.token,
            })

        # ── items ───────────────────────────────────────────────────────
        def _list_items(self, dirs: dict) -> None:
            self._json(200, items.snapshot(dirs["items_dir"]))

        def _get_item(self, sid: str, dirs: dict, anchor: str) -> None:
            # Body and version from ONE read. Reading the body and then
            # deriving versions in a second pass let a write land between the
            # two, serving v2 with v1's text; a page that trusts the version
            # would then never fetch the real v2.
            entry = items.snapshot(dirs["items_dir"]).get(anchor)
            if entry is None or entry["body"] is None:
                self._text(404, "no such item")
                return
            body = entry["body"]
            out = {"body": body, "version": entry["version"]}
            # A row with no _cwd cannot resolve code anchors -- and reaching
            # for the key anyway raised KeyError inside the handler, i.e. a
            # 500 with a traceback for what is a malformed session row.
            cwd = dirs.get("_cwd")
            if not str(cwd or "").strip():
                self._text(400, "this session has no workspace root recorded")
                return
            # Resolved HERE, not at push time. The client edits its repository
            # while the session is open; an anchor captured at push is wrong
            # within a turn.
            resolved = anchors.resolve_all(body, Path(cwd))
            if resolved:
                out["code"] = resolved
            self._json(200, out)

        def _put_item(self, sid: str, dirs: dict, anchor: str) -> None:
            if not self._require_owner():
                return
            raw = (self.headers.get("If-Match") or "").strip()
            expected = None
            if raw:
                try:
                    expected = int(raw.strip('"'))
                except ValueError:
                    self._text(400, "If-Match must be an item version (an integer)")
                    return
            if self.rfile.left <= 0:
                self._text(400, "the body must be a JSON object")
                return
            payload = self._payload()
            if payload is None:
                return
            try:
                version = items.put_if(dirs["items_dir"], anchor, payload, expected)
            except items.VersionMismatch as e:
                self._json(412, {"version": e.current})
                return
            except ValueError as e:
                self._text(400, str(e))
                return
            daemon.registry.note_change(sid)
            self._json(200, {"ok": True, "version": version})

        def _patch_items(self, sid: str, dirs: dict) -> None:
            if not self._require_owner():
                return
            payload = self._payload()
            if payload is None:
                return
            bodies = payload.get("items")
            if not isinstance(bodies, dict):
                self._text(400, "items must be an object of anchor -> body")
                return
            replace = bool(payload.get("replace", False))
            keep = payload.get("keep", [])
            if not isinstance(keep, list) or not all(isinstance(a, str) for a in keep):
                self._text(400, "keep must be a list of anchors")
                return
            try:
                kept = items.put_many(dirs["items_dir"], bodies, replace=replace, keep=keep)
            except ValueError as e:
                self._text(400, str(e))
                return
            daemon.registry.note_change(sid)
            self._json(200, {"ok": True, "kept": kept})

        def _delete_item(self, sid: str, dirs: dict, anchor: str) -> None:
            if not self._require_owner():
                return
            items.delete(dirs["items_dir"], anchor)
            daemon.registry.note_change(sid)
            self._json(200, {"ok": True})

        # ── threads ─────────────────────────────────────────────────────
        # The thread store has been ported, tested and flock-serialised
        # since Task 4, and Task 17 relocated 95 real threads to preserve
        # them -- but until these four routes existed nothing could read or
        # append one, while contract 1 already defined a Thread, returned
        # `threads: {anchor: version}` from /poll, and documented
        # thread-changed / thread-deleted frames. Adding them after 1.0.0
        # would have meant a contract bump across four artifacts.
        def _list_threads(self, dirs: dict) -> None:
            self._json(200, threads.snapshot(dirs["threads_dir"]))

        def _get_thread(self, dirs: dict, anchor: str) -> None:
            if not threads.valid_anchor(anchor):
                self._text(400, "invalid anchor")
                return
            # An anchor nobody has commented on yet is not an error: a
            # client asks for the thread of every region it renders, and a
            # 404 for each un-commented one would be noise. version 0 with
            # no messages is the "nothing here yet" answer.
            self._json(200, threads.load(dirs["threads_dir"], anchor))

        def _append_to_thread(self, sid: str, dirs: dict, anchor: str) -> None:
            if not self._require_owner():
                return
            if not threads.valid_anchor(anchor):
                self._text(400, "invalid anchor")
                return
            payload = self._payload()
            if payload is None:
                return
            text = payload.get("text")
            if not isinstance(text, str) or not text.strip():
                self._text(400, "text is required")
                return
            msg = {k: v for k, v in payload.items()
                   if k not in ("title", "anchor_text")}
            msg.setdefault("role", "agent")
            msg.setdefault("ts", int(time.time()))
            title = payload.get("title")
            anchor_text = payload.get("anchor_text")
            if isinstance(anchor_text, str) and anchor_text:
                threads.set_anchor_text_if_absent(
                    dirs["threads_dir"], anchor, anchor_text)
            appended = threads.append_message(
                dirs["threads_dir"], anchor, msg,
                title=title if isinstance(title, str) else None)
            # Bumped whether or not the message was new: anchor_text may
            # have been set, and a no-op bump costs one SSE wakeup while a
            # missed one costs a client that never redraws.
            daemon.registry.note_change(sid)
            thread = threads.load(dirs["threads_dir"], anchor)
            self._json(200, {"appended": appended, "version": thread["version"]})

        def _delete_thread(self, sid: str, dirs: dict) -> None:
            if not self._require_owner():
                return
            payload = self._payload()
            if payload is None:
                return
            anchor = payload.get("anchor")
            if not isinstance(anchor, str) or not threads.valid_anchor(anchor):
                self._text(400, "anchor is required and must be a valid anchor")
                return
            deleted = threads.delete(dirs["threads_dir"], anchor)
            daemon.registry.note_change(sid)
            self._json(200, {"deleted": deleted})

        # ── assets and the page ────────────────────────────────────────────
        def _register_assets(self, dirs: dict) -> None:
            if not self._require_owner():
                return
            payload = self._payload()
            if payload is None:
                return
            static_root = payload.get("static_root")
            if not isinstance(static_root, str) or not static_root:
                self._text(400, "static_root is required")
                return
            try:
                root = Path(static_root).resolve()
            except (OSError, ValueError) as e:
                self._text(400, "static_root could not be resolved (%s)"
                           % e.__class__.__name__)
                return
            if not root.is_dir():
                self._text(400, "static_root must be an existing directory")
                return
            entry = payload.get("entry")
            entry = entry if isinstance(entry, str) and entry else None
            # Persisted to the session's own workspace, not daemon memory:
            # this is an always-on service restarted on every package
            # upgrade, and a dict here would 404 every open tab's stylesheet
            # and script right after one, same as Task 10's finished/
            # cancelled fix. No in-memory cache is kept beside it either --
            # after a restart a cache and the disk state can disagree, and
            # the cache would silently win.
            _write_asset_root(paths.base_of(dirs), str(root), entry)
            self._json(200, {"ok": True})

        def _get_asset(self, dirs: dict, relpath: str) -> None:
            # Re-read (and re-validate) from disk on every request, never
            # from a cache -- see the comment in _register_assets.
            info = _read_asset_root(paths.base_of(dirs))
            if info is None:
                if self._get_shared_asset(relpath):
                    return
                self._text(404, "no renderer registered for this session")
                return
            root = Path(info["root"])
            try:
                # resolve() follows symlinks BEFORE the containment test --
                # a link inside the bundle pointing out of it must not
                # smuggle a file through. The root itself is re-read from
                # disk above, so this check runs against the CURRENT value,
                # never one trusted safe merely because it validated once at
                # registration time.
                target = (root / relpath).resolve()
            except (OSError, ValueError, RuntimeError):  # RuntimeError: a symlink loop
                self._text(403, "forbidden")
                return
            if not target.is_relative_to(root):
                self._text(403, "forbidden")
                return
            if not _is_file(target):
                if self._get_shared_asset(relpath):
                    return
                self._text(404, "no such asset")
                return
            if target.suffix in (".html", ".htm"):
                return self._serve_html(target)
            self._serve_file(target)

        def _get_shared_asset(self, relpath: str) -> bool:
            """Serve `relpath` from the page files the package itself carries (`webcompanion.shared`) and
            answer True, or answer nothing and return False. A session's own file always wins, so a skill
            keeps its relative links and carries no copy of fonts, `vz.css` or `wc-boot.js`."""
            parts = relpath.split("/")
            if not parts or any(p in ("", ".", "..") or p.startswith(".") or "\\" in p or "\0" in p for p in parts):
                return False
            # Chained joinpath, as _static_file: the service's zipapp hands out a zipfile.Path.
            res = files("webcompanion").joinpath("shared").joinpath("static")
            for p in parts:
                res = res.joinpath(p)
            try:
                with as_file(res) as path:
                    if not path.is_file():
                        return False
                    data = path.read_bytes()
            except (OSError, ValueError):
                return False
            # Outside the try: a client that leaves mid-write is not a missing
            # file, and answering 404 into the middle of one would be worse.
            self._serve_bytes(data, parts[-1])
            return True

        def _serve_html(self, path: Path) -> None:
            # With the icon, and never from the browser's cache: with no cache header Chrome kept a copy from
            # before the icon and made the home-screen link a letter (13 November 2026).
            try:
                data = with_icon(path.read_bytes())
            except OSError:
                self._text(404, "no such file")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        # ── mounts: a named project directory, served straight from disk ────
        def _session_root(self, dirs: dict) -> Path | None:
            cwd = str(dirs.get("_cwd") or "").strip()
            if not cwd:
                return None
            try:
                return Path(cwd).resolve()
            except (OSError, ValueError):
                return None

        def _register_mount(self, dirs: dict) -> None:
            if not self._require_owner():
                return
            payload = self._payload()
            if payload is None:
                return
            name, root_raw = payload.get("name"), payload.get("root")
            if not isinstance(name, str) or not _MOUNT_NAME_RE.match(name):
                self._text(400, "name must match ^[a-z0-9][a-z0-9_-]{0,63}$")
                return
            if not isinstance(root_raw, str) or not root_raw:
                self._text(400, "root is required")
                return
            try:
                root = Path(root_raw).resolve()
            except (OSError, ValueError) as e:
                self._text(400, "root could not be resolved (%s)" % e.__class__.__name__)
                return
            if not root.is_dir():
                self._text(400, "root must be an existing directory")
                return
            # The same containment rule /api/open applies: a mount exposes
            # files to every page on this origin, so only the session's own
            # project may be mounted.
            project = self._session_root(dirs)
            if project is None or not root.is_relative_to(project):
                self._text(403, "root must be inside the session's cwd")
                return
            base = paths.base_of(dirs)
            with daemon.mounts_lock:
                mounts = _read_mounts(base)
                mounts[name] = str(root)
                _write_mounts(base, mounts)
            self._json(200, {"name": name, "url": "mounts/%s/" % name})

        def _get_mount(self, dirs: dict, name: str, relpath: str) -> None:
            root_raw = _read_mounts(paths.base_of(dirs)).get(name)
            if root_raw is None:
                self._text(404, "no such mount")
                return
            # A mount is often a whole checkout: never serve .env, .git/ or any other
            # dotfile, whether it is named in the path or reached through a symlink.
            # `..` is left to the escape check below, which answers it with 403.
            segments = relpath.replace("\\", "/").split("/")
            if any(seg.startswith(".") and seg not in (".", "..") for seg in segments):
                self._text(404, "no such file")
                return
            root = Path(root_raw)
            project = self._session_root(dirs)
            # Re-checked on every request, as _get_asset re-reads its root:
            # a directory can be replaced by a symlink after registration.
            try:
                root = root.resolve()
                target = (root / relpath).resolve()
            except (OSError, ValueError, RuntimeError):  # RuntimeError: a symlink loop
                self._text(403, "forbidden")
                return
            if project is None or not root.is_relative_to(project) or not target.is_relative_to(root):
                self._text(403, "forbidden")
                return
            if not _is_file(target) or any(p.startswith(".") for p in target.relative_to(root).parts):
                self._text(404, "no such file")
                return
            self._serve_file(target, no_store=True)

        def _core_js(self) -> None:
            with _static_file("core.js") as p:
                self._serve_file(p)

        def _favicon(self) -> None:
            with _static_file("favicon.svg") as p:
                self._serve_file(p)

        def _icon(self) -> None:
            # The favicon as a 192 px PNG: Chrome on Android makes a home-screen
            # link's icon only from a PNG, never from the SVG.
            with _static_file("icon.png") as p:
                self._serve_file(p)

        def _index(self) -> None:
            """The landing page. `/` was a 404 for the whole of contract 1, so the
            only way back to a workspace was a link someone had been handed once and
            had to find again in a transcript. The page is a static read of
            /api/sessions -- owner-gated there, as it always was."""
            with _static_file("index.html") as p:
                self._serve_file(p)

        def _get_shell(self, sid: str, dirs: dict) -> None:
            # The packaged shell.html template, with its two placeholders
            # filled in: {{TITLE}} from the session's own metadata, {{ENTRY}}
            # with the registered renderer's script tag (or nothing, when no
            # renderer has registered yet) -- a session always gets SOME
            # page back, and it always names the daemon's runtime.
            info = _read_asset_root(paths.base_of(dirs))
            entry_tag = ""
            if info and info.get("entry"):
                # ESCAPED, exactly like the title two lines below. `entry` is
                # whatever a POST to /api/assets stored, so an unescaped
                # interpolation here closes the src attribute and the script
                # tag and runs attacker JS on the daemon's own origin -- with
                # the write token in sessionStorage for that origin. quote=True
                # is what handles the `"` that does the closing.
                entry_tag = ('<script type="module" src="assets/%s"></script>'
                             % _html_escape(info["entry"], quote=True))
            title = daemon.registry.get_meta(sid).get("title") or "webcompanion"
            with _static_file("shell.html") as p:
                template = p.read_text()
            html = (template.replace("{{TITLE}}", _html_escape(title))
                             .replace("{{ENTRY}}", entry_tag))
            self._html(200, html)

        def _manifest(self, url_sid: str, sid: str) -> None:
            # A web app manifest per session, so a session page added to an
            # Android home screen opens full screen: no browser bars, no
            # status bar, and on HyperOS tablets no window handle ("•••")
            # fighting the swipe down for the notification shade. start_url
            # keeps the id as the address gave it, so the fixed /s/draw/ link
            # stays /s/draw/ once installed.
            title = daemon.registry.get_meta(sid).get("title") or "webcompanion"
            base = "/s/%s/" % url_sid
            data = json.dumps({
                "name": title, "short_name": title[:24],
                "id": base, "start_url": base, "scope": base,
                "display": "fullscreen", "display_override": ["fullscreen", "standalone"],
                "background_color": "#f4f5f7", "theme_color": "#f4f5f7",
                "icons": [{"src": "/_wc/icon.png", "sizes": "192x192", "type": "image/png", "purpose": "any"}],
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        # ── uploads, submit, poll ────────────────────────────────────────
        def _upload(self, dirs: dict) -> None:
            if not self._require_owner():
                return
            uploads.handle(self, dirs)

        def _submit(self, sid: str, dirs: dict) -> None:
            if not self._require_owner():
                return
            payload = self._payload()
            if payload is None:
                return
            anchor = payload.get("anchor")
            text = payload.get("text")
            if not isinstance(anchor, str) or not items.valid_anchor(anchor):
                self._text(400, "anchor is required and must be a valid anchor")
                return
            if not isinstance(text, str) or not text.strip():
                self._text(400, "text is required")
                return
            image_refs = payload.get("images") or []
            if image_refs and not uploads.images_ok(image_refs, dirs["state_dir"]):
                self._text(400, "images must reference this session's uploads")
                return
            # Under the lock a finish takes, so a comment is either queued
            # before the end or refused, never queued where nobody reads it.
            with daemon.end_lock:
                ended = _is_terminal(Path(dirs["state_dir"]))
                if not ended:
                    event_id = events.append(dirs["events_dir"], {
                        "anchor": anchor, "text": text, "images": image_refs,
                    })
            if ended:
                self._text(409, "this session has ended, so nobody would read the comment")
                return
            daemon.registry.note_change(sid)
            self._wake_for_event(sid, dirs, event_id)
            self._json(202, {"event_id": event_id})

        def _wake_for_event(self, sid: str, dirs: dict, event_id: str) -> None:
            """A session opened with a Claude session id is woken by an inbox
            message (wake.py), unless a watcher is listening: it prints the
            event itself, and two doorbells would get two answers."""
            state_dir = Path(dirs["state_dir"])
            claude = wake.claude_session_of(state_dir)
            if claude is None or _is_terminal(state_dir):
                return
            seen = _watcher_seen_at(state_dir)
            stopped = _watcher_stopped_at(state_dir)
            if seen is not None and stopped is None and time.time() - seen < wake.WATCHER_FRESH_S:
                return
            kind = daemon.registry.get_meta(sid).get("kind", "")
            wake.send(state_dir, claude, wake.event_text(kind, sid, event_id), what="event")

        def _poll(self, sid: str) -> None:
            resolved, dirs = self._session(sid)
            if resolved is None:
                return
            state_dir = Path(dirs["state_dir"])
            claude = wake.claude_session_of(state_dir)
            self._json(200, {
                # Set for a session woken by message: {via, member, alive,
                # checked_at}. alive is None until it was first read.
                "listener": daemon.listeners.get(claude) if claude else None,
                "finished": _is_marked(state_dir, _FINISHED_MARKER),
                "cancelled": _is_marked(state_dir, _CANCELLED_MARKER),
                "watcher_seen_at": _watcher_seen_at(state_dir),
                "watcher_stopped_at": _watcher_stopped_at(state_dir),
                "items": items.versions_of(dirs["items_dir"]),
                "threads": threads.list_versions(dirs["threads_dir"]),
                "acked": sorted(stream.acked_event_ids(Path(dirs["consumed_dir"]))),
            })

        def _stream(self, sid: str) -> None:
            resolved, dirs = self._session(sid)
            if resolved is None:
                return
            stream.serve(self, resolved, dirs, registry=daemon.registry,
                         is_terminal=_is_terminal)
            # The response has no length: a client reading it to its end waits
            # until the connection closes.
            self.close_connection = True

        # ── open in editor ──────────────────────────────────────────────
        def _path_in_any_session_cwd(self, target: Path) -> bool:
            """One daemon now holds sessions from every project on the
            machine, so this is the whole defence for the daemon's only
            subprocess capability."""
            for _, dirs in daemon.registry.items():
                cwd = dirs.get("_cwd")
                if not cwd:
                    continue
                try:
                    root_real = Path(cwd).resolve()
                except (OSError, ValueError, RuntimeError):
                    continue
                if target.is_relative_to(root_real):
                    return True
            return False

        # ── speech ──────────────────────────────────────────────────────
        # Owner only, all three: each spends the owner's Azure money or
        # Claude subscription. speech.env is re-read per request, so editing
        # it needs no restart. Error bodies come from speech.SpeechError,
        # whose messages are written never to contain the key.
        def _speech_cfg(self) -> "speech.SpeechConfig":
            return speech.load(daemon.state_root)

        def _speech_status(self) -> None:
            if not self._require_owner():
                return
            self._json(200, speech.status(self._speech_cfg()))

        def _speech_token(self) -> None:
            if not self._require_owner():
                return
            try:
                self._json(200, speech.mint_token(self._speech_cfg()))
            except speech.SpeechError as e:
                self._text(e.status, e.message)

        def _speech_script(self) -> None:
            if not self._require_owner():
                return
            b = self._payload()
            if b is None:
                return
            try:
                out = speech.write_script(
                    self._speech_cfg(), daemon.state_root / speech.CACHE_DIR,
                    b.get("selection"), b.get("context") or "",
                    b.get("glossary"), b.get("page_title") or "")
            except speech.SpeechError as e:
                self._text(e.status, e.message)
                return
            self._json(200, out)

        def _open_in_editor(self) -> None:
            if not self._require_owner():
                return
            payload = self._payload()
            if payload is None:
                return
            file_ = payload.get("file")
            if not isinstance(file_, str) or not file_:
                self._text(400, "file is required")
                return
            line = payload.get("line")
            line = line if isinstance(line, int) and not isinstance(line, bool) and line > 0 else None
            # `key` names the session a relative file belongs to; without it the
            # file would be looked for in the daemon's own folder.
            root = ""
            key = payload.get("key")
            if key is not None and not Path(file_).is_absolute():
                if not isinstance(key, str):
                    self._text(400, "key must be a session id or slug")
                    return
                resolved, dirs = self._session(key)
                if resolved is None:
                    return
                root = str(dirs.get("_cwd") or "")
            try:
                target = Path(root, file_).resolve()
            except (OSError, ValueError, RuntimeError) as e:
                self._text(400, "path could not be resolved (%s)" % e.__class__.__name__)
                return
            if not self._path_in_any_session_cwd(target):
                self._text(403, "forbidden: outside every session's workspace")
                return
            if not _is_file(target):
                self._text(404, "no such file")
                return
            try:
                subprocess.Popen(_editor_command(target, line), start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as e:
                self._text(500, "could not launch the editor (%s)" % e.__class__.__name__)
                return
            self._json(200, {"opened": str(target), "line": line})

    return Handler


def make_server(cfg: Config) -> Daemon:
    return Daemon(cfg)


def serve_forever(cfg: Config) -> int:
    daemon = make_server(cfg)
    daemon.start()
    try:
        assert daemon._thread is not None
        while daemon._thread.is_alive():
            daemon._thread.join(timeout=1)
    except KeyboardInterrupt:
        pass
    finally:
        daemon.stop()
    return 0
