"""The canvas page's own scripts, run under node in the stand-in DOM against a daemon played by hand."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from webcompanion import testing
from webcompanion.canvas import canvas

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
HERE = Path(__file__).resolve().parent


def _shot(file, **k):
    return {"label": "Desktop", "key": "desktop", "file": file, "width": 800, "height": 500, "thumbs": ["t.webp"], "thumbW": 8, "thumbH": 5, "cropped": False, **k}


DATA = {"title": "T", "id": "t", "height": 300, "captionH": 0, "labels": ["Desktop"], "built": "2026-01-01T00:00:00Z",
        "session": {"sid": "x", "slug": "t", "kind": "journey"}, "comments": {"canvas": "t", "name": "T"},
        "groups": [{"name": "G", "boards": [{"number": 1, "title": "One", "shots": [_shot("a.png", cropped=True)]},
                                            {"number": 2, "title": "Two", "shots": [_shot("b.png")]}]}]}

PRELUDE = """
const html = readFileSync(process.env.WC_PAGE, "utf8");
const create = (id, number, text) => ({ ts: 1, op: { kind: "create", at: "2026-01-01T10:0" + number + ":00Z", comment: { id, number, app: "t", board: number, shot: "desktop", fx: .1, fy: .1, text } } });
daemon.threads = { "board-1": { messages: [create("c1", 1, "first")] }, "board-2": { messages: [create("c2", 2, "second")] } };
daemon["threads/board-1"] = (p, o) => (o.method === "POST" ? { ok: 1 } : daemon.threads["board-1"]);
daemon["threads/board-2"] = (p, o) => (o.method === "POST" ? { ok: 1 } : daemon.threads["board-2"]);
daemon.items = {}; daemon.poll = {};
const E = kit.shim.Element.prototype, matches = E.matches;
E.matches = function (s) { return s === ":focus-visible" ? document.activeElement === this : matches.call(this, s); };
const start = async (hash = "", before = () => {}) => {
  open({ path: "/s/x/assets/index.html", hash });
  kit.shim.document.body.innerHTML = "";
  setBody(html);
  const d = document.createElement("script"); d.id = "canvas-data"; d.textContent = process.env.WC_DATA; document.body.append(d);
  before();
  vm.runInThisContext(/<script>([\\s\\S]*)<\\/script>/.exec(html)[1], "canvas.js");
  await settle();
};
const $ = (s) => document.querySelector(s);
const ev = (target, type, init = {}) => { const e = new ShimEvent(type, { bubbles: true, pointerType: "mouse", button: 0, detail: 1, clientX: 0, clientY: 0, pointerId: 1, ...init }); target.dispatchEvent(e); return e; };
const queue = () => JSON.parse(localStorage.getItem("canvas-queue:x") || "[]").map((q) => q.op.reply?.text ?? q.op.uid);
const say = (text) => { $("#c-reply").value = text; $('[data-c="reply"]').click(); };
"""


def page(body, tmp_path, data=DATA):
    f = tmp_path / "index.html"
    f.write_text(re.sub(r'<script type="application/json".*?</script>', "", canvas.template(), flags=re.S), encoding="utf-8")
    prog = (f"import {{ readFileSync }} from 'node:fs'; import vm from 'node:vm';\n"
            f"import * as kit from {json.dumps((HERE / 'page_scripts.mjs').as_uri())};\n"
            "const { settle, advance, setBody, document, ShimEvent, streams, daemon, asked, open, pass, done } = kit;\n" + PRELUDE + body)
    r = subprocess.run(["node", "--input-type=module", "-e", prog], capture_output=True, text=True, timeout=60,
                       env={**os.environ, "WC_SHIM": str(testing.DOM_SHIM), "WC_PAGE": str(f), "WC_DATA": json.dumps(data)})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ---- the page ----------------------------------------------------------------------------------------

def test_a_stray_percent_in_a_board_link_does_not_stop_the_page(tmp_path):
    assert page('await start("#board-%"); done(!!window.canvasView);', tmp_path) is True


def test_space_presses_the_button_the_keyboard_is_on(tmp_path):
    out = page("""await start();
const space = (t) => [ev(t, "keydown", { code: "Space", key: " " }).defaultPrevented, ev(t, "keyup", { code: "Space", key: " " }).defaultPrevented];
$("#theme").focus(); done({ button: space($("#theme")), page: space(document.body) });""", tmp_path)
    assert out == {"button": [False, False], "page": [True, True]}


def test_a_lost_release_does_not_stop_the_canvas(tmp_path):
    out = page("""await start(); const c = $("#canvas"), at = () => window.canvasView.view().x, from = at();
ev(c, "pointerdown"); ev(c, "pointerdown"); ev(c, "pointermove", { clientX: 60 }); const moved = at() - from;
ev(c, "pointerup"); ev(c, "pointermove", { clientX: 200 }); done([moved, at() - from]);""", tmp_path)
    assert out == [60, 60]


def test_the_keyboard_opens_a_tall_shot_and_comes_back_to_it(tmp_path):
    out = page("""await start(); const [tall, whole] = document.querySelectorAll(".shot");
whole.focus(); ev(whole, "click", { detail: 0 }); const none = !!$(".full-view");
tall.focus(); ev(tall, "click", { detail: 0 }); const opened = !!$(".full-view"), on = document.activeElement.className;
ev(document.body, "keydown", { key: "Escape" });
done({ none, opened, on, closed: !$(".full-view"), back: document.activeElement === tall });""", tmp_path)
    assert out == {"none": False, "opened": True, "on": "full-close", "closed": True, "back": True}


def test_the_buttons_over_the_boards_are_not_hidden_from_a_screen_reader(tmp_path):
    assert page("""await start(); done([!!$("#labels .fold"), !!$(".fold").closest("[aria-hidden]")]);""", tmp_path) == [True, False]


def test_a_flight_into_a_deep_zoom_has_a_view_all_the_way():
    js = Path(canvas.__file__).parent / "static" / "canvas-depth-math.js"
    out = subprocess.run(["node", "-e", f"""const M = require({json.dumps(str(js))});
const f = M.flight({{ cx: 0, cy: 0, w: 1e-9 }}, {{ cx: 1, cy: 0, w: 1e-9 }}, 1000), p = [0, .25, .5, .75, 1].map(f.at);
const near = M.flight({{ cx: 0, cy: 0, w: 2 }}, {{ cx: 1, cy: 0, w: 1 }}, 1000).at(.5);
console.log(JSON.stringify([p.every((c) => isFinite(c.cx) && c.w > 0), p[2].cx, Math.abs(near.cx - .5) < .5]))"""],
                         capture_output=True, text=True, timeout=60)
    ok, mid, near = json.loads(out.stdout)
    assert ok and abs(mid - 0.5) < 0.01 and near


# ---- comments ----------------------------------------------------------------------------------------

def test_a_reply_being_typed_keeps_the_keyboard_when_the_comment_changes(tmp_path):
    out = page("""await start(); window.canvasComments.open("c1"); $("#c-reply").value = "half"; $("#c-reply").focus();
window.canvasComments.refresh(null); await settle();
const typed = [document.activeElement.id, document.activeElement.isConnected, $("#c-reply").value];
$('[data-c="resolve"]').focus(); window.canvasComments.refresh(null); await settle();
done([...typed, document.activeElement.getAttribute("data-c"), document.activeElement.isConnected]);""", tmp_path)
    assert out == ["c-reply", True, "half", "resolve", True]


def test_a_half_written_reply_stays_with_its_own_comment(tmp_path):
    out = page("""await start(); const c = window.canvasComments;
c.open("c1"); $("#c-reply").value = "to the first"; c.open("c2"); const other = $("#c-reply").value;
$('[data-c="close"]').click(); c.open("c1"); const back = $("#c-reply").value;
$('[data-c="reply"]').click(); await settle(); done([other, back, $("#c-reply").value]);""", tmp_path)
    assert out == ["", "to the first", ""]


def test_moving_a_new_comments_pin_keeps_its_words(tmp_path):
    out = page("""E.getBoundingClientRect = function () { return { left: 0, top: 0, right: 800, bottom: 500, width: 800, height: 500, x: 0, y: 0 }; };
await start(); const shots = document.querySelectorAll(".shot"); $("#c-mode").click();
ev(shots[0], "click", { clientX: 10, clientY: 10 }); $("#c-text").value = "my words"; ev(shots[1], "click", { clientX: 20, clientY: 10 });
const moved = $("#c-text").value; $('[data-c="cancel"]').click(); ev(shots[0], "click", { clientX: 10, clientY: 10 });
done([moved, $("#c-text").value]);""", tmp_path)
    assert out == ["my words", ""]


def test_a_box_closed_before_the_microphone_is_ready_records_nothing(tmp_path):
    out = page("""let made = 0, give; daemon["/api/speech/token"] = () => new Promise((r) => { give = r; });
await start("", () => {
  Object.defineProperty(globalThis, "navigator", { value: { mediaDevices: { getUserMedia() {} } }, configurable: true });
  const ok = { fromAuthorizationToken: () => ({ setProperty() {} }), fromLanguages: () => ({}), fromDefaultMicrophoneInput: () => ({}) };
  window.SpeechSDK = { SpeechConfig: ok, PropertyId: {}, AutoDetectSourceLanguageConfig: ok, AudioConfig: ok,
    SpeechRecognizer: { FromConfig: () => { made++; return { startContinuousRecognitionAsync(f) { f(); }, stopContinuousRecognitionAsync(f) { f(); }, close() {} }; } } };
});
const c = window.canvasComments; c.open("c1"); $('[data-c="mic"]').click(); await settle(); $('[data-c="close"]').click();
give({ token: "t", region: "r" }); await settle(); const closed = made;
c.open("c1"); $('[data-c="mic"]').click(); await settle(); const mic = $('[data-c="mic"]');
c.refresh(null); await settle();
done({ closed, then: made, same: $('[data-c="mic"]') === mic });""", tmp_path)
    assert out == {"closed": 0, "then": 1, "same": True}


def test_two_tabs_do_not_lose_each_others_unsent_comments(tmp_path):
    out = page("""daemon["threads/board-1"] = 503; await start(); window.canvasComments.open("c1"); say("mine"); await settle();
const stored = JSON.parse(localStorage.getItem("canvas-queue:x"));
localStorage.setItem("canvas-queue:x", JSON.stringify([...stored, { anchor: "board-2", op: { kind: "reply", id: "c2", uid: "other", reply: { id: "r9", text: "theirs" } } }]));
say("more"); await settle(); const all = queue();
daemon["threads/board-1"] = (p, o) => (o.method === "POST" ? {} : daemon.threads["board-1"]);
window.canvasComments.refresh(null); await settle();
done({ all, left: queue(), sent: asked.filter((a) => a.opts.method === "POST" && a.path === "threads/board-2").length });""", tmp_path)
    assert sorted(out["all"]) == ["mine", "more", "theirs"] and out["left"] == [] and out["sent"] == 1


@pytest.mark.parametrize("status", [408, 429])
def test_a_daemon_that_says_later_does_not_lose_the_comment(tmp_path, status):
    out = page(f"""daemon["threads/board-1"] = {status}; await start(); window.canvasComments.open("c1"); say("kept"); await settle(); done(queue());""", tmp_path)
    assert out == ["kept"]


# ---- the session -------------------------------------------------------------------------------------

def test_the_canvas_hears_the_session_again_after_a_restart(tmp_path):
    out = page("""await start(); streams[0].send("connected"); await settle();
streams[0].fail(2); await pass(6000); const n = streams.length;
const before = asked.filter((a) => a.path === "threads").length; streams[1]?.send("connected"); await settle();
done([n, asked.filter((a) => a.path === "threads").length - before]);""", tmp_path)
    assert out == [2, 1]


def test_an_answer_that_never_comes_does_not_hold_the_queue(tmp_path):
    out = page("""let hang = true, posts = 0;
daemon["threads/board-1"] = (p, o) => { if (o.method !== "POST") return daemon.threads["board-1"]; posts++;
  return hang ? new Promise((r, no) => o.signal?.addEventListener("abort", () => no(new Error("aborted")))) : {}; };
await start(); window.canvasComments.open("c1"); say("kept"); await settle(); await pass(31000); hang = false;
await pass(60000, 5000); done([posts, queue()]);""", tmp_path)
    assert out == [2, []]
