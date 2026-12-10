import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from webcompanion import api as wc


class _FakeDaemon(BaseHTTPRequestHandler):
    """Records every request it receives; responds per FakeDaemon.script."""
    script = []  # list of (status, body_dict) popped in order, shared across a test
    seen = []    # list of (method, path, headers_dict, body_dict_or_None)

    def _handle(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b""
        body = json.loads(raw) if raw else None
        _FakeDaemon.seen.append((self.command, self.path, dict(self.headers), body))
        status, resp = _FakeDaemon.script.pop(0)
        data = json.dumps(resp).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self): self._handle()
    def do_POST(self): self._handle()
    def do_PATCH(self): self._handle()
    def do_PUT(self): self._handle()
    def do_DELETE(self): self._handle()
    def log_message(self, *a): pass  # silence per-request stderr noise


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    server = HTTPServer(("127.0.0.1", 0), _FakeDaemon)
    port = server.server_address[1]
    # shutdown() returns only once serve_forever next polls, and the default
    # interval is 0.5s: that wait was the whole cost of this file's teardowns.
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    cfg_dir = tmp_path / ".claude" / "webcompanion"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "config.json").write_text(json.dumps({"port": port, "token": "tok"}))
    monkeypatch.setattr(wc, "_CONFIG_PATH", cfg_dir / "config.json")
    _FakeDaemon.script = []
    _FakeDaemon.seen = []
    yield port
    server.shutdown()


def test_load_config_missing_raises_not_configured(tmp_path, monkeypatch):
    monkeypatch.setattr(wc, "_CONFIG_PATH", tmp_path / "nope.json")
    with pytest.raises(wc.DaemonNotConfigured):
        wc.load_config()


def test_create_or_attach_creates_when_no_slug(daemon):
    _FakeDaemon.script = [(201, {"sid": "s1", "slug": "s1", "kind": "dataflow", "url": "/s/s1/", "token": "tok"})]
    res = wc.create_or_attach("dataflow", "/repo", title="T")
    assert res == {"sid": "s1", "slug": "s1", "kind": "dataflow", "url": "/s/s1/", "token": "tok"}
    method, path, headers, body = _FakeDaemon.seen[0]
    assert method == "POST" and path == "/api/sessions"
    assert body == {"kind": "dataflow", "cwd": "/repo", "title": "T"}
    assert headers["X-Webcompanion-Contract"] == "1"
    assert headers["X-Webcompanion-Token"] == "tok"


def test_create_or_attach_sends_supersede_on_create(daemon):
    _FakeDaemon.script = [(201, {"sid": "s1", "slug": "s1", "kind": "dataflow", "url": "/s/s1/", "token": "tok"})]
    wc.create_or_attach("dataflow", "/repo", title="T", supersede=True)
    method, path, headers, body = _FakeDaemon.seen[0]
    assert method == "POST" and path == "/api/sessions"
    assert body == {"kind": "dataflow", "cwd": "/repo", "title": "T", "supersede": True}


def test_create_or_attach_omits_supersede_by_default(daemon):
    _FakeDaemon.script = [(201, {"sid": "s1", "slug": "s1", "kind": "dataflow", "url": "/s/s1/", "token": "tok"})]
    wc.create_or_attach("dataflow", "/repo", title="T")
    body = _FakeDaemon.seen[0][3]
    assert "supersede" not in body


def test_create_or_attach_does_not_send_supersede_on_attach_by_slug(daemon):
    _FakeDaemon.script = [
        (200, [{"sid": "s1", "slug": "my-slug", "kind": "dataflow"}]),
    ]
    res = wc.create_or_attach("dataflow", "/repo", slug="my-slug", supersede=True)
    assert res["sid"] == "s1"
    # Only the GET lookup happened — no POST /api/sessions body to inspect,
    # so nothing carried `supersede` onto a path that creates nothing.
    assert len(_FakeDaemon.seen) == 1
    assert _FakeDaemon.seen[0][0] == "GET"


def test_create_or_attach_attaches_by_slug(daemon):
    _FakeDaemon.script = [
        (200, [{"sid": "s1", "slug": "my-slug", "kind": "dataflow"}]),
    ]
    res = wc.create_or_attach("dataflow", "/repo", slug="my-slug")
    assert res["sid"] == "s1"
    assert _FakeDaemon.seen[0][1].startswith("/api/sessions?")


def test_create_or_attach_falls_through_to_create_when_slug_not_found(daemon):
    _FakeDaemon.script = [
        (200, []),
        (200, []),
        (201, {"sid": "s2", "slug": "my-slug", "kind": "dataflow", "url": "/s/s2/", "token": "tok"}),
    ]
    res = wc.create_or_attach("dataflow", "/repo", slug="my-slug")
    assert res["sid"] == "s2"
    assert [m for m, *_ in _FakeDaemon.seen] == ["GET", "GET", "POST"]


def test_list_sessions(daemon):
    _FakeDaemon.script = [(200, [{"sid": "s1", "slug": "s1", "kind": "interactive-review",
                                 "cwd": "/repo", "title": "T", "url": "/s/s1/"}])]
    rows = wc.list_sessions("/repo", "interactive-review")
    assert rows == [{"sid": "s1", "slug": "s1", "kind": "interactive-review",
                    "cwd": "/repo", "title": "T", "url": "/s/s1/"}]
    method, path, headers, body = _FakeDaemon.seen[0]
    assert method == "GET"
    assert path == "/api/sessions?cwd=/repo&kind=interactive-review"
    assert body is None


def test_put_items_replace(daemon):
    _FakeDaemon.script = [(200, {"ok": True})]
    wc.put_items("s1", {"__flow__": {"a": 1}}, kind="dataflow", replace=True)
    method, path, headers, body = _FakeDaemon.seen[0]
    assert method == "PATCH"
    assert path == "/s/s1/items?kind=dataflow"
    assert body == {"items": {"__flow__": {"a": 1}}, "replace": True}


def test_put_items_sends_keep_only_when_given(daemon):
    _FakeDaemon.script = [(200, {"ok": True}), (200, {"ok": True})]
    wc.put_items("s1", {"a": 1}, kind="annotate", replace=True, keep=["__holds__"])
    wc.put_items("s1", {"a": 1}, kind="annotate", replace=True)
    assert _FakeDaemon.seen[0][3] == {"items": {"a": 1}, "replace": True, "keep": ["__holds__"]}
    assert "keep" not in _FakeDaemon.seen[1][3]


def test_all_sessions_asks_for_every_scope(daemon):
    _FakeDaemon.script = [(200, [{"sid": "s1", "kind": "annotate"}])]
    assert wc.all_sessions() == [{"sid": "s1", "kind": "annotate"}]
    assert _FakeDaemon.seen[0][:2] == ("GET", "/api/sessions?scope=all")


def test_get_item_with_allow_missing_reads_a_404_as_none(daemon):
    _FakeDaemon.script = [(404, {"error": "no such item"})]
    assert wc.get_item("s1", "__progress__", allow_missing=True) is None
    assert _FakeDaemon.seen[0][:2] == ("GET", "/s/s1/items/__progress__")


def test_a_404_on_a_write_is_never_swallowed(daemon):
    _FakeDaemon.script = [(404, {"error": "no such session"})]
    with pytest.raises(wc.DaemonHTTPError) as info:
        wc.put_item("nope", "__progress__", {"steps": []})
    assert info.value.status == 404


def test_get_items(daemon):
    _FakeDaemon.script = [(200, {"__flow__": {"body": {"a": 1}, "version": 3}})]
    res = wc.get_items("s1", kind="dataflow")
    assert res == {"__flow__": {"body": {"a": 1}, "version": 3}}


def test_register_assets(daemon):
    _FakeDaemon.script = [(200, {"ok": True})]
    wc.register_assets("s1", "/some/static", "entry.js", kind="dataflow")
    method, path, headers, body = _FakeDaemon.seen[0]
    assert method == "POST" and path == "/s/s1/api/assets?kind=dataflow"
    assert body == {"static_root": "/some/static", "entry": "entry.js"}


def test_get_threads(daemon):
    _FakeDaemon.script = [(200, {"node:1": {"anchor": "node:1", "version": 1, "messages": []}})]
    res = wc.get_threads("s1", kind="dataflow")
    assert res["node:1"]["version"] == 1


def test_append_thread(daemon):
    _FakeDaemon.script = [(200, {"appended": True, "version": 2})]
    res = wc.append_thread("s1", "node:1", "hello", role="agent",
                           source_event_id="e1", kind="dataflow")
    assert res == {"appended": True, "version": 2}
    method, path, headers, body = _FakeDaemon.seen[0]
    # The anchor is percent-encoded (`:` included) before it goes into the
    # URL path — the daemon `unquote()`s this segment on its side, so the
    # round trip restores "node:1" exactly.
    assert method == "POST" and path == "/s/s1/threads/node%3A1?kind=dataflow"
    assert body == {"text": "hello", "role": "agent", "source_event_id": "e1"}


def test_append_thread_quotes_an_anchor_with_colons_and_dashes(daemon):
    # Phase 4's interactive-review anchors look like `path:R:42-58` — a shape
    # dataflow's own `node:<id>` anchors never exercise, so this has to be
    # tested directly rather than relying on dataflow's coverage.
    _FakeDaemon.script = [(200, {"appended": True, "version": 1})]
    anchor = "src/Foo.java:R:42-58"
    wc.append_thread("s1", anchor, "hello", kind="interactive-review")
    method, path, headers, body = _FakeDaemon.seen[0]
    from urllib.parse import unquote
    encoded = path.split("/threads/", 1)[1].split("?", 1)[0]
    assert unquote(encoded) == anchor
    assert encoded != anchor  # actually percent-encoded, not passed through raw


def test_delete_thread(daemon):
    _FakeDaemon.script = [(200, {"deleted": True})]
    res = wc.delete_thread("s1", "node:1", kind="dataflow")
    assert res is True
    method, path, headers, body = _FakeDaemon.seen[0]
    assert body == {"anchor": "node:1"}


def test_submit_event(daemon):
    _FakeDaemon.script = [(202, {"event_id": "evt-1"})]
    eid = wc.submit_event("s1", "node:1", "a question", kind="dataflow")
    assert eid == "evt-1"


def test_contract_mismatch_raises(daemon):
    _FakeDaemon.script = [(426, {"error": "the client speaks contract 1, this daemon speaks 2"})]
    with pytest.raises(wc.ContractMismatch):
        wc.create_or_attach("dataflow", "/repo")


def test_unreachable_daemon_raises(tmp_path, monkeypatch):
    cfg_dir = tmp_path / ".claude" / "webcompanion"
    cfg_dir.mkdir(parents=True)
    # A port nothing listens on.
    (cfg_dir / "config.json").write_text(json.dumps({"port": 1, "token": ""}))
    monkeypatch.setattr(wc, "_CONFIG_PATH", cfg_dir / "config.json")
    with pytest.raises(wc.DaemonUnreachable):
        wc.create_or_attach("dataflow", "/repo")


# ---- wake by message (webcompanion's wake.py) ------------------------------

CLAUDE_SID = "0f4b8c1e-2d3a-4b5c-8d9e-112233445566"


def test_wake_to_names_this_claude_session_and_returns_the_listener(daemon, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", CLAUDE_SID)
    _FakeDaemon.script = [(200, {"ok": True, "listener": {"via": "message", "member": True, "alive": True}})]
    got = wc.wake_to("260101-000000-0123456789abcdef", kind="walkthrough")
    assert got == {"via": "message", "member": True, "alive": True}
    method, path, _, body = _FakeDaemon.seen[0]
    assert (method, path) == ("POST", "/s/260101-000000-0123456789abcdef/api/wake-to?kind=walkthrough")
    assert body == {"claude_session_id": CLAUDE_SID}


def test_wake_to_never_asks_a_session_to_join_the_fleet(daemon, monkeypatch):
    # `fleet join` was removed on 7 December 2026; an older daemon's `member: false` is passed on without a note
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", CLAUDE_SID)
    _FakeDaemon.script = [(200, {"listener": {"via": "message", "member": False, "alive": False}})]
    assert wc.wake_to("s", kind="deck") == {"via": "message", "member": False, "alive": False}


def test_wake_to_with_no_session_id_or_an_old_daemon_says_so_and_does_not_fail(daemon, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert "CLAUDE_CODE_SESSION_ID" in wc.wake_to("s", kind="deck")["note"]
    assert _FakeDaemon.seen == []
    _FakeDaemon.script = [(404, {"error": "not found"})]
    assert "install-service" in wc.wake_to("s", kind="deck", claude_session_id=CLAUDE_SID)["note"]


def test_finish_session_says_the_end_is_claudes_own(daemon):
    _FakeDaemon.script = [(200, {"ok": True})]
    wc.finish_session("s", "deck")
    assert _FakeDaemon.seen[0][3] == {"by": "claude"}


def test_the_wire_contract_is_the_packages_own():
    import webcompanion
    assert wc.CONTRACT == webcompanion.CONTRACT


def test_run_cli_reports_a_daemon_error_in_one_line(capsys):
    def boom():
        raise wc.DaemonUnreachable("down")
    assert wc.run_cli("prog", boom) == (None, wc.EXIT_FAILURE)
    assert capsys.readouterr().err == "prog: down\n"


# ---- the config as the daemon reads it, and failures that stay DaemonErrors --

def _config(tmp_path, monkeypatch, **cfg):
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps(cfg))
    monkeypatch.setattr(wc, "_CONFIG_PATH", p)


def test_a_config_without_a_usable_port_means_the_daemons_default(tmp_path, monkeypatch):
    for cfg in ({}, {"port": "4000"}, {"port": 99999}):
        _config(tmp_path, monkeypatch, **cfg)
        assert wc.load_config()["port"] == 3080


def test_a_config_that_is_no_object_is_invalid(tmp_path, monkeypatch):
    for raw in ("[]", "", "{", "3"):
        p = tmp_path / "cfg.json"
        p.write_text(raw)
        monkeypatch.setattr(wc, "_CONFIG_PATH", p)
        with pytest.raises(wc.DaemonConfigInvalid):
            wc.load_config()


def test_a_call_goes_to_the_address_the_daemon_is_bound_to():
    for bind, url in (("127.0.0.1", "http://127.0.0.1:9"), ("0.0.0.0", "http://127.0.0.1:9"),
                      ("", "http://127.0.0.1:9"), ("192.0.2.5", "http://192.0.2.5:9"),
                      ("::1", "http://[::1]:9"), ("::", "http://[::1]:9")):
        assert wc._base_url({"port": 9, "bind": bind}) == url
        assert wc._config.daemon_url(bind, 9) == url
    assert wc._base_url({"port": 9}) == "http://127.0.0.1:9"


def test_the_shared_password_is_sent_when_the_config_names_no_token(daemon, tmp_path, monkeypatch):
    home = tmp_path / "h"
    (home / ".config").mkdir(parents=True)
    (home / ".config" / "shared-token").write_text("κωδικός")
    monkeypatch.setenv("HOME", str(home))
    _config(tmp_path, monkeypatch, port=daemon, token="")
    _FakeDaemon.script = [(200, [])]
    wc.list_sessions("/x", "deck")
    sent = {k.lower(): v for k, v in _FakeDaemon.seen[0][2].items()}
    assert sent["x-webcompanion-token"].encode("latin-1").decode() == "κωδικός"


def test_a_proxy_never_sees_a_call_to_the_daemon(daemon, monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    # urlopen keeps its first opener, built before this test set the proxy.
    monkeypatch.setattr("urllib.request._opener", None)
    _FakeDaemon.script = [(200, [])]
    assert wc.list_sessions("/x", "deck") == []


def test_an_error_answer_cut_short_is_still_a_daemon_error(monkeypatch):
    import socket
    srv = socket.create_server(("127.0.0.1", 0))

    def serve():
        conn, _ = srv.accept()
        conn.recv(65536)
        conn.sendall(b"HTTP/1.1 500 Oops\r\nContent-Length: 500\r\n\r\ncut")
        conn.close()
    threading.Thread(target=serve, daemon=True).start()
    with pytest.raises(wc.DaemonHTTPError):
        wc.request("GET", "/x", cfg={"port": srv.getsockname()[1]})
    srv.close()


def test_a_session_id_with_odd_characters_is_quoted(daemon):
    _FakeDaemon.script = [(404, {}), (404, {})]
    for sid in ("my plan", "σχέδιο"):
        with pytest.raises(wc.DaemonHTTPError):
            wc.get_items(sid, kind="deck")
    assert _FakeDaemon.seen[0][1] == "/s/my%20plan/items?kind=deck"


def test_wake_to_a_session_that_is_gone_does_not_blame_the_daemon(daemon, monkeypatch):
    monkeypatch.setattr(_FakeDaemon, "script", [(404, "no such session")])
    with pytest.raises(wc.DaemonHTTPError):
        wc.wake_to("gone", kind="deck", claude_session_id=CLAUDE_SID)
