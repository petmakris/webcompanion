from __future__ import annotations

import json
import socket
import threading
from pathlib import Path

import pytest

from webcompanion import CONTRACT, __version__
from webcompanion import cleanup
from webcompanion.config import Config, mint_token
from webcompanion.gate import CONTRACT_HEADER
from webcompanion.server import Daemon

from conftest import raw_call


def test_health_reports_contract_and_version(call):
    status, body = call("GET", "/health")
    assert status == 200
    assert body["contract"] == CONTRACT
    assert body["version"] == __version__
    assert "webcompanion" in body["banner"]


def test_create_returns_a_sid_slug_and_url(call):
    status, body = call("POST", "/api/sessions",
                        {"kind": "annotate", "cwd": "/proj", "title": "My Plan"})
    assert status == 201
    assert body["slug"] == "my-plan"
    assert body["sid"]
    assert body["url"].endswith("/s/" + body["sid"] + "/")


def test_create_without_a_kind_is_rejected(call):
    # One daemon holds every kind; a session that cannot say which it is makes
    # discovery ambiguous for both IntelliJ clients.
    status, _ = call("POST", "/api/sessions", {"cwd": "/proj", "title": "X"})
    assert status == 400


def test_create_with_an_unusable_kind_is_rejected(call):
    for kind in ["../escape", "A B", ""]:
        status, _ = call("POST", "/api/sessions",
                         {"kind": kind, "cwd": "/proj", "title": "X"})
        assert status == 400, kind


def test_discovery_filters_by_kind(call):
    call("POST", "/api/sessions", {"kind": "walkthrough", "cwd": "/p", "title": "W"})
    call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "A"})
    _, rows = call("GET", "/api/sessions?cwd=/p&kind=walkthrough")
    assert [r["kind"] for r in rows] == ["walkthrough"]


def test_discovery_rows_carry_the_kind(call):
    call("POST", "/api/sessions", {"kind": "deck", "cwd": "/p", "title": "D"})
    _, rows = call("GET", "/api/sessions?cwd=/p")
    assert rows and all("kind" in r for r in rows)


def test_discovery_without_a_cwd_is_a_400(call):
    status, _ = call("GET", "/api/sessions")
    assert status == 400


def test_two_kinds_may_share_a_slug(call):
    _, a = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "Plan"})
    _, d = call("POST", "/api/sessions", {"kind": "deck", "cwd": "/p", "title": "Plan"})
    assert a["slug"] == d["slug"] == "plan"


def test_finish_marks_the_session_and_is_visible_to_poll(call):
    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})
    assert call("POST", f"/s/{s['sid']}/api/finish")[0] == 200
    _, poll = call("GET", f"/s/{s['sid']}/poll")
    assert poll["finished"] is True


def test_cancel_marks_the_session(call):
    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})
    assert call("POST", f"/s/{s['sid']}/api/cancel")[0] == 200
    _, poll = call("GET", f"/s/{s['sid']}/poll")
    assert poll["cancelled"] is True


def test_unfinish_clears_the_finished_marker(call):
    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})
    sid = s["sid"]
    call("POST", f"/s/{sid}/api/finish")
    assert call("GET", f"/s/{sid}/poll")[1]["finished"] is True

    assert call("POST", f"/s/{sid}/api/unfinish")[0] == 200
    _, poll = call("GET", f"/s/{sid}/poll")
    assert poll["finished"] is False


def test_unfinish_clears_the_cancelled_marker(call):
    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})
    sid = s["sid"]
    call("POST", f"/s/{sid}/api/cancel")
    assert call("GET", f"/s/{sid}/poll")[1]["cancelled"] is True

    assert call("POST", f"/s/{sid}/api/unfinish")[0] == 200
    _, poll = call("GET", f"/s/{sid}/poll")
    assert poll["cancelled"] is False


def test_unfinish_on_an_already_live_session_is_a_noop_success(call):
    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})
    sid = s["sid"]
    assert call("POST", f"/s/{sid}/api/unfinish")[0] == 200
    _, poll = call("GET", f"/s/{sid}/poll")
    assert poll["finished"] is False
    assert poll["cancelled"] is False


def test_unfinish_clears_the_stale_watcher_heartbeat(daemon, call):
    """Confirmed by reading ide-plugin's ReviewSessionClient.pollLiveness: a
    heartbeat older than its 180s REAP_AFTER_MS reads as `ended` and latches
    that verdict permanently for the sid, while a missing heartbeat reads as
    "not dead, leave alone". A session un-finished after sitting idle for
    days still carries its old pre-finish heartbeat, which is already well
    past that cutoff -- so unfinish must delete it, not merely leave it,
    or the next poll from that client would immediately re-latch to ended."""
    from webcompanion.commands import watch

    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})
    sid = s["sid"]
    state_dir = daemon.registry.lookup(sid)["state_dir"]
    watch.beat(state_dir)
    call("POST", f"/s/{sid}/api/finish")
    assert call("GET", f"/s/{sid}/poll")[1]["watcher_seen_at"] is not None

    call("POST", f"/s/{sid}/api/unfinish")
    _, poll = call("GET", f"/s/{sid}/poll")
    assert poll["watcher_seen_at"] is None


def test_unfinish_without_ownership_is_rejected(daemon):
    _, s = raw_call(daemon, "POST", "/api/sessions",
                    {"kind": "annotate", "cwd": "/p", "title": "T"})
    sid = s["sid"]
    raw_call(daemon, "POST", f"/s/{sid}/api/finish")

    hostile = {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"}
    status, _ = raw_call(daemon, "POST", f"/s/{sid}/api/unfinish", headers=hostile)
    assert status == 403


def test_finished_survives_a_daemon_restart(tmp_path):
    # This is the test whose absence let a Critical through: finished state
    # was kept in a server-side dict, so an upgrade-triggered restart of the
    # always-on daemon resurrected every finished session, and Task 15's
    # watcher process (which polls state_dir for a `finished` file, not this
    # process's memory) would never have seen it end.
    cfg = Config(port=0, token=mint_token(), bind="127.0.0.1",
                 workspace_root=tmp_path / "ws")
    state_root = tmp_path / "state"

    d1 = Daemon(cfg, state_root=state_root)
    d1.start()
    try:
        _, s = raw_call(d1, "POST", "/api/sessions",
                        {"kind": "annotate", "cwd": "/p", "title": "T"})
        assert raw_call(d1, "POST", f"/s/{s['sid']}/api/finish")[0] == 200
        _, poll = raw_call(d1, "GET", f"/s/{s['sid']}/poll")
        assert poll["finished"] is True
    finally:
        d1.stop()

    d2 = Daemon(cfg, state_root=state_root)
    d2.start()
    try:
        _, poll = raw_call(d2, "GET", f"/s/{s['sid']}/poll")
        assert poll["finished"] is True
    finally:
        d2.stop()


def test_the_daemon_boots_and_serves_even_when_the_startup_sweep_raises(tmp_path, monkeypatch):
    """A cleanup failure (a PermissionError on a workspace directory, say)
    must never keep the socket from binding. Daemon.start() calls
    registry.rehydrate() -> cleanup.sweep() -> registry.persist() before
    binding; if cleanup.sweep() were left unguarded, an exception here would
    mean the daemon never starts -- under launchd's KeepAlive that is a
    silent respawn loop with every client seeing connection refused and
    nothing saying why. A daemon that skips a sweep must still boot.
    """
    def _boom(cfg, registry, **kw):
        raise PermissionError("simulated: cleanup sweep failed")

    monkeypatch.setattr(cleanup, "sweep", _boom)

    cfg = Config(port=0, token=mint_token(), bind="127.0.0.1",
                workspace_root=tmp_path / "ws")
    d = Daemon(cfg, state_root=tmp_path / "state")
    d.start()  # must not raise
    try:
        status, body = raw_call(d, "GET", "/health")
        assert status == 200
        assert body["contract"] == CONTRACT
    finally:
        d.stop()


def test_a_swallowed_startup_sweep_failure_leaves_a_durable_marker(tmp_path, monkeypatch):
    """A stderr traceback alone means nobody learns cleanup stopped running
    -- `doctor` needs something durable under state_root to report."""
    def _boom(cfg, registry, **kw):
        raise PermissionError("simulated: cleanup sweep failed")

    monkeypatch.setattr(cleanup, "sweep", _boom)

    state_root = tmp_path / "state"
    cfg = Config(port=0, token=mint_token(), bind="127.0.0.1",
                workspace_root=tmp_path / "ws")
    d = Daemon(cfg, state_root=state_root)
    d.start()
    try:
        marker_path = state_root / "startup_sweep_failed.json"
        assert marker_path.is_file()
        marker = json.loads(marker_path.read_text())
        assert "PermissionError" in marker["error"]
        assert marker["when"] > 0
    finally:
        d.stop()


def test_daemon_start_wires_the_periodic_idle_expiry_sweep(tmp_path, monkeypatch):
    """`Daemon.start()` spawns a second background thread (the HTTP server's
    own thread is the first) that calls `cleanup.expire_idle` with the real
    `is_terminal`/`mark_finished` callables `server.py` owns.

    `_sweep_loop`'s shape runs one pass immediately on thread start, before
    its first `Event.wait` -- so this waits on an `Event` the fake
    `expire_idle` sets, rather than sleeping out a real interval or
    depending on `sweep_interval_seconds` being tiny.
    """
    from webcompanion.server import _FINISHED_MARKER, _is_terminal

    called = threading.Event()
    seen: dict = {}

    def _fake_expire_idle(cfg, registry, *, is_terminal, mark_finished):
        seen["cfg"] = cfg
        seen["registry"] = registry
        seen["is_terminal"] = is_terminal
        seen["mark_finished"] = mark_finished
        called.set()
        return 0

    monkeypatch.setattr(cleanup, "expire_idle", _fake_expire_idle)

    cfg = Config(port=0, token=mint_token(), bind="127.0.0.1",
                workspace_root=tmp_path / "ws")
    d = Daemon(cfg, state_root=tmp_path / "state")
    d.start()
    try:
        assert called.wait(timeout=5), \
            "expire_idle was never called by the periodic sweep thread"
        assert seen["cfg"] is cfg
        assert seen["registry"] is d.registry
        assert seen["is_terminal"] is _is_terminal

        # mark_finished is server.py's own `_mark` wrapper, not a stand-in --
        # calling it must produce the exact marker `_finish`'s HTTP route
        # writes.
        probe = tmp_path / "probe_state_dir"
        probe.mkdir()
        seen["mark_finished"](probe)
        assert (probe / _FINISHED_MARKER).exists()
    finally:
        d.stop()
        # stop() must join the sweep thread, same as it already joins the
        # HTTP server's -- a thread left running after stop() would keep
        # calling a monkeypatched function that outlives this test.
        assert d._sweep_thread is not None
        assert not d._sweep_thread.is_alive()


def test_supersede_ends_the_older_session_of_the_same_kind_and_cwd(call):
    _, older = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "Old"})
    _, newer = call("POST", "/api/sessions",
                    {"kind": "annotate", "cwd": "/p", "title": "New", "supersede": True})
    _, poll_older = call("GET", f"/s/{older['sid']}/poll")
    _, poll_newer = call("GET", f"/s/{newer['sid']}/poll")
    assert poll_older["finished"] is True
    assert poll_newer["finished"] is False


def test_supersede_leaves_other_kinds_and_cwds_alone(call):
    # Supersede replaces a per-skill setting where one client (annotate) ends
    # its older sessions and another (deck) deliberately does not. Scoping it
    # too broadly would silently end a user's unrelated work.
    _, other_kind = call("POST", "/api/sessions", {"kind": "deck", "cwd": "/p", "title": "D"})
    _, other_cwd = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/q", "title": "Q"})
    call("POST", "/api/sessions",
        {"kind": "annotate", "cwd": "/p", "title": "New", "supersede": True})
    _, poll_kind = call("GET", f"/s/{other_kind['sid']}/poll")
    _, poll_cwd = call("GET", f"/s/{other_cwd['sid']}/poll")
    assert poll_kind["finished"] is False
    assert poll_cwd["finished"] is False


def test_an_unknown_session_is_a_404(call):
    assert call("GET", "/s/does-not-exist/poll")[0] == 404


def test_a_mismatched_contract_is_426_and_names_the_old_side(call):
    status, body = call("GET", "/health", headers={CONTRACT_HEADER: "99"})
    assert status == 426
    assert "daemon" in body


def test_a_matching_contract_passes(call):
    assert call("GET", "/health", headers={CONTRACT_HEADER: str(CONTRACT)})[0] == 200


def test_scope_all_lists_every_kind(call):
    call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/a", "title": "A"})
    call("POST", "/api/sessions", {"kind": "deck", "cwd": "/b", "title": "B"})
    _, rows = call("GET", "/api/sessions?scope=all")
    assert {r["kind"] for r in rows} == {"annotate", "deck"}


def test_scope_all_rows_carry_watcher_seen_at_so_the_list_can_tell_live_from_watched(daemon, call):
    """`state: "live"` only ever meant "not finished/cancelled" -- it cannot
    tell a reader whether a Claude Code session is actually watching for a
    comment. The list view used to have no way to ask, and rendered every
    live session identically regardless. This is the same raw fact `/poll`
    already reports per-session (see test_unfinish_clears_the_stale_watcher_
    heartbeat), exposed here too so the list doesn't need one request per row."""
    from webcompanion.commands import watch

    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})
    sid = s["sid"]
    _, rows = call("GET", "/api/sessions?scope=all")
    assert next(r for r in rows if r["sid"] == sid)["watcher_seen_at"] is None

    state_dir = daemon.registry.lookup(sid)["state_dir"]
    watch.beat(state_dir)
    _, rows = call("GET", "/api/sessions?scope=all")
    assert next(r for r in rows if r["sid"] == sid)["watcher_seen_at"] is not None


def test_whoami_reports_writable_on_loopback(call):
    _, body = call("GET", "/api/whoami")
    assert body["writable"] is True


def test_concurrent_creates_get_distinct_slugs(call):
    out = []
    def create():
        out.append(call("POST", "/api/sessions",
                        {"kind": "annotate", "cwd": "/p", "title": "Same"})[1]["slug"])
    ts = [threading.Thread(target=create) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(set(out)) == 6, f"slug collision under concurrency: {out}"


def test_the_server_is_threaded(daemon):
    from http.server import ThreadingHTTPServer
    assert isinstance(daemon._httpd, ThreadingHTTPServer)
    assert daemon._httpd.daemon_threads is True


def test_there_is_no_idle_shutdown(daemon):
    # Under a KeepAlive supervisor an idle shutdown becomes a daily restart
    # that drops every open SSE stream, and the browser runtime has no
    # reconnect logic. This checks the actual absence of the mechanism, not
    # a docstring's wording about it.
    import inspect
    import webcompanion.server as srv
    source = inspect.getsource(srv)
    assert "shutdown_after" not in source
    assert "threading.Timer" not in source
    assert "idle_timeout" not in source
    assert "idle-timeout" not in source


# ── an ambiguous slug is 409 with the candidates, never 404 ──────────────

def test_a_slug_used_by_three_kinds_answers_409_naming_them(call, tmp_path):
    """Real in the user's own data: `montblanc` exists in three kinds.

    Slugs are unique WITHIN a kind by design, so this is not a collision to
    prevent -- it is one to answer. `resolve` returns None for it, which
    surfaced as `404 no such session`: a status that reads as "it is gone"
    about something that exists three times over.
    """
    for kind in ("annotate", "deck", "dataflow"):
        call("POST", "/api/sessions",
             {"kind": kind, "cwd": str(tmp_path), "slug": "montblanc"})

    status, body = call("GET", "/s/montblanc/items")
    assert status == 409
    assert "annotate" in body and "deck" in body and "dataflow" in body
    assert "?kind=" in body


def test_the_kind_query_disambiguates_a_shared_slug(call, tmp_path):
    ids = {}
    for kind in ("annotate", "deck"):
        _, created = call("POST", "/api/sessions",
                          {"kind": kind, "cwd": str(tmp_path), "slug": "montblanc"})
        ids[kind] = created["sid"]
    call("PUT", f"/s/{ids['deck']}/items/only-in-deck", {"text": "x"})

    status, body = call("GET", "/s/montblanc/items?kind=deck")
    assert status == 200
    assert set(body) == {"only-in-deck"}

    assert call("GET", "/s/montblanc/items?kind=annotate")[1] == {}


def test_an_unambiguous_slug_still_resolves_without_a_kind(call, tmp_path):
    """The negative control: 409 must not become the answer for every
    slug."""
    call("POST", "/api/sessions",
         {"kind": "annotate", "cwd": str(tmp_path), "slug": "solo"})
    assert call("GET", "/s/solo/items")[0] == 200


def test_a_slug_nobody_uses_is_still_404(call):
    status, body = call("GET", "/s/never-existed/items")
    assert status == 404
    assert "no such session" in body


# ── a session row with no cwd ────────────────────────────────────────────

def test_an_item_in_a_session_with_no_cwd_is_400_not_a_500(daemon, call, tmp_path):
    """`dirs["_cwd"]` raised KeyError inside the handler for a malformed
    row -- a 500 with a traceback for what is bad input. And an EMPTY _cwd
    was worse than an error: Path("").resolve() is the daemon's own cwd
    ("/" under launchd), and is_relative_to("/") is true for every path on
    the machine, so anchor containment silently passed for anything the
    daemon could read."""
    _, created = call("POST", "/api/sessions",
                      {"kind": "annotate", "cwd": str(tmp_path)})
    sid = created["sid"]
    call("PUT", f"/s/{sid}/items/a", {"text": "x"})
    daemon.registry.lookup(sid)["_cwd"] = ""

    status, body = call("GET", f"/s/{sid}/items/a")
    assert status == 400
    assert "workspace root" in body


def test_an_empty_root_refuses_every_code_anchor(tmp_path):
    """The containment check itself, below the route: an empty root must
    resolve nothing, not everything."""
    from webcompanion import anchors

    body = {"code": [{"file": "etc/passwd", "line": 1, "snippet": "root:"}]}
    for root in ("", "   ", None):
        resolved = anchors.resolve_all(body, root)
        assert resolved and resolved[0]["status"] == "refused"
        assert "no workspace root" in resolved[0]["message"]


# ── ending a session ─────────────────────────────────────────────────────

def test_supersede_leaves_a_session_that_already_ended_as_it_was(daemon, call):
    """Marking it again called a cancelled session finished, and restarted the
    retention clock of every old session at each new push."""
    _, cancelled = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p"})
    _, finished = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p"})
    call("POST", f"/s/{cancelled['sid']}/api/cancel")
    call("POST", f"/s/{finished['sid']}/api/finish")
    marker = Path(daemon.registry.lookup(finished["sid"])["state_dir"]) / "finished"
    before = marker.stat().st_mtime_ns, marker.stat().st_ino

    call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "supersede": True})

    assert call("GET", f"/s/{cancelled['sid']}/poll")[1]["finished"] is False
    assert (marker.stat().st_mtime_ns, marker.stat().st_ino) == before


def test_two_pages_ending_a_session_at_once_wake_claude_once(daemon, call, monkeypatch):
    from webcompanion import server, wake
    woken = []
    monkeypatch.setattr(wake, "send", lambda *a, **kw: woken.append(kw["what"]))
    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p",
                                          "claude_session_id": "0000aaaa-0000"})
    real = server._is_terminal

    def slow(state_dir):
        answer = real(state_dir)
        threading.Event().wait(0.3)
        return answer
    monkeypatch.setattr(server, "_is_terminal", slow)
    ts = [threading.Thread(target=call, args=("POST", f"/s/{s['sid']}/api/{verb}"))
          for verb in ("finish", "cancel")]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(woken) == 1, woken


def test_a_marker_file_that_is_not_text_reads_as_no_watcher(daemon, call):
    _, s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p"})
    state_dir = Path(daemon.registry.lookup(s["sid"])["state_dir"])
    (state_dir / "watcher_heartbeat").write_bytes(b"\xff\xfe\x00")
    status, poll = call("GET", f"/s/{s['sid']}/poll")
    assert status == 200 and poll["watcher_seen_at"] is None


def test_the_daemon_boots_when_the_registry_cannot_be_written(tmp_path, monkeypatch):
    """A full disk: the same rule as the startup sweep. A daemon that cannot
    write is better than launchd starting one that dies, for ever."""
    def full(self):
        raise OSError(28, "No space left on device")
    cfg = Config(port=0, token=mint_token(), bind="127.0.0.1", workspace_root=tmp_path / "ws")
    d = Daemon(cfg, state_root=tmp_path / "state")
    monkeypatch.setattr(type(d.registry), "persist", full)
    d.start()
    try:
        assert raw_call(d, "GET", "/health")[0] == 200
        marker = json.loads((tmp_path / "state" / "startup_sweep_failed.json").read_text())
        assert "No space left" in marker["error"]
    finally:
        d.stop()


def test_the_daemon_listens_on_ipv6_loopback(tmp_path):
    try:
        with socket.socket(socket.AF_INET6) as s:
            s.bind(("::1", 0))
    except OSError:
        pytest.skip("no IPv6 loopback on this machine")
    d = Daemon(Config(port=0, token=mint_token(), bind="::1", workspace_root=tmp_path / "ws"),
               state_root=tmp_path / "state")
    d.start()
    try:
        assert d.url.startswith("http://[::1]:")
        assert raw_call(d, "POST", "/api/sessions", {"kind": "deck", "cwd": "/p"})[0] == 201
    finally:
        d.stop()
