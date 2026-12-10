"""The daemon's own pages (core.js, index.html) run under node in the stand-in DOM, against a daemon played by hand."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import webcompanion
from webcompanion import testing

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
HERE = Path(__file__).resolve().parent
STATIC = Path(webcompanion.__file__).resolve().parent / "static"

CORE = """
const seen = [];
const core = (opts = {}) => {
  open(opts);
  setBody('<body><main><p id="a" data-wc-anchor="a">A</p><p id="b" data-wc-anchor="b">B</p></main></body>');
  run(STATIC + "/core.js");
  window.WebCompanion.init({ onDelta: (d) => seen.push(`${d.kind} ${d.anchor ?? d.event_id} ${d.version}${d.initial ? " initial" : ""}`) });
};
const box = () => document.querySelector(".wc-composer-text");
const type = (t) => { box().value = t; box().dispatchEvent(new ShimEvent("input", { bubbles: true })); };
const last = () => streams[streams.length - 1];
daemon["/api/whoami"] = { writable: true };
daemon.poll = { items: {}, threads: {}, acked: [] };
"""

INDEX = """
const index = (opts = {}) => {
  open({ path: "/", ...opts });
  setBody(readFileSync(STATIC + "/index.html", "utf8"));
  vm.runInThisContext("(function(){" + inline(STATIC + "/index.html") + "})()", "index.html");
};
const row = (sid) => ({ sid, kind: "walk", state: "live", title: sid, url: "/s/" + sid + "/", cwd: "/w" });
const list = (rows) => { daemon["/api/sessions?scope=all"] = rows; };
"""


def page(body):
    prog = (f"import {{ readFileSync }} from 'node:fs'; import vm from 'node:vm';\n"
            f"import * as kit from {json.dumps((HERE / 'page_scripts.mjs').as_uri())};\n"
            "const { settle, advance, setBody, document, ShimEvent, streams, daemon, asked, open, pass, run, inline, done, storage } = kit;\n"
            f"const STATIC = {json.dumps(str(STATIC))};\n{body}")
    r = subprocess.run(["node", "--input-type=module", "-e", prog], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "WC_SHIM": str(testing.DOM_SHIM)})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ---- the stream ------------------------------------------------------------------------------------

def test_the_stream_comes_back_after_the_daemon_restarts():
    out = page(CORE + """
core(); await settle();
streams[0].send("connected"); streams[0].fail(); streams[0].fail();
await pass(3000); const polled = asked.filter((a) => a.path === "poll").length;
await pass(5000); const tries = streams.length;
last().fail(); last().fail();            // still down
await pass(7000); const again = streams.length;
last().send("connected"); await settle();
const before = asked.filter((a) => a.path === "poll").length; await pass(10000);
done({ polled, tries, again, stillPolling: asked.filter((a) => a.path === "poll").length - before, last: streams.length });
""")
    assert out["polled"] >= 2 and out["tries"] == 2 and out["again"] == 3
    assert out["stillPolling"] == 0 and out["last"] == 3


def test_a_reply_that_is_not_a_stream_does_not_kill_the_page():
    """A proxy's 502 while the daemon restarts: the browser closes the EventSource after one error."""
    out = page(CORE + """
daemon.poll = { items: { a: 3 }, threads: {}, acked: [] };
core(); await settle(); streams[0].fail(2);
await pass(8000); done({ streams: streams.length, seen });
""")
    assert out["streams"] == 2 and "item a 3 initial" in out["seen"]


def test_a_stream_gone_silent_is_replaced():
    out = page(CORE + """
core(); await settle(); streams[0].send("connected");
for (let i = 0; i < 8; i++) { await pass(30000, 5000); streams[0].send("heartbeat"); }
const alive = streams.length;
await pass(130000, 5000); done({ alive, then: streams.length, closed: streams[0].readyState });
""")
    assert out == {"alive": 1, "then": 2, "closed": 2}


def test_what_changed_while_the_stream_was_down_is_reported_as_a_change():
    out = page(CORE + """
core(); await settle(); const s = streams[0];
s.send("connected"); s.send("item-changed", { anchor: "a", version: 1, initial: true });
s.send("item-changed", { anchor: "b", version: 1, initial: true });
s.send("thread-changed", { anchor: "a", version: 1, initial: true });
s.send("thread-changed", { anchor: "t", version: 1, initial: true });
const first = seen.splice(0);
s.fail();                                  // the browser reconnects by itself
daemon.poll = { items: { a: 2 }, threads: { a: 2 }, acked: ["e1"] };
s.send("connected"); s.send("item-changed", { anchor: "a", version: 2, initial: true });
s.send("thread-changed", { anchor: "a", version: 2, initial: true });
await settle(); done({ first, then: seen });
""")
    assert all(x.endswith("initial") for x in out["first"])
    assert sorted(out["then"]) == ["event-acked e1 0", "item a 2", "item b 0", "thread a 2", "thread-deleted t 0"]


def test_polls_do_not_pile_up_on_a_daemon_that_does_not_answer():
    out = page(CORE + """
let aborted = 0;
daemon.poll = (path, o) => new Promise((r, no) => o.signal?.addEventListener("abort", () => { aborted++; no(new Error("aborted")); }));
core(); await settle(); streams[0].fail(); streams[0].fail();
await pass(5000); const open5 = asked.filter((a) => a.path === "poll").length;
await pass(20000); done({ open5, aborted, all: asked.filter((a) => a.path === "poll").length });
""")
    assert out["open5"] == 1 and out["aborted"] >= 1 and out["all"] <= 4


# ---- the owner's link --------------------------------------------------------------------------------

def test_a_stray_percent_in_the_link_does_not_stop_the_page():
    out = page(CORE + """core({ hash: "#k=%E0%A4%A" }); await settle();
done({ streams: streams.length, token: asked[0].opts.headers["X-WebCompanion-Token"], hash: location.hash });""")
    assert out == {"streams": 1, "token": "%E0%A4%A", "hash": ""}


def test_the_owner_link_pasted_into_an_open_tab_is_taken():
    out = page(CORE + """
daemon["/api/whoami"] = (p, o) => ({ writable: o.headers["X-WebCompanion-Token"] === "good" });
core(); await settle(); const before = window.WebCompanion.writable;
location.hash = "#k=good"; window.dispatchEvent(new ShimEvent("hashchange")); await settle();
done({ before, after: window.WebCompanion.writable, hash: location.hash, readOnly: document.body.classList.contains("read-only") });
""")
    assert out == {"before": False, "after": True, "hash": "", "readOnly": False}


def test_the_list_takes_the_owner_link_and_a_malformed_one():
    out = page(INDEX + """
daemon["/api/sessions?scope=all"] = (p, o) => (o.headers["X-WebCompanion-Token"] === "good" ? [row("s1")] : 403);
index({ hash: "#k=good" }); await settle(); const taken = document.querySelectorAll("a.row").length;
location.hash = "#%"; window.dispatchEvent(new ShimEvent("hashchange")); await pass(6000);
done({ taken, sub: document.getElementById("sub").textContent, rows: document.querySelectorAll("a.row").length });
""")
    assert out["taken"] == 1 and out["rows"] == 1 and "could not reach" not in out["sub"]
    out = page(INDEX + """
daemon["/api/sessions?scope=all"] = (p, o) => (o.headers["X-WebCompanion-Token"] === "good" ? [row("s1")] : 403);
index(); await settle(); location.hash = "#k=good"; window.dispatchEvent(new ShimEvent("hashchange")); await settle();
done({ rows: document.querySelectorAll("a.row").length, hash: location.hash });
""")
    assert out == {"rows": 1, "hash": ""}


# ---- the list ----------------------------------------------------------------------------------------

def test_the_list_keeps_the_keyboard_where_it_is():
    out = page(INDEX + """
list([row("s1"), row("s2")]); index(); await settle();
const at = () => document.activeElement.isConnected && document.activeElement.getAttribute("href");
document.querySelectorAll("a.row")[1].focus(); const link = at(), el = document.activeElement;
await pass(6000); const same = document.activeElement === el && el.isConnected;
list([row("s1"), row("s2"), row("s3")]); await pass(6000);
done({ link, same, at: at(), rows: document.querySelectorAll("a.row").length });
""")
    assert out["link"] and out["same"] and out["at"] == out["link"] and out["rows"] == 3


def test_the_list_says_its_language_to_a_screen_reader():
    assert '<html lang="en">' in (STATIC / "index.html").read_text()


# ---- the comment box ---------------------------------------------------------------------------------

def test_a_half_written_comment_survives_a_click_elsewhere():
    out = page(CORE + """
core(); await settle(); const p = (id) => document.getElementById(id);
p("a").click(); type("half a thou"); p("b").click(); const other = box().value;
p("a").click(); const back = box().value;
document.querySelectorAll(".wc-composer button")[1].click(); p("a").click();
done({ other, back, afterCancel: box().value, label: box().getAttribute("aria-label") });
""")
    assert out == {"other": "", "back": "half a thou", "afterCancel": "", "label": "Comment on this"}


def test_a_comment_that_was_not_sent_says_so():
    out = page(CORE + """
daemon["api/submit"] = 502; core(); await settle(); document.getElementById("a").click(); type("hello");
const send = () => document.querySelector(".wc-composer button").click();
send(); await settle(); const said = document.querySelector('.wc-composer [role="alert"]')?.textContent, kept = box().value;
daemon["api/submit"] = { ok: 1 }; send(); await settle();
done({ said, kept, closed: !box() });
""")
    assert "not sent" in out["said"] and out["kept"] == "hello" and out["closed"]


def test_sending_one_comment_does_not_close_the_box_of_another():
    out = page(CORE + """
let answer; daemon["api/submit"] = () => new Promise((r) => { answer = r; });
core(); await settle(); document.getElementById("a").click(); type("one");
document.querySelector(".wc-composer button").click(); await settle();
document.getElementById("b").click(); type("two"); answer({ ok: 1 }); await settle();
done({ text: box()?.value ?? null });
""")
    assert out == {"text": "two"}


def test_a_comment_waits_for_the_image_pasted_into_it():
    out = page(CORE + """
let up; daemon["api/upload"] = () => new Promise((r) => { up = r; }); let sent = null;
daemon["api/submit"] = (p, o) => { sent = JSON.parse(o.body); return {}; };
core(); await settle(); document.getElementById("a").click(); type("look");
box().dispatchEvent(new ShimEvent("paste", { clipboardData: { items: [{ type: "image/png", getAsFile: () => ({ type: "image/png" }) }] } }));
document.querySelector(".wc-composer button").click(); await settle(); const early = sent;
up({ id: "img" }); await settle(); done({ early, sent });
""")
    assert out["early"] is None and out["sent"]["images"] == [{"id": "img"}]


# ---- page files the skills share --------------------------------------------------------------------

SHARED = """
open();
const shared = STATIC + "/../shared/static/";
"""


def test_a_cleared_drawing_is_saved_cleared():
    out = page(SHARED + """
const ctx = new Proxy({}, { get: (_, p) => (p === "measureText" ? () => ({ width: 0 }) : () => {}), set: () => true });
kit.shim.Element.prototype.getContext = () => ctx;
run(shared + "drawpad.js");
const saved = [];
window.DrawPad.open({ strokes: [{ tool: "pen", color: "#000000", size: 4, points: [[0, 0, 0.5], [9, 9, 0.5]] }], onChange: (s) => saved.push(s.length) });
await settle(); const act = (a) => document.querySelector(`[data-act="${a}"]`).click();
act("clear"); act("undo"); done(saved);
""")
    assert out == [0, 1]


def test_a_stepped_diagram_keeps_the_focus_and_says_its_step():
    out = page(SHARED + """
setBody(`<body><div data-vz-player><div><svg class="vz"><rect data-p="x" data-b="1"></rect><rect data-p="y" data-b="2"></rect></svg></div>
<script class="vz-steps" type="application/json">{}</script></div></body>`);
run(shared + "vz-reveal.js"); await settle();
const b = (t) => [...document.querySelectorAll("button")].find((x) => x.textContent === t);
b("Build it up").click(); b("Next").focus(); b("Next").click(); b("Next").click();
const at = document.activeElement.textContent, off = b("Next").disabled;
b("Previous").focus(); b("Previous").click(); b("Previous").click();
done({ at, off, back: document.activeElement.textContent, live: document.querySelector(".vz-cap").getAttribute("aria-live"),
  step: document.querySelector('[aria-current="step"]')?.textContent });
""")
    assert out == {"at": "Previous", "off": True, "back": "Next", "live": "polite", "step": "0"}
