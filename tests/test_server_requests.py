"""Requests as they arrive on the wire: bodies, errors, connections. Raw
sockets, because urllib sends nothing odd and closes after every request."""
from __future__ import annotations

import http.client
import json
import os
import socket
import struct
import time

import pytest


def _port(daemon) -> int:
    return int(daemon.url.rsplit(":", 1)[1])


def _raw(daemon, data: bytes, *, wait: float = 1.0, half_close: bool = False) -> bytes:
    """Everything the daemon sends back; `<OPEN>` at the end when it kept the
    connection, `<EOF>` when it closed it."""
    with socket.create_connection(("127.0.0.1", _port(daemon)), timeout=5) as s:
        s.sendall(data)
        if half_close:
            s.shutdown(socket.SHUT_WR)
        s.settimeout(wait)
        out = b""
        try:
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    return out + b"<EOF>"
                out += chunk
        except socket.timeout:
            return out + b"<OPEN>"
        except ConnectionError:
            return out + b"<EOF>"


def _request(method: str, path: str, body: bytes = b"", **headers) -> bytes:
    lines = [f"{method} {path} HTTP/1.1", "Host: 127.0.0.1", f"Content-Length: {len(body)}"]
    lines += [f"{k.replace('_', '-')}: {v}" for k, v in headers.items()]
    return "\r\n".join(lines).encode() + b"\r\n\r\n" + body


def _session(call, **more):
    return call("POST", "/api/sessions",
                {"kind": "annotate", "cwd": "/p", "title": "T", **more})[1]["sid"]


# ── a body nobody read is never the next request ────────────────────────

def test_a_refused_requests_body_is_never_run_as_the_next_request(daemon, call):
    """A page on any site can POST text here from the owner's own machine. It
    is refused for its Origin; the body it carried must not then run as a
    request with no Origin at all."""
    inner = _request("POST", "/api/sessions", b'{"kind":"planted","cwd":"/x"}')
    answer = _raw(daemon, _request("POST", "/api/sessions", inner,
                                   Origin="http://evil.example",
                                   Sec_Fetch_Site="cross-site",
                                   Content_Type="text/plain"))
    assert answer.startswith(b"HTTP/1.1 403")
    assert answer.count(b"HTTP/1.1 ") == 1, answer
    assert call("GET", "/api/sessions?scope=all")[1] == []


@pytest.mark.parametrize("first", [
    ("POST", "/no-such-route"),
    ("GET", "/health"),
    ("POST", "/s/no-such-session/api/submit"),
])
def test_a_connection_is_usable_after_a_request_whose_body_was_not_wanted(daemon, first):
    conn = http.client.HTTPConnection("127.0.0.1", _port(daemon), timeout=5)
    try:
        conn.request(*first, body=b'{"a": 1}')
        conn.getresponse().read()
        conn.request("GET", "/api/whoami")
        answer = conn.getresponse()
        assert answer.status == 200
        assert json.loads(answer.read()) == {"writable": True}
    finally:
        conn.close()


def test_the_body_left_by_a_second_finish_is_not_the_next_request(daemon, call):
    sid = _session(call)
    two = _request("POST", f"/s/{sid}/api/finish", b"{}") * 2 + _request("GET", "/health")
    assert _raw(daemon, two).count(b"HTTP/1.1 200 OK") == 3


@pytest.mark.parametrize("header,status", [
    (b"Transfer-Encoding: chunked", b"411"),
    (b"Content-Length: abc", b"400"),
    (b"Content-Length: -4", b"400"),
    (b"Content-Length: 2\r\nContent-Length: 0", b"400"),
])
def test_a_body_of_unknown_length_is_refused_and_the_connection_closed(
        daemon, call, header, status):
    sid = _session(call)
    call("PUT", f"/s/{sid}/items/a", {"v": 1})
    answer = _raw(daemon, b"PUT /s/%s/items/a HTTP/1.1\r\nHost: localhost\r\n%s\r\n\r\n"
                          % (sid.encode(), header) + b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n",
                  wait=4)
    assert answer.startswith(b"HTTP/1.1 " + status)
    assert answer.count(b"HTTP/1.1 ") == 1 and answer.endswith(b"<EOF>")
    assert call("GET", f"/s/{sid}/items/a")[1]["body"] == {"v": 1}


def test_each_finish_on_one_connection_reads_its_own_body(daemon, call, monkeypatch):
    """`by: claude` on one session's finish was remembered for the whole
    connection, so a user's finish of the next one woke nobody."""
    from webcompanion import wake
    woken = []
    monkeypatch.setattr(wake, "send", lambda *a, **kw: woken.append(a[1]))
    ids = ["0000aaaa-0000", "0000bbbb-0000"]
    sids = [_session(call, claude_session_id=i) for i in ids]
    conn = http.client.HTTPConnection("127.0.0.1", _port(daemon), timeout=5)
    try:
        for sid, body in zip(sids, (b'{"by": "claude"}', b"{}")):
            conn.request("POST", f"/s/{sid}/api/finish", body=body)
            conn.getresponse().read()
    finally:
        conn.close()
    assert woken == [ids[1]]


# ── a body that cannot be read is refused, never taken for an empty one ──

@pytest.mark.parametrize("body", [
    b"{bad}", b"[1]", b"", b'{"v": NaN}', b'"text"', b"\xff\xfe", b"[" * 400_000])
def test_a_put_that_is_not_a_json_object_changes_nothing(daemon, call, body):
    sid = _session(call)
    call("PUT", f"/s/{sid}/items/a", {"v": 1})
    answer = _raw(daemon, _request("PUT", f"/s/{sid}/items/a", body, Connection="close"), wait=5)
    assert answer.startswith(b"HTTP/1.1 400"), answer[:200]
    assert b"JSON" in answer
    assert call("GET", f"/s/{sid}/items/a")[1] == {"body": {"v": 1}, "version": 1}


def test_a_put_cut_off_half_way_changes_nothing(daemon, call):
    sid = _session(call)
    call("PUT", f"/s/{sid}/items/a", {"v": 1})
    whole = _request("PUT", f"/s/{sid}/items/a", json.dumps({"v": "x" * 500}).encode())
    answer = _raw(daemon, whole[:-100], half_close=True)
    assert answer.startswith(b"HTTP/1.1 400")
    assert call("GET", f"/s/{sid}/items/a")[1]["body"] == {"v": 1}


def test_bad_json_is_called_bad_json(call, daemon):
    sid = _session(call)
    for method, path in (("POST", "/api/sessions"), ("PATCH", f"/s/{sid}/items"),
                         ("POST", f"/s/{sid}/api/submit"), ("POST", f"/s/{sid}/threads/a"),
                         ("POST", f"/s/{sid}/api/threads/delete"),
                         ("POST", f"/s/{sid}/api/wake-to"), ("POST", "/api/open")):
        answer = _raw(daemon, _request(method, path, b"{bad}", Connection="close"))
        assert b"not valid JSON" in answer, (path, answer)


def test_a_body_too_large_to_hold_is_a_413(daemon, call):
    sid = _session(call)
    answer = _raw(daemon, b"PUT /s/%s/items/a HTTP/1.1\r\nHost: localhost\r\n"
                          b"Content-Length: 99999999999999\r\n\r\n{}" % sid.encode(), wait=5)
    assert answer.startswith(b"HTTP/1.1 413") and answer.endswith(b"<EOF>")


# ── errors ──────────────────────────────────────────────────────────────

def test_an_error_inside_a_route_is_answered_not_dropped(daemon, call, monkeypatch, capsys):
    sid = _session(call)

    def broken(*a, **kw):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr("webcompanion.server.items.put_if", broken)
    status, body = call("PUT", f"/s/{sid}/items/a", {"v": 1})
    assert status == 500 and "OSError" in body
    assert "No space left on device" in capsys.readouterr().err, "and the log says why"


def test_an_address_that_cannot_be_parsed_is_answered(daemon, capsys):
    assert b"HTTP/1.1 500" in _raw(daemon, _request("GET", "http://[x/health"))


def test_a_client_that_leaves_is_not_an_error_in_the_log(daemon, call, capsys):
    sid = _session(call)
    call("PATCH", f"/s/{sid}/items",
         {"items": {f"a{i}": {"v": "x" * 1_000_000} for i in range(12)}})
    with socket.create_connection(("127.0.0.1", _port(daemon))) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        s.sendall(_request("GET", f"/s/{sid}/items"))
        s.recv(10)
    time.sleep(1)
    assert capsys.readouterr().err == ""


def test_a_client_that_leaves_mid_file_is_not_sent_a_404_too(daemon, call, monkeypatch):
    sid = _session(call)
    handler = daemon._httpd.RequestHandlerClass
    statuses, send = [], handler.send_response

    def send_response(self, code, message=None):
        statuses.append(code)
        send(self, code, message)

    def end_headers(self):
        raise BrokenPipeError(32, "Broken pipe")
    monkeypatch.setattr(handler, "send_response", send_response)
    monkeypatch.setattr(handler, "end_headers", end_headers)
    _raw(daemon, _request("GET", f"/s/{sid}/assets/wc-boot.js"))
    assert statuses == [200]


# ── connections ─────────────────────────────────────────────────────────

def test_the_connection_closes_after_the_session_ended(daemon, call):
    """The stream has no length, so a client that reads it to its end waits
    for the connection to close."""
    sid = _session(call)
    call("POST", f"/s/{sid}/api/finish")
    answer = _raw(daemon, _request("GET", f"/s/{sid}/stream"), wait=4)
    assert b"session-ended" in answer and answer.endswith(b"<EOF>")


def test_a_silent_connection_is_not_held_for_good(daemon, monkeypatch):
    """A phone that loses its network sends no goodbye; each one kept a thread
    and a file descriptor until the daemon restarted."""
    handler = daemon._httpd.RequestHandlerClass
    assert handler.timeout and handler.timeout > 60
    monkeypatch.setattr(handler, "timeout", 0.3)
    assert _raw(daemon, _request("GET", "/health"), wait=3).endswith(b"<EOF>")


# ── pages ───────────────────────────────────────────────────────────────

def test_a_title_cut_inside_an_emoji_still_has_a_page(call):
    sid = _session(call, title="Plan \ud83d")
    status, html = call("GET", f"/s/{sid}/")
    assert status == 200 and "<title>Plan ?</title>" in html


def test_a_page_opened_by_slug_and_kind_goes_to_an_address_that_needs_no_kind(daemon, call):
    sids = {kind: call("POST", "/api/sessions",
                       {"kind": kind, "cwd": "/p", "slug": "shared"})[1]["sid"]
            for kind in ("annotate", "deck")}
    answer = _raw(daemon, _request("GET", "/s/shared/?kind=deck"))
    assert answer.startswith(b"HTTP/1.1 302")
    assert b"Location: /s/%s/\r\n" % sids["deck"].encode() in answer
    assert call("GET", "/s/shared/?kind=deck")[0] == 200


def test_a_unique_slug_keeps_its_own_address(daemon, call):
    _session(call, slug="alone")
    assert _raw(daemon, _request("GET", "/s/alone/?kind=annotate")).startswith(b"HTTP/1.1 200")


def _headers(daemon, path):
    conn = http.client.HTTPConnection("127.0.0.1", _port(daemon), timeout=5)
    try:
        conn.request("GET", path)
        answer = conn.getresponse()
        answer.read()
        return answer.headers
    finally:
        conn.close()


def test_pages_and_scripts_are_checked_again_after_an_upgrade(daemon, call):
    sid = _session(call)
    for path in ("/", "/_wc/core.js", f"/s/{sid}/", f"/s/{sid}/assets/vz.css"):
        assert _headers(daemon, path)["Cache-Control"] == "no-cache", path


def test_a_greek_text_file_says_it_is_utf8(daemon, call, tmp_path):
    (tmp_path / "notes.txt").write_text("Καλημέρα", encoding="utf-8")
    (tmp_path / "old.html").write_bytes("Καλημέρα".encode("iso-8859-7"))
    sid = _session(call, cwd=str(tmp_path))
    call("POST", f"/s/{sid}/api/mounts", {"name": "m", "root": str(tmp_path)})
    assert _headers(daemon, f"/s/{sid}/mounts/m/notes.txt")["Content-Type"] == "text/plain; charset=utf-8"
    assert _headers(daemon, f"/s/{sid}/mounts/m/old.html")["Content-Type"] == "text/html"


def test_an_odd_file_name_is_refused_not_dropped(daemon, call, tmp_path):
    os.symlink("loop", tmp_path / "loop")
    sid = _session(call, cwd=str(tmp_path))
    call("POST", f"/s/{sid}/api/mounts", {"name": "m", "root": str(tmp_path)})
    call("POST", f"/s/{sid}/api/assets", {"static_root": str(tmp_path)})
    for name in ("a" * 300, "loop", "a%00b", "..%2f..%2fetc%2fpasswd"):
        for path in (f"assets/{name}", f"mounts/m/{name}"):
            assert call("GET", f"/s/{sid}/{path}")[0] in (403, 404), path
    assert call("POST", "/api/open", {"file": str(tmp_path / "loop")})[0] in (400, 404)
