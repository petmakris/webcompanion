"""A group that asks one question: its manifest fields, its grid and its Pick, which is an ordinary comment."""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from webcompanion.canvas import canvas

from test_canvas_page import DATA, _shot, page

STATIC = Path(canvas.__file__).parent / "static"


def _board(n, option, row):
    return {"number": n, "title": row.title(), "option": option, "row": row, "shots": [{"label": "Phone", "file": "a.png"}]}


def _manifest():
    return {"title": "Drawer", "groups": [
        {"name": "Drawer", "question": "Which drawer?",
         "options": [{"id": "a", "name": "Grows", "why": "One box."}, {"id": "now", "name": "Today", "now": True},
                     {"id": "b", "name": "Swipe"}],
         "boards": [_board(1, "now", "rest"), _board(2, "a", "rest"), _board(3, "b", "rest"),
                    _board(4, "a", "typing"), _board(5, "b", "typing")]},
        {"name": "Plain", "boards": [{"number": 6, "title": "Six", "shots": [{"label": "Phone", "file": "a.png"}]}]}]}


def test_a_question_manifest_is_accepted():
    assert canvas.check(_manifest()) == []


@pytest.mark.parametrize("change, says", [
    (lambda m: m["groups"][0].pop("question"), "question"),
    (lambda m: m["groups"][0].update(options=[{"id": "a", "name": "A"}]), "at least two"),
    (lambda m: m["groups"][0]["options"].append({"id": "a", "name": "Again"}), "a twice"),
    (lambda m: m["groups"][0]["boards"][1].pop("option"), "option"),
    (lambda m: m["groups"][0]["boards"][1].update(option="zzz"), "option"),
    (lambda m: m["groups"][0]["boards"][1].pop("row"), "row"),
    (lambda m: m["groups"][0]["boards"][4].update(row="rest"), "row rest twice"),
    (lambda m: m["groups"][1]["boards"][0].update(option="a"), "for a group with a question"),
    (lambda m: [o.update(now=True) for o in m["groups"][0]["options"]], "not now"),
])
def test_a_wrong_question_is_named(change, says):
    m = _manifest()
    change(m)
    errs = canvas.check(m)
    assert errs and any(says in e for e in errs), errs


def test_the_page_gets_the_options_now_first_and_each_cell(tmp_path):
    from PIL import Image
    Image.new("RGB", (40, 80)).save(tmp_path / "a.png")
    thumbs = lambda *a: (["t.webp"], 8, 16, False)  # noqa: E731
    d = canvas.data_for(_manifest(), tmp_path, tmp_path, thumbs=thumbs)
    q, plain = d["groups"]
    assert [o["id"] for o in q["options"]] == ["now", "a", "b"] and q["question"] == "Which drawer?"
    assert q["options"][0]["now"] is True and q["options"][1]["why"] == "One box."
    assert [(b["option"], b["row"]) for b in q["boards"]][:2] == [("now", "rest"), ("a", "rest")]
    # A group with no question carries nothing new: it draws as before.
    assert set(plain) == {"name", "boards"} and set(plain["boards"][0]) == {"number", "title", "shots"}


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_grid_lines_rows_up_and_a_plain_group_wraps_as_before():
    js = STATIC / "canvas-math.js"
    b = lambda n, o=None, r=None: {"number": n, "option": o, "row": r, "shots": [{"label": "P", "width": 100, "height": 200}]}  # noqa: E731
    groups = [{"name": "Q", "options": [{"id": "now"}, {"id": "a"}, {"id": "b"}],
               "boards": [b(1, "now", "rest"), b(2, "a", "rest"), b(3, "a", "typing"), b(4, "b", "typing"), b(5, "b", "rest")]},
              {"name": "P", "boards": [b(n) for n in range(6, 9)]}]
    out = subprocess.run(["node", "-e", f"""const M = require({json.dumps(str(js))});
const L = M.layoutCanvas({json.dumps(groups)}, () => true, {{ height: 200, boardGap: 20, rowGap: 40 }});
console.log(JSON.stringify(L.groups.map((g) => ({{ grid: !!g.grid, boards: g.boards.map((x) => [x.i, x.x, x.y]) }}))))"""],
                         capture_output=True, text=True, timeout=60)
    q, p = json.loads(out.stdout)
    pos = {i: (x, y) for i, x, y in q["boards"]}
    assert q["grid"] and not p["grid"]
    assert pos[0][1] == pos[1][1] == pos[4][1] < pos[2][1] == pos[3][1]   # rows: rest, then typing
    assert pos[1][0] == pos[2][0] and pos[3][0] == pos[4][0] > pos[1][0] > pos[0][0]   # columns: now, a, b
    assert [x for _, x, _ in p["boards"]] == [0, 120, 240] and len({y for *_, y in p["boards"]}) == 1


QDATA = copy.deepcopy(DATA)
QDATA["groups"] = [{"name": "Drawer", "question": "Which drawer?",
                    "options": [{"id": "now", "name": "Today", "why": "", "now": True}, {"id": "a", "name": "Grows", "why": "One box."},
                                {"id": "b", "name": "Swipe", "why": ""}],
                    "boards": [{"number": n, "title": "Rest", "option": o, "row": "rest", "shots": [_shot(f"{o}.png")]}
                               for n, o in ((11, "now"), (12, "a"), (13, "b"))]}] + DATA["groups"]

PICKS = """const ops = () => JSON.parse(localStorage.getItem("canvas-queue:x") || "[]").map((q) => q.op);
const btn = (o) => $(`.q-opt[data-option="${o}"] .q-pick`);"""


def test_a_pick_is_a_comment_on_its_columns_first_board(tmp_path):
    out = page(PICKS + """await start(); const now = !!$('.q-opt[data-option="now"] .q-pick');
btn("a").click(); await settle(); const op = ops().pop();
$('.q-opt[data-option="a"] .q-note').value = "Because Back closes it"; $('.q-opt[data-option="a"] .q-save').click(); await settle();
const c = window.canvasComments.comments().filter((x) => x.board === 12)[0];
done({ now, kind: op.kind, board: op.comment.board, chapter: op.comment.chapter, label: btn("a").textContent, text: c.text,
       picked: $(".q-col.q-picked") !== null, asks: $(".q-ask").textContent });""", tmp_path, QDATA)
    assert out == {"now": False, "kind": "create", "board": 12, "chapter": "Drawer", "label": "Picked ✓",
                   "text": "Picked “Grows” for: Which drawer?\nBecause Back closes it", "picked": True, "asks": "Which drawer?"}


def test_picking_again_replaces_the_pick_and_the_same_one_takes_it_back(tmp_path):
    out = page(PICKS + """await start(); btn("a").click(); await settle(); btn("b").click(); await settle();
const picks = () => window.canvasComments.comments().filter((c) => c.status === "open" && c.text.startsWith("Picked")).map((c) => c.board);
const after = picks(); btn("b").click(); await settle();
done({ after, kinds: ops().map((o) => o.kind), gone: picks(), labels: [btn("a").textContent, btn("b").textContent] });""", tmp_path, QDATA)
    assert out == {"after": [13], "kinds": ["create", "delete", "create", "delete"], "gone": [], "labels": ["Pick", "Pick"]}


def test_a_canvas_without_a_question_draws_no_grid(tmp_path):
    assert page("""await start(); done([!!$(".q"), !!$(".q-col"), document.querySelectorAll(".fold-strip").length]);""", tmp_path) == [False, False, 1]
