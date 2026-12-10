"""What a board does with an odd or malformed spec: it is refused by name, or it is drawn whole. Never a crash, never
words that run off the drawing, never a drawing that takes minutes."""
import copy
import re
import time

import pytest

from webcompanion.visuals import (bars_svg, elk_layout, flowchart, font_metrics, graph_svg, label_check, map_svg, sequence,
                                  sequence_svg, text_metrics)

FLOW = {"nodes": [{"id": "a", "label": "A", "role": "entry", "ref": "x.py:1", "href": "#x", "sub": "s", "method": "m", "band": "b"},
                  {"id": "b", "label": "B", "role": "decision"}],
        "edges": [{"from": "a", "to": "b", "label": "l", "views": ["v"]}]}
GRAPH = {"title": "t", "subtitle": "s", "lanes": ["m", "n"],
         "nodes": [{"id": "a", "label": "A", "lane": "m", "sub": "s"}, {"id": "b", "label": "B", "lane": "n", "state": "new"}],
         "edges": [{"from": "a", "to": "b", "label": "l"}]}
MAP = {"title": "t", "subtitle": "s", "columns": ["A", "B"], "row_labels": ["r", None],
       "boxes": [{"id": "a", "name": "A", "col": 0, "row": 0, "lines": ["x", {"text": "y", "tone": "red", "b": 1}],
                  "children": [{"id": "k", "name": "K"}], "b": 1, "cols": 1, "width": 200, "tone": "blue"},
                 {"id": "b", "name": "B", "col": 1, "row": 0}],
       "zones": [{"label": "z", "boxes": ["a"], "tone": "red"}],
       "arrows": [{"from": "a", "to": "b", "label": "l", "n": 1, "offset": 3, "points": [[1, 2], [3, 4]]},
                  {"from": "b", "to": "k", "layer": "route", "r": 2, "label": "q"}],
       "legend": [{"label": "l", "tone": "red", "kind": "box"}]}
SEQ = {"title": "t", "actors": [{"id": "a", "label": "A", "role": "r", "tone": "blue"}, {"id": "b", "label": "B"}],
       "steps": [{"id": "1", "from": "a", "to": "b", "arrow": "request", "label": "l", "sub": "s", "note": "n",
                  "checks": [{"label": "c", "ok": False}], "ref": "a:1", "group": "g", "branch": 0},
                 {"id": "2", "from": "b", "to": "a", "arrow": "event", "label": "x", "reply_to": "1", "group": "g", "branch": 1},
                 {"id": "3", "from": "b", "to": "b", "arrow": "self", "label": "w"}],
       "groups": [{"id": "g", "kind": "alt", "branches": ["x", "y"]}], "phases": [{"id": "p", "label": "P", "start_at": "1", "tone": "red"}],
       "legend": [{"tone": "red", "label": "l"}], "outcome": {"title": "o", "lines": ["x"], "tone": "red"}}
BARS = {"title": "t", "subtitle": "s", "unit": "days", "bars": [{"id": "a", "label": "A", "value": 1, "note": "n"}], "threshold": {"value": 10, "label": "l"}}
BOARDS = {"flowchart": (flowchart, flowchart.ValidationError, FLOW), "graph": (graph_svg, graph_svg.ValidationError, GRAPH),
          "map": (map_svg, map_svg.ValidationError, MAP), "sequence": (sequence_svg, sequence.ValidationError, SEQ),
          "bars": (bars_svg, bars_svg.ValidationError, BARS)}
WRONG = [None, 5, "x", "", [], {}, [[]], [5], ["x"], {"x": 1}, True]


def _places(v, at=()):
    yield at
    for k, x in (v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ()):
        yield from _places(x, at + (k,))


def _wrong(spec):
    """The spec with each of its values replaced by each wrong one, and with each of its keys left out."""
    yield from ((("",), v, v) for v in WRONG)
    for at in _places(spec):
        if not at:
            continue
        for v in WRONG + ["<left out>"]:
            s = copy.deepcopy(spec)
            holder = s
            for k in at[:-1]:
                holder = holder[k]
            if v == "<left out>":
                del holder[at[-1]]
            else:
                holder[at[-1]] = copy.deepcopy(v)
            yield at, v, s


@pytest.fixture(autouse=True)
def _no_node(monkeypatch):
    """The drawing code alone: no ELK process."""
    monkeypatch.setattr(elk_layout.shutil, "which", lambda name: None)
    monkeypatch.setenv("CLAUDE_ANNOTATE_ELK_CACHE", "")
    monkeypatch.setattr(elk_layout, "_memo", {})


@pytest.mark.parametrize("name", sorted(BOARDS))
def test_a_malformed_spec_is_refused_never_a_crash(name):
    board, error, good = BOARDS[name]
    assert board.render(good, "u", keyed=True).endswith("</svg>")
    crashed = []
    for at, v, spec in _wrong(good):
        try:
            board.render(spec, "u", keyed=True)
        except error:
            pass
        except Exception as e:  # noqa: BLE001 - the point of the test
            crashed.append(f"{'.'.join(map(str, at))} = {v!r}: {e!r}")
    assert not crashed, "\n".join(crashed[:20])


def _viewbox(svg):
    return [float(x) for x in re.search(r'<svg[^>]* viewBox="([^"]*)"', svg).group(1).split()]


def test_a_label_wider_than_a_flowchart_is_not_cut_off(monkeypatch):
    # what ELK answers for a two-node column: narrower than the 820 px the Python layout never goes under
    nodes = [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]
    edges = [{"from": "a", "to": "b", "label": "a label that says rather a lot about this one little edge"}]
    out = {"width": 174, "height": 181, "children": [{"id": i, "x": 12, "y": y, "width": 150, "height": 46} for i, y in (("a", 12), ("b", 123))],
           "edges": [{"id": "e0", "sections": [{"startPoint": {"x": 87, "y": 58}, "endPoint": {"x": 87, "y": 123}}]}]}
    monkeypatch.setattr(elk_layout, "run_elk", lambda graph: out)
    svg = flowchart.render({"nodes": nodes, "edges": edges}, "x")
    w = _viewbox(svg)[2]
    x, width = (float(v) for v in re.search(r'class="edge-label"><rect x="([\d.]+)" y="[\d.]+" width="([\d.]+)"', svg).groups())
    assert x >= 0 and x + width <= w
    # the drawing stays in the middle of the wider canvas
    nx, nw = (float(v) for v in re.search(r'class="node-shape" x="([\d.]+)" y="[\d.]+" width="([\d.]+)"', svg).groups())
    assert nx + nw / 2 == pytest.approx(w / 2, abs=0.6)


def test_a_few_hundred_labelled_edges_are_drawn_in_seconds():
    n = 120
    spec = {"nodes": [{"id": f"n{i}", "label": f"Node {i}"} for i in range(n)],
            "edges": [{"from": f"n{i}", "to": f"n{j}", "label": "x"} for i in range(n) for j in (2 * i + 1, 2 * i + 2, i + 7) if j < n]}
    t = time.monotonic()
    flowchart.render(spec, "x")
    assert time.monotonic() - t < 25


def test_greek_and_other_letters_are_measured_not_guessed():
    with text_metrics.face("stage"):
        px = lambda s: text_metrics.text_px(s, "vz-nm")  # noqa: E731
        size = 15.5
        assert px("Ω") == pytest.approx(0.7778 * size) and px("ι") == pytest.approx(0.2979 * size)
        assert px("ὦ") == px("ω"), "an accent takes no room of its own"
        assert px("é") == px("e") and px("é") == px("e")
        assert px("漢字") == pytest.approx(2 * size)
        assert px("ЖЖ") > 2 * font_metrics.STAGE_SANS_600["x"] * size
    # a graph's node is as wide as its Greek name
    label = "ΩΜΕΓΑ ΜΩΜΟΣ ΦΩΤΩΝ"
    svg = graph_svg.render({"nodes": [{"id": "a", "label": label}]}, "u")
    assert float(re.search(r'class="bx nd" [^>]*width="(\d+)"', svg).group(1)) >= map_svg._width(label, "vz-nm")


def test_a_greek_spec_is_as_long_as_its_characters():
    spec = {"nodes": [{"id": str(i), "label": "α" * 60} for i in range(300)]}
    label_check.check_size(spec, ValueError)   # 25 thousand characters; as escapes it was over the 80 thousand allowed
    with pytest.raises(ValueError, match="at most 80000"):
        label_check.check_size({"x": "α" * 80_001}, ValueError)


def test_a_before_and_after_graph_holds_its_title():
    spec = {"title": "A very long title for a really small graph that has two nodes", "subtitle": "s",
            "nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B", "state": "new"}]}
    svg = graph_svg.render(spec, "u")
    assert _viewbox(svg)[2] >= graph_svg.PAD + map_svg._width(spec["title"], "vz-ttl")
    both = re.search(r'data-vb-both="([^"]*)"', svg).group(1).split()
    assert float(both[2]) == _viewbox(svg)[2]


def test_a_lane_two_actors_share_belongs_first_to_the_one_who_acts_first():
    spec = {"actors": [{"id": "a", "label": "A"}, {"id": "late", "label": "Late"}, {"id": "early", "label": "Early"}],
            "steps": [{"id": "1", "from": "a", "to": "early", "arrow": "request", "label": "x"},
                      {"id": "2", "from": "a", "to": "late", "arrow": "request", "label": "y"}]}
    svg = sequence_svg.render(spec, "u", keyed=True)
    lines = {k: (int(y1), int(y2)) for y1, y2, k in re.findall(r'class="life" x1="\d+" y1="(\d+)" x2="\d+" y2="(\d+)" data-key="actor:(\w+)"', svg)}
    assert lines["early"][0] < lines["early"][1] <= lines["late"][0] < lines["late"][1]


def test_a_note_on_a_band_stands_beside_the_band():
    spec = {"actors": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
            "steps": [{"id": "1", "from": "a", "to": "b", "arrow": "band", "label": "x", "note": "said beside"}]}
    svg = sequence_svg.render(spec, "u")
    top, h = (float(v) for v in re.search(r'class="chip" x="\d+" y="(\d+)" width="\d+" height="(\d+)"', svg).groups())
    assert top < float(re.search(r'y="(\d+)">said beside', svg).group(1)) < top + h


def test_a_note_never_lies_on_the_chip_of_its_own_step():
    spec = {"actors": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
            "steps": [{"id": "1", "from": "b", "to": "b", "arrow": "self", "label": "a fairly long thing it does by itself", "note": "a note"}]}
    svg = sequence_svg.render(spec, "u")
    x, w = (float(v) for v in re.search(r'class="chip" x="(\d+)" y="\d+" width="(\d+)"', svg).groups())
    assert float(re.search(r'x="(\d+)" y="\d+">a note', svg).group(1)) > x + w


def test_a_bands_words_stay_in_the_band_and_on_the_canvas():
    words = "a long sentence which is wider than the band that spans the two lanes, and then some"
    spec = {"actors": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
            "steps": [{"id": "1", "from": "a", "to": "b", "arrow": "band", "label": words}]}
    svg = sequence_svg.render(spec, "u")
    x, w = (float(v) for v in re.search(r'class="chip" x="(\d+)" y="\d+" width="(\d+)"', svg).groups())
    assert w >= map_svg._width(words, "vz-sb") + 12 and x + w <= _viewbox(svg)[2]


def test_a_bars_label_too_wide_for_one_line_loses_no_words():
    spec = {"unit": "x", "subtitle": "a subtitle that goes on and on well past the right edge of so narrow a canvas, which is 560 px wide",
            "bars": [{"id": "a", "label": "WWWWWWWWWWWWWWWWWWWWWW MMMMMMMMMMMMMMMMMMMMMM", "value": 3, "note": "n"},
                     {"id": "b", "label": "B", "value": 2}]}
    svg = bars_svg.render(spec, "u")
    texts = {t: int(y) for y, t in re.findall(r'<text class="(?:nm|sb)"[^>]* y="(\d+)"[^>]*>([^<]*)<', svg)}
    assert texts["W" * 22] < texts["M" * 22] < texts["n"] < texts["B"]
    for line in re.findall(r'<text class="sub"[^>]*>([^<]*)<', svg):
        assert bars_svg.PAD + map_svg._width(line, "vz-sb") <= bars_svg.W - bars_svg.PAD


def test_a_unit_that_leaves_no_room_for_the_bars_is_refused():
    with pytest.raises(bars_svg.ValidationError, match="unit"):
        bars_svg.render({"unit": "u" * 70, "bars": [{"id": "a", "label": "A", "value": 3}]}, "u")


def test_a_damaged_layout_cache_entry_is_a_miss(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_ANNOTATE_ELK_CACHE", str(tmp_path))
    (tmp_path / "k.json").write_bytes(b"\xff\xfe{")
    assert elk_layout._cache_get("k") is None
