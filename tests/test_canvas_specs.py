"""What `canvas.check` does with an odd manifest: it names what is wrong, and never crashes; and what `build` makes of
file names, labels and titles a page has to tell apart."""
from __future__ import annotations

import copy
import json
import os

import pytest

from webcompanion.canvas import canvas, depth

ICON = "data:image/png;base64,AAAA"


def _leaf(i, **k):
    return dict({"id": i, "name": f"Part {i}", "icon": "k", "plate": {"blocks": [{"kind": "ref", "file": "a.py", "line": 1, "quote": "x"}]}}, **k)


def _scene(i, scene, children, **k):
    return dict({"id": i, "name": f"Scene {i}", "icon": "k", "scene": scene, "children": children}, **k)


def _v2(root):
    return {"title": "T", "depth": {"format": 2, "icons": {"k": ICON}, "states": {"ok": {"word": "Live"}}, "root": root}}


FLOW = _scene("b", {"kind": "flow", "legend": {"read": "r"}, "rail": {"title": "R", "members": ["b4"]},
                    "cols": [{"id": "c1", "title": "One", "span": 1, "count": "sum"}, {"id": "c2", "title": "Two"}, {"id": "c3", "title": "Three"}],
                    "links": [{"from": "b1", "to": "b2"}, {"from": "b2", "to": "b3"}, {"from": "c1", "to": "rail", "kind": "rail"}]},
              [_leaf("b1", slot={"col": "c1", "row": 1}), _leaf("b2", slot={"col": "c2"}), _leaf("b3", slot={"col": "c3"}), _leaf("b4")])
HUB = _scene("r", {"kind": "hub", "caption": "hello", "links": [{"from": "h", "to": "a", "kind": "call", "bead": "x", "weight": 2, "state": "ok"},
                                                                {"from": "h", "to": "b", "via": {"to": "b1"}}]},
             [_leaf("h", shape="hero", state="ok", line="l", pill="p", say="s", badge="1", count=2), _leaf("a", slot={"side": "left", "order": 1}), FLOW])
STACK = _scene("r", {"kind": "stack", "bands": [{"id": "x", "title": "X"}, {"id": "y", "title": "Y"}], "links": [{"from": "a", "to": "c"}, {"from": "b", "to": "c"}]},
               [_leaf("a", slot={"band": "x", "order": 1, "weight": 2}), _leaf("b", slot={"band": "x", "order": 2}), _leaf("c", slot={"band": "y"})])
LOOP = _scene("r", {"kind": "loop", "links": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "a"}]},
              [_leaf(i, slot={"order": n}) for n, i in enumerate("abc")])
LANES = _scene("r", {"kind": "lanes", "lanes": [{"id": "x", "title": "X"}, {"id": "y", "title": "Y"}],
                     "steps": [{"id": f"s{n}", "title": f"S{n}"} for n in range(3)], "links": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]},
               [_leaf("a", slot={"lane": "x", "step": "s0"}), _leaf("b", slot={"lane": "y", "step": "s1"}), _leaf("c", slot={"lane": "x", "step": "s2"})])
TIMELINE = _scene("r", {"kind": "timeline", "links": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}]}, [_leaf(i, slot={"order": n}) for n, i in enumerate("abc")])
CODE = {"kind": "code", "lines": [[["a", "#fff"]], {"t": [["b", ""]], "m": "+"}, {"gap": "3"}], "start": 1, "title": "t", "from": {"repo": "a", "ref": "b", "path": "c"}}
BLOCKS = [CODE, {"kind": "chips", "items": [{"kind": "pr", "label": "x", "href": "https://example.org", "sub": "s"}]}, {"kind": "bullets", "items": ["a"], "src": "s"},
          {"kind": "status", "rows": [{"label": "a", "tone": "ok", "note": "n"}], "src": "s"},
          {"kind": "table", "cols": ["a"], "rows": [["x"], [{"t": "y", "to": "r"}]], "src": "s"}, {"kind": "figure", "value": "1", "unit": "u", "line": "l", "src": "s"},
          {"kind": "quote", "text": "t", "who": "w", "date": "d", "href": "https://example.org"}, {"kind": "svg", "svg": "<svg></svg>", "alt": "a"}]
PLATED = copy.deepcopy(STACK)
PLATED["children"][0]["plate"] = {"caption": "c", "blocks": [BLOCKS[2], BLOCKS[4], {"kind": "tree", "rows": [{"path": "a", "depth": 0}]}]}
NODE_ITEM = {"id": "i", "x": 0, "y": 0, "w": 9, "h": 9, "title": "x", "shape": "card", "icon": ICON, "kicker": "k", "badge": "b", "tone": "ok",
             "state": {"tone": "ok", "label": "l", "short": "s"}, "href": "#i", "glance": ["a"], "summary": "s",
             "chips": [{"kind": "pr", "label": "l", "href": "https://example.org"}], "trigger": {"glyph": "push", "label": "l"}, "figure": {"value": "4"},
             "owner": {"label": "l", "href": "#f"}, "tokens": [{"name": "N", "tone": "ok"}], "status": [{"label": "l", "tone": "ok"}],
             "code": [{"title": "t", "start": 3, "lines": [[["n", "#fff"]], {"gap": "g"}]}], "cols": 2, "scale": 1.2, "facts": [{"k": "a", "v": "b"}], "details": [{"v": "c"}]}
MANIFESTS = {
    "hub and flow": _v2(HUB), "stack": _v2(STACK), "loop": _v2(LOOP), "lanes": _v2(LANES), "timeline": _v2(TIMELINE), "plate": _v2(PLATED),
    "format 1": {"title": "T", "depth": {"start": "a", "root": {"id": "r", "title": "Root claim", "summary": "more words", "children": [
        {"id": "a", "title": "A", "summary": "sa", "tone": "ok", "glyph": "file", "refs": ["b"], "body": BLOCKS},
        {"id": "b", "title": "B", "summary": "sb", "body": [BLOCKS[1]]}]}}},
    "nodes": {"title": "T", "nodes": {
        "levels": [.4, .9], "start_narrow": {"w": 1, "h": 2}, "variants": [{"id": "t", "label": "T"}],
        "frames": [{"id": "f", "x": 0, "y": 0, "w": 9, "h": 9, "title": "t", "variant": "t", "legend": [{"tone": "warn", "label": "l"}]}], "items": [NODE_ITEM],
        "edges": [{"from": "i", "to": "f", "tone": "ok", "w": [6, 4], "from_y": 1, "flow": True}, {"from": "i", "to": {"x": 1, "y": 2}}]}},
    "boards": {"title": "T", "id": "t", "session": {"kind": "journey", "slug": "s", "cwd": "/x"},
               "comments": {"canvas": "c", "name": "n", "scopes": {"app": "a", "both": "b"}}, "changes": {"since": "s", "removed": [{"title": "t"}]}, "board_width": 480,
               "groups": [{"name": "G", "id": "g", "boards": [{"number": 1, "id": "a/b", "title": "t", "caption": "c", "change": "new", "shots": [
                   {"label": "D", "file": "a.png", "width": 10, "height": 10, "viewport": {"width": 1, "height": 1}, "previous": "b.png",
                    "diff": {"x": 1, "y": 1, "width": 1, "height": 1}}]}]}]},
}
WRONG = [None, 5, -1, 1.5, "x", "", "a\0b", [], {}, [[]], [5], ["x"], {"x": 1}, True]


def _places(v, at=()):
    yield at
    for k, x in (v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ()):
        yield from _places(x, at + (k,))


@pytest.mark.parametrize("name", sorted(MANIFESTS))
def test_a_malformed_manifest_is_named_never_a_crash(name, tmp_path):
    good = MANIFESTS[name]
    assert canvas.check(good) == []
    crashed = []
    for at in _places(good):
        for v in WRONG + ["<left out>"]:
            m = copy.deepcopy(good)
            holder = m
            for k in at[:-1]:
                holder = holder[k]
            if not at:
                m = v
            elif v == "<left out>":
                del holder[at[-1]]
            else:
                holder[at[-1]] = copy.deepcopy(v)
            try:
                errs = canvas.check(m, tmp_path if name == "boards" else None)
                if not errs and m.get("depth"):     # what passes can be built
                    depth.warnings(m)
                    depth.prepare(m["depth"])
                    depth.outline_index(m["depth"]["root"])
            except Exception as e:  # noqa: BLE001 - the point of the test
                crashed.append(f"{'.'.join(map(str, at))} = {v!r}: {e!r}")
    assert not crashed, f"{len(crashed)}:\n" + "\n".join(crashed[:20])


def test_a_manifest_with_an_empty_depth_is_not_a_canvas():
    assert canvas.check({"title": "T", "depth": None}) == ["groups: a non-empty list is required."]


def test_a_depth_document_opens_on_a_scene():
    root = dict(_leaf("r"))
    assert any(e.startswith("depth.root: the root has a scene") for e in canvas.check(_v2(root)))


@pytest.mark.parametrize("a, b", [("a", "h"), ("b", "a")])
def test_a_node_that_opens_another_lands_on_a_real_one(a, b):
    m = copy.deepcopy(MANIFESTS["loop"])
    kids = m["depth"]["root"]["children"]
    for i, to in (("a", a), ("b", b)):
        kid = next(c for c in kids if c["id"] == i)
        kid.pop("plate")
        kid["opens"] = "c" if to == "h" else to
    errs = canvas.check(m)
    assert len([e for e in errs if ".opens:" in e]) == (2 if b == "a" else 1), errs


@pytest.mark.parametrize("svg", ['<svg/onload=alert(1)>', '<svg a="x"onload=alert(1)>', '<svg><a href="javascript:alert(1)"></a></svg>', "<svg onload=x>", "<svg><script>"])
def test_a_drawing_that_would_run_something_is_refused(svg):
    m = copy.deepcopy(MANIFESTS["format 1"])
    m["depth"]["root"]["children"][0]["body"][7]["svg"] = svg
    assert any(".svg: no <script>" in e for e in canvas.check(m))


def test_a_drawing_that_only_looks_like_it_is_accepted():
    m = copy.deepcopy(MANIFESTS["format 1"])
    m["depth"]["root"]["children"][0]["body"][7]["svg"] = '<svg><a href="https://example.org/on=1"><text x="1">don\'t</text></a></svg>'
    assert canvas.check(m) == []


# ---- pictures --------------------------------------------------------------------------------------

@pytest.fixture
def pictures(tmp_path):
    Image = pytest.importorskip("PIL.Image")

    def make(*files, size=(800, 500)):
        for n, f in enumerate(files):
            (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", size, (40 * n % 256, 90, 200 - 30 * n)).save(tmp_path / f)
    return tmp_path, make


def _build(base, shots, **top):
    m = {"title": "T", "groups": [{"name": "G", "boards": [{"number": n, "title": "t", "shots": ss} for n, ss in enumerate(shots)]}], **top}
    assert canvas.check(m, base) == []
    d = canvas.data_for(json.loads(json.dumps(m)), base, base / "out")
    return [[s for s in b["shots"]] for b in d["groups"][0]["boards"]]


def test_two_pictures_never_share_a_thumbnail(pictures):
    from PIL import Image
    base, make = pictures
    files = ["α.png", "β.png", "a/b.png", "a-b.png", "01.png", "01.jpg"]
    make(*files)
    boards = _build(base, [[{"file": f}] for f in files] + [[{"file": "01.png", "viewport": {"width": 800, "height": 200}}]])
    thumbs = [b[0]["thumbs"][0] for b in boards]
    assert len(set(thumbs)) == len(thumbs)
    for f, t in zip(files, thumbs):
        near = [abs(x - y) for x, y in zip(Image.open(base / f).convert("RGB").getpixel((5, 5)), Image.open(base / "out" / t).convert("RGB").getpixel((5, 5)))]
        assert max(near) < 12, f
    # alone, a picture's thumbnail keeps its plain name
    assert _build(base, [[{"file": "a/b.png"}]])[0][0]["thumbs"][0] == "thumbs/a-b.1.webp"


def test_a_thumbnail_of_another_size_is_made_again(pictures):
    from PIL import Image
    base, make = pictures
    make("a.png")
    _build(base, [[{"file": "a.png"}]])
    shot = _build(base, [[{"file": "a.png", "viewport": {"width": 800, "height": 200}}]])[0][0]
    assert Image.open(base / "out" / shot["thumbs"][0]).size == (shot["thumbW"], shot["thumbH"])
    (base / "out" / shot["thumbs"][0]).write_bytes(b"cut short")
    os.utime(base / "out" / shot["thumbs"][0], (2e9, 2e9))
    _build(base, [[{"file": "a.png", "viewport": {"width": 800, "height": 200}}]])
    assert Image.open(base / "out" / shot["thumbs"][0]).size == (shot["thumbW"], shot["thumbH"])
    assert not list((base / "out").rglob("*.part"))


def test_a_shot_with_only_its_width_keeps_the_pictures_proportions(pictures):
    base, make = pictures
    make("a.png")
    shot = _build(base, [[{"file": "a.png", "width": 400}]])[0][0]
    assert (shot["width"], shot["height"]) == (400, 250)


def test_a_file_name_is_a_whole_link(pictures):
    base, make = pictures
    make("a #1?.png", "b.png", size=(1600, 1000))
    shot = _build(base, [[{"file": "a #1?.png", "previous": "a #1?.png"}], [{"file": "b.png"}]])[0][0]
    assert shot["file"] == shot["previous"] == "a %231%3F.png"
    assert shot["thumbs"][2] == "a %231%3F.png"
    assert (base / "out" / "a #1?.png").is_file()


def test_labels_and_titles_in_greek_are_told_apart(pictures):
    base, make = pictures
    make("a.png", "b.png")
    shots = _build(base, [[{"label": "Υπολογιστής", "file": "a.png"}, {"label": "Κινητό", "file": "b.png"}]])[0]
    assert len({s["key"] for s in shots}) == 2 and all(canvas.SHOT_SLUG.match(s["key"]) for s in shots)
    twice = {"title": "T", "groups": [{"name": "G", "boards": [{"number": 1, "title": "t", "shots": [{"label": x, "file": "a.png"} for x in ("Κινητό", "Κινητό")]}]}]}
    assert any("twice on one board" in e for e in canvas.check(twice, base))
    assert len({canvas.canvas_id(t) for t in ("Καλάθι", "Πληρωμή", "canvas")}) == 3
    assert canvas.canvas_id("Shop journey") == "shop-journey"
