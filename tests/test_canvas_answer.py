"""Answering any canvas built with a session (webcompanion.canvas.answer): the record a build leaves, attaching,
batches, replies and acks. No daemon: webcompanion's calls are stand-ins, the state folder is a tmp_path."""
import json
import time
from pathlib import Path

import pytest

from webcompanion.canvas import answer, canvas

SID = "261211-163153-4dfda886e95156c0"
S1 = "11111111-1111-1111-1111-111111111111"
S2 = "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBCOMPANION_CANVAS_STATE", str(tmp_path / "canvases"))
    return tmp_path


@pytest.fixture
def daemon(state, monkeypatch):
    """A canvas `lungo-pages` (kind canvas) with one live session; threads, items and replies are recorded."""
    dirs = {k: str(state / "wc" / k) for k in ("state_dir", "events_dir", "consumed_dir")}
    for d in dirs.values():
        Path(d).mkdir(parents=True)
    folder = state / "site"
    (folder / "shots").mkdir(parents=True)
    (folder / "shots" / "work.desktop.png").write_bytes(b"png")
    (folder / "canvas-boards.json").write_text(json.dumps({"groups": [{"name": "Tabs", "boards": [
        {"number": 2, "title": "Work", "shots": [{"label": "Desktop", "file": "shots/work.desktop.png"},
                                                  {"label": "Phone", "file": "shots/missing.png"}]}]}]}))
    answer.remember("canvas", "lungo-pages", str(folder), "lungo-pages", "/canvas attach lungo-pages", "Lungo")
    fake = {"threads": {}, "items": {}, "posts": []}
    monkeypatch.setattr(answer.wc, "all_sessions", lambda kind=None: [{"sid": SID, "slug": "lungo-pages", "kind": "canvas", "state": "live"}]
                        if kind in (None, "canvas") else [])
    monkeypatch.setattr(answer.wc, "get_threads", lambda sid, kind: fake["threads"])
    monkeypatch.setattr(answer.wc, "put_item", lambda sid, anchor, body: fake["items"].__setitem__(anchor, body))
    monkeypatch.setattr(answer.wc, "request", lambda m, path, body=None, **k: fake["posts"].append((m, path, body)) or {"appended": True})
    monkeypatch.setattr(answer, "session_dirs", lambda sid: dirs)
    monkeypatch.setattr(answer, "link", lambda slug: f"https://wc.test/s/{slug}/")
    fake["dirs"] = dirs
    return fake


def thread_with(*comments):
    """Threads holding one create op per comment (canvas-store.js's shape), on board 2."""
    msgs = [{"op": {"kind": "create", "id": c["id"], "at": c["at"],
                    "comment": {"id": c["id"], "app": c.get("app", "lungo-pages"), "board": 2, "shot": "desktop",
                                "fx": 0.5, "fy": 0.25, "text": c["text"]}}} for c in comments]
    sends = [{"op": {"kind": "update", "id": c["id"], "sentAt": "2026-12-11T17:00:00.000Z", "at": "2026-12-11T17:00:00.000Z"}}
             for c in comments if c.get("sent")]
    return {"board-2": {"messages": msgs + sends}}


def test_a_build_with_a_session_records_its_canvas_and_gives_the_page_its_attach_command(state, monkeypatch):
    PIL = pytest.importorskip("PIL.Image")
    PIL.new("RGB", (800, 500)).save(state / "a.png")
    m = {"title": "Lungo as it is", "id": "lungo", "groups": [{"name": "Tabs", "boards": [
        {"number": 1, "title": "Work", "shots": [{"label": "Desktop", "file": "a.png"}]}]}],
         "session": {"kind": "canvas", "slug": "lungo-pages", "cwd": str(state)},
         "comments": {"canvas": "lungo-pages", "name": "Lungo pages"}}
    (state / "canvas.json").write_text(json.dumps(m))
    monkeypatch.setattr(canvas, "ensure_session", lambda se, out: {"sid": SID, "slug": se["slug"], "kind": se["kind"], "url": "u"})
    page = canvas.build(state / "canvas.json", state / "out")
    assert '"attach": "/canvas attach lungo-pages"' in page.read_text() or '"attach":"/canvas attach lungo-pages"' in page.read_text()
    rec = answer.record("lungo-pages")
    assert rec["kind"] == "canvas" and rec["canvas"] == "lungo-pages" and rec["folder"] == str((state / "out").resolve())
    boards = json.loads((state / "out" / "canvas-boards.json").read_text())
    assert boards["groups"][0]["boards"][0]["shots"] == [{"label": "Desktop", "file": "a.png"}]
    assert answer.slugs() == ["lungo-pages"]


def test_the_attach_command_is_the_journey_skill_for_a_journey_and_the_canvas_skill_otherwise():
    assert answer.default_attach("journey", "shop-events") == "/journey shop-events"
    assert answer.default_attach("canvas", "lungo-pages") == "/canvas attach lungo-pages"


def test_the_page_takes_its_attach_command_from_the_build():
    js = (Path(answer.__file__).parent / "static" / "canvas-session.js").read_text()
    assert "var ATTACH = DATA.session.attach ||" in js


def test_an_unknown_canvas_is_refused_with_the_ones_this_machine_knows(daemon):
    with pytest.raises(answer.Refused, match="known: lungo-pages"):
        answer.pending("shop")


def test_attaching_a_second_session_names_the_first_and_its_watch_ends(daemon, monkeypatch):
    assert answer.attach("lungo-pages", S1, "mac", "/x")["previous"] is None
    res = answer.attach("lungo-pages", S2, "mac", "/x")
    assert res["previous"] == S1 and res["attach"] == "/canvas attach lungo-pages"
    st = answer.state_root() / "lungo-pages"
    assert answer.claude_session(st) == S2
    assert answer.owner(st)["history"][-1]["session"] == S1
    with pytest.raises(answer.Refused, match="not a Claude session id"):
        answer.attach("lungo-pages", "", "mac", "/x")


def test_the_watch_ends_superseded_once_another_session_attaches(daemon, monkeypatch, capsys):
    class Child:
        returncode = None
        def poll(self): return None
        def terminate(self): pass
        def wait(self, t=None): return 0
    monkeypatch.setattr(answer.subprocess, "Popen", lambda *a, **k: Child())
    monkeypatch.setattr(answer, "stop_on_signals", lambda: None)
    monkeypatch.setattr(answer.time, "sleep", lambda s: None)
    answer.attach("lungo-pages", S2, "mac", "/x")
    assert answer.watch("lungo-pages", S1) == 0
    assert "CANVAS_SUPERSEDED slug=lungo-pages by=" + S2 in capsys.readouterr().out
    assert daemon["items"]["claude/status"]["attach"] == "/canvas attach lungo-pages"


def test_pending_gives_each_sent_comment_with_its_board_images_and_leaves_out_the_unsent_and_other_canvases(daemon):
    daemon["threads"] = thread_with(
        {"id": "c1", "at": "2026-12-11T16:50:00.000Z", "text": "Too much here", "sent": True},
        {"id": "c2", "at": "2026-12-11T16:51:00.000Z", "text": "Not sent yet"},
        {"id": "c3", "at": "2026-12-11T16:52:00.000Z", "text": "Another canvas", "sent": True, "app": "shop"})
    (Path(daemon["dirs"]["events_dir"]) / "e1.json").write_text(json.dumps({"text": json.dumps({"type": "comments"})}))
    p = answer.pending("lungo-pages")
    assert [e["event_id"] for e in p["events"]] == ["e1"]
    assert len(p["batches"]) == 1
    c = p["batches"][0]["comments"][0]
    assert (c["number"], c["text"], c["point"]) == (1, "Too much here", [0.5, 0.25])
    assert c["images"] == [str(Path(answer.record("lungo-pages")["folder"]) / "shots" / "work.desktop.png")]
    assert c["link"] == "https://wc.test/s/lungo-pages/#board-2"
    assert p["not_sent"] == [2]


def test_a_reply_goes_into_the_comments_thread_once(daemon):
    daemon["threads"] = thread_with({"id": "c1", "at": "2026-12-11T16:50:00.000Z", "text": "Why?", "sent": True})
    answer.reply("lungo-pages", "c1", "Because.", "e1")
    method, path, body = daemon["posts"][-1]
    assert (method, path) == ("POST", f"/s/{SID}/threads/board-2")
    assert body["op"]["reply"]["text"] == "Because." and body["role"] == "agent"
    answer.reply("lungo-pages", "c1", "Because.", "e1")
    assert daemon["posts"][-1][2]["source_event_id"] == body["source_event_id"]  # the daemon drops the repeat
    with pytest.raises(answer.Refused, match="empty"):
        answer.reply("lungo-pages", "c1", "  ", "e1")
    with pytest.raises(answer.Refused, match="no comment"):
        answer.reply("lungo-pages", "nope", "x")


def test_an_ack_with_no_watcher_archives_the_event_and_with_one_leaves_it(daemon):
    d = daemon["dirs"]
    (Path(d["events_dir"]) / "e1.json").write_text("{}")
    assert answer.ack("lungo-pages", "e1") == {"acked": "e1", "archived": True}
    (Path(d["events_dir"]) / "e2.json").write_text("{}")
    (Path(d["state_dir"]) / "watcher_heartbeat").write_text(f"{int(time.time())}\n")
    assert answer.ack("lungo-pages", "e2") == {"acked": "e2", "archived": False}
    with pytest.raises(answer.Refused):
        answer.ack("lungo-pages", "../x")


def test_the_list_says_who_is_attached_and_how_many_batches_wait(daemon):
    daemon["threads"] = thread_with({"id": "c1", "at": "2026-12-11T16:50:00.000Z", "text": "x", "sent": True})
    answer.attach("lungo-pages", S1, "mac", "/x")
    [row] = answer.listing()
    assert (row["slug"], row["attached"], row["batches"], row["listening"]) == ("lungo-pages", S1, 1, False)
    assert row["attach"] == "/canvas attach lungo-pages"
