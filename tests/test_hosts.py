"""Which host names a request may come in under (DNS rebinding)."""
from __future__ import annotations

import http.client
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from webcompanion import config as cfgmod
from webcompanion import gate, hosts


class FakeHandler:
    def __init__(self, **headers):
        self.headers = headers


def _known(allowed=(), answers=(), clock=None):
    """KnownHosts over a stand-in for `@devdomains url`; `.asked` counts the calls."""
    left = list(answers)

    def lookup():
        known.asked += 1
        return left.pop(0) if left else ""

    known = hosts.KnownHosts(allowed, lookup=lookup, clock=clock or (lambda: 0.0))
    known.asked = 0
    return known


@pytest.mark.parametrize("host", [
    "", "localhost", "localhost:3080", "LocalHost:3080", "localhost.", "app.localhost:3080",
    "127.0.0.1:3080", "[::1]:3080", "192.0.2.7:3080", "[2001:db8::1]"])
def test_a_local_name_an_address_or_no_host_passes_without_a_lookup(host):
    known = _known()
    assert known.admits(host) is True
    assert known.asked == 0


@pytest.mark.parametrize("name", ["Laptop", "laptop.example.org", "laptop.local:3080", "laptop"])
def test_this_computers_own_name_passes(monkeypatch, name):
    monkeypatch.setattr(socket, "gethostname", lambda: "Laptop.example.org")
    assert _known().admits(name) is True


@pytest.mark.parametrize("host", [
    "evil.example", "evil.example:3080", "localhost.evil.example", "127.0.0.1.evil.example",
    "notlocalhost", "[", "[::1", "a b", "evil.example:port", "@"])
def test_any_other_name_is_refused(host):
    assert _known().admits(host) is False


@pytest.mark.parametrize("entry", ["wc.example.org", "WC.example.org:8443", "https://wc.example.org/"])
def test_a_name_on_the_list_passes_however_it_is_written(entry):
    known = _known([entry])
    assert known.admits("wc.example.org") is True
    assert known.admits("Wc.Example.org:3080") is True
    assert known.admits("other.example.org") is False


def test_the_devdomains_name_passes_and_is_asked_for_once():
    known = _known(answers=["https://wc.example.org"])
    assert known.admits("wc.example.org") is True
    assert known.admits("wc.example.org:443") is True
    assert known.admits("evil.example") is False
    assert known.asked == 1


def test_an_empty_devdomains_answer_is_asked_again_but_not_by_every_request():
    now = [0.0]
    known = _known(answers=["", "https://wc.example.org"], clock=lambda: now[0])
    assert known.admits("wc.example.org") is False
    assert known.admits("wc.example.org") is False
    assert known.asked == 1
    now[0] = hosts.RETRY_SECONDS
    assert known.admits("wc.example.org") is True
    assert known.asked == 2


def test_check_host_says_the_refused_name_and_the_setting():
    ok, message = gate.check_host(FakeHandler(Host="evil.example:3080"), _known(), "secret")
    assert ok is False
    assert "evil.example:3080" in message
    assert '"allowed_hosts"' in message and "config.json" in message
    assert gate.check_host(FakeHandler(), _known(), "secret") == (True, "")


# ── the lookup itself ───────────────────────────────────────────────────

def test_the_service_finds_devdomains_and_what_it_runs_outside_its_path(tmp_path, monkeypatch):
    # A service's PATH is /usr/bin:/bin: neither the command nor the node it runs is on it.
    home = tmp_path / "home"
    (home / ".local/bin").mkdir(parents=True)
    for name, line in (("@devdomains", "exec helper"), ("helper", "echo https://wc.example.org")):
        tool = home / ".local/bin" / name
        tool.write_text("#!/bin/sh\n%s\n" % line)
        tool.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert hosts.devdomains_lookup() == "https://wc.example.org"


def test_no_devdomains_at_all_is_an_empty_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "nobody"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert hosts.devdomains_lookup() == ""


# ── the setting ─────────────────────────────────────────────────────────

def test_allowed_hosts_is_read_and_survives_a_write(tmp_path):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"allowed_hosts": ["wc.example.org", 7, " "]}))
    cfg = cfgmod.load(p)
    assert cfg.allowed_hosts == ["wc.example.org"]
    cfgmod.write(cfg, p)
    assert cfgmod.load(p).allowed_hosts == ["wc.example.org"]


@pytest.mark.parametrize("value", [None, "wc.example.org", {}, 3])
def test_allowed_hosts_that_is_not_a_list_is_none_at_all(tmp_path, value):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"allowed_hosts": value}))
    assert cfgmod.load(p).allowed_hosts == []


# ── on the daemon ───────────────────────────────────────────────────────

@pytest.fixture
def named(daemon):
    """The test daemon, whose devdomains name is wc.example.org."""
    daemon.hosts = hosts.KnownHosts((), lookup=lambda: "https://wc.example.org")
    return daemon


def _ask(addr, method, path, host, headers=None):
    conn = http.client.HTTPConnection(addr[0], addr[1], timeout=5)
    try:
        conn.request(method, path, headers={"Host": host, **(headers or {})})
        answer = conn.getresponse()
        return answer.status, answer.read().decode()
    finally:
        conn.close()


@pytest.mark.parametrize("method,path", [
    ("GET", "/"), ("GET", "/health"), ("GET", "/api/whoami"), ("GET", "/api/sessions?scope=all"),
    ("POST", "/api/sessions"), ("PUT", "/s/x/items/a"), ("PATCH", "/s/x/items"), ("DELETE", "/s/x/")])
def test_a_rebound_page_is_refused_on_every_route_with_no_origin_header(named, method, path):
    status, text = _ask(named._httpd.server_address, method, path, "evil.example:3080",
                        {"Sec-Fetch-Site": "same-origin"})
    assert status == 403
    assert "evil.example:3080" in text and "allowed_hosts" in text


def test_a_valid_token_passes_under_any_name_and_a_wrong_one_does_not(named):
    # A page that rebound its name has no way to know the token.
    def whoami(token):
        return _ask(named._httpd.server_address, "GET", "/api/whoami", "evil.example",
                    {gate.WRITE_TOKEN_HEADER: token})[0]
    assert whoami(named.cfg.token) == 200
    assert whoami("wrong") == 403
    assert whoami("") == 403
    named.cfg.token = ""
    assert whoami("") == 403


def test_the_list_in_the_config_reaches_the_daemon(tmp_path):
    from webcompanion.server import Daemon
    d = Daemon(cfgmod.Config(port=0, allowed_hosts=["wc.example.org"]), state_root=tmp_path / "state")
    assert d.hosts.admits("wc.example.org") is True


def test_the_owner_passes_through_a_proxy_on_the_devdomains_name(named):
    """A browser on https://wc.example.org, through a proxy that keeps the Host it was sent."""
    daemon_addr = named._httpd.server_address

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            status, text = _ask(daemon_addr, "GET", self.path, self.headers["Host"], {
                k: v for k, v in self.headers.items() if k in ("Origin", "Sec-Fetch-Site")})
            self.send_response(status)
            self.end_headers()
            self.wfile.write(text.encode())

    proxy = ThreadingHTTPServer(("127.0.0.1", 0), Proxy)
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    try:
        browser = {"Origin": "https://wc.example.org", "Sec-Fetch-Site": "same-origin"}
        assert _ask(proxy.server_address, "GET", "/api/whoami", "wc.example.org", browser) \
            == (200, '{"writable": true}')
        assert _ask(proxy.server_address, "GET", "/api/whoami", "evil.example", browser)[0] == 403
    finally:
        proxy.shutdown()
        proxy.server_close()
        thread.join(timeout=5)
