from __future__ import annotations

import urllib.request

from webcompanion.config import Config, mint_token
from webcompanion.server import Daemon

from conftest import raw_call

def test_the_runtime_is_served_by_the_daemon(call):
    status, body = call("GET", "/_wc/core.js")
    assert status == 200
    assert "WebCompanion" in body


def test_the_shell_page_loads_the_runtime_and_the_registered_entry(tmp_path, call):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "app.js").write_text("console.log('renderer')")
    s = call("POST", "/api/sessions",
             {"kind": "annotate", "cwd": "/p", "title": "T"})[1]
    assert call("POST", f"/s/{s['sid']}/api/assets",
                {"static_root": str(bundle), "entry": "app.js"})[0] == 200
    status, html = call("GET", f"/s/{s['sid']}/")
    assert status == 200
    assert "/_wc/core.js" in html
    assert "assets/app.js" in html


def test_a_client_registers_its_own_renderer_and_it_is_served(tmp_path, call):
    bundle = tmp_path / "bundle"
    (bundle / "sub").mkdir(parents=True)
    (bundle / "app.js").write_text("console.log('renderer')")
    (bundle / "sub" / "style.css").write_text("body{}")
    s = call("POST", "/api/sessions",
             {"kind": "annotate", "cwd": "/p", "title": "T"})[1]
    assert call("POST", f"/s/{s['sid']}/api/assets",
                {"static_root": str(bundle)})[0] == 200
    assert call("GET", f"/s/{s['sid']}/assets/app.js")[1] == "console.log('renderer')"
    assert call("GET", f"/s/{s['sid']}/assets/sub/style.css")[0] == 200


def test_assets_cannot_escape_the_registered_root(tmp_path, call):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (tmp_path / "secret.txt").write_text("password")
    s = call("POST", "/api/sessions",
             {"kind": "annotate", "cwd": "/p", "title": "T"})[1]
    call("POST", f"/s/{s['sid']}/api/assets", {"static_root": str(bundle)})
    assert call("GET", f"/s/{s['sid']}/assets/../secret.txt")[0] in (403, 404)


def test_a_session_with_no_registered_renderer_still_serves_a_shell(call):
    s = call("POST", "/api/sessions",
             {"kind": "annotate", "cwd": "/p", "title": "T"})[1]
    status, html = call("GET", f"/s/{s['sid']}/")
    assert status == 200
    assert "/_wc/core.js" in html


def test_a_registered_renderer_survives_a_daemon_restart(tmp_path):
    # The exact analogue of test_finished_survives_a_daemon_restart in
    # tests/test_server_sessions.py: registration was kept in a server-side
    # dict, so an upgrade-triggered restart of the always-on daemon made
    # every open browser tab 404 its own stylesheet and script, with no
    # visible cause. Verified by exact reproduction before the fix:
    #   register assets:      200
    #   serve before restart: (200, "console.log(1)")
    #   serve AFTER restart : (404, "no renderer registered for this session")
    cfg = Config(port=0, token=mint_token(), bind="127.0.0.1",
                 workspace_root=tmp_path / "ws")
    state_root = tmp_path / "state"
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "app.js").write_text("console.log(1)")

    d1 = Daemon(cfg, state_root=state_root)
    d1.start()
    try:
        _, s = raw_call(d1, "POST", "/api/sessions",
                        {"kind": "annotate", "cwd": "/p", "title": "T"})
        assert raw_call(d1, "POST", f"/s/{s['sid']}/api/assets",
                        {"static_root": str(bundle)})[0] == 200
        assert raw_call(d1, "GET", f"/s/{s['sid']}/assets/app.js") == (200, "console.log(1)")
    finally:
        d1.stop()

    d2 = Daemon(cfg, state_root=state_root)
    d2.start()
    try:
        assert raw_call(d2, "GET", f"/s/{s['sid']}/assets/app.js") == (200, "console.log(1)")
    finally:
        d2.stop()


def test_a_registered_entry_cannot_inject_script_into_the_shell_page(tmp_path, call):
    """Stored XSS. `entry` was interpolated raw into
    `<script src="assets/%s">`, two lines below a `title` that IS escaped.

    The payload closes the attribute and the tag and opens its own. It lands
    on the daemon's origin, which is where the browser runtime keeps the
    write token in sessionStorage -- so this is credential theft, not just a
    defaced page.
    """
    static_root = tmp_path / "static"
    static_root.mkdir()
    payload = '"></script><script>alert(document.domain)</script><script src="x'

    status, _ = call("POST", "/api/sessions",
                     {"kind": "annotate", "cwd": str(tmp_path), "title": "t"})
    _, created = call("POST", "/api/sessions",
                      {"kind": "annotate", "cwd": str(tmp_path), "title": "t"})
    sid = created["sid"]
    call("POST", f"/s/{sid}/api/assets",
         {"static_root": str(static_root), "entry": payload})

    _, html = call("GET", f"/s/{sid}/")
    assert "<script>alert(document.domain)</script>" not in html
    assert "&lt;/script&gt;" in html and "&quot;" in html
    assert html.count("<script") == html.count("</script>")


def test_every_page_links_a_png_icon_for_home_screen_links(call, daemon):
    # Chrome on Android makes a home-screen link's icon only from a PNG: with the
    # SVG favicon alone, a journey link showed a grey square (13 November 2026).
    s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})[1]
    for page in (f"/s/{s['sid']}/", "/"):
        html = call("GET", page)[1]
        assert '<link rel="apple-touch-icon" href="/_wc/icon.png">' in html
    with urllib.request.urlopen(daemon.url + "/_wc/icon.png", timeout=5) as r:
        assert r.status == 200
        assert r.read(8) == b"\x89PNG\r\n\x1a\n"


def test_a_renderers_html_page_gets_the_icon_and_is_never_cached(tmp_path, call, daemon):
    # The journey canvas is the renderer's own index.html, and a home-screen link to a journey lands there.
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "index.html").write_text("<html><head><title>Canvas</title></head><body></body></html>")
    s = call("POST", "/api/sessions", {"kind": "journey", "cwd": "/p", "title": "T"})[1]
    call("POST", f"/s/{s['sid']}/api/assets", {"static_root": str(bundle)})
    with urllib.request.urlopen(daemon.url + f"/s/{s['sid']}/assets/index.html", timeout=5) as r:
        assert r.headers["Cache-Control"] == "no-cache"
        html = r.read().decode()
    assert html.count('<link rel="apple-touch-icon" href="/_wc/icon.png">') == 1
    assert html.index("/_wc/icon.png") < html.index("</head>")


def test_a_session_page_links_a_full_screen_manifest(call):
    import json
    s = call("POST", "/api/sessions",
             {"kind": "annotate", "cwd": "/p", "title": "Pad"})[1]
    status, html = call("GET", f"/s/{s['sid']}/")
    assert status == 200
    assert 'rel="manifest" href="manifest.webmanifest"' in html
    status, body = call("GET", f"/s/{s['sid']}/manifest.webmanifest")
    assert status == 200
    m = body if isinstance(body, dict) else json.loads(body)
    assert m["display"] == "fullscreen"
    assert m["start_url"] == m["scope"] == f"/s/{s['sid']}/"
    assert m["name"] == "Pad"
    assert m["icons"][0]["src"] == "/_wc/icon.png"


def test_a_page_file_the_session_lacks_comes_from_the_package(tmp_path, call):
    """Fonts, vz.css and wc-boot.js are carried by the package: a session's own file wins, any other is served."""
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "vz.css").write_text("/* the session's own */")
    s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})[1]
    call("POST", f"/s/{s['sid']}/api/assets", {"static_root": str(bundle)})
    assert call("GET", f"/s/{s['sid']}/assets/vz.css")[1] == "/* the session's own */"
    status, body = call("GET", f"/s/{s['sid']}/assets/wc-boot.js")
    assert status == 200 and body
    assert call("GET", f"/s/{s['sid']}/assets/vendor/speech-sdk.min.js")[0] == 200
    assert call("GET", f"/s/{s['sid']}/assets/no-such-file.js")[0] == 404
    assert call("GET", f"/s/{s['sid']}/assets/../shared/__init__.py")[0] in (403, 404)


def test_a_session_with_no_renderer_still_gets_the_package_page_files(call):
    s = call("POST", "/api/sessions", {"kind": "annotate", "cwd": "/p", "title": "T"})[1]
    assert call("GET", f"/s/{s['sid']}/assets/vz-reveal.js")[0] == 200
    assert call("GET", f"/s/{s['sid']}/assets/app.js")[0] == 404
