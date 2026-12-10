"""The Zoomable's layout: every container's scene, placed at build time in a fixed 1600 x 1000 space (su).

Pure Python 3, no dependencies, no clock, no randomness: the same manifest gives byte-identical numbers (the tests
hold it to that). `bake(root)` writes, for every container, `scene.lay` (headers, legend, rail, bands, clusters, links
as polygons, ports) and for every child its box `lay = {x, y, w, h, shape}` in the PARENT's su; the page only draws
what is here. `layout(node)` does one scene and returns it with a `problems` list (capacity, margins, overlaps), which
`depth.check_depth` turns into errors. The format is the canvas skill's references/depth-contract.md, section 3b.
"""
from __future__ import annotations

import math
from typing import Any

SCENE_W, SCENE_H = 1600, 1000
MARGIN = 60
HEAD_Y, HEAD_H = 150, 26
CONTENT_Y, CONTENT_H = 180, 780          # 180..960
CONTENT_H_RAIL = 585                     # 180..765, the rail takes 780..960
RAIL_Y, RAIL_H = 780, 180
LABEL_W = 200                            # the label column of a stack band or a lanes lane
GUTTER = 64
LEGEND_BOX = (960, 22, 580)
HEADER_BOX = (60, 40, 900, 80)

KINDS = ("flow", "hub", "stack", "loop", "lanes", "timeline", "field")
SHAPES = ("card", "card-compact", "hero", "medallion", "step", "tile", "bead")
HEAVY = ("card", "card-compact", "hero")
BOX = {"card": (320, 96), "card-compact": (320, 76), "hero": (320, 236), "medallion": (132, 150), "step": (140, 150), "bead": (88, 22)}
TILE_W = {1: 120, 2: 150, 3: 190, 4: 225, 5: 260}
TILE_H = {1: 120, 2: 130, 3: 150, 4: 165, 5: 180}
DEFAULT_SHAPE = {"flow": "card", "hub": "medallion", "stack": "tile", "loop": "medallion", "lanes": "step", "timeline": "card-compact", "field": "tile"}
SLOT_KEYS = {
    "flow": {"col", "row", "order"}, "hub": {"side", "group", "order"}, "stack": {"band", "order", "weight"}, "loop": {"order"},
    "lanes": {"lane", "step", "order"}, "timeline": {"order"}, "field": {"group", "weight", "order"},
}
STATE_ORDER = ("bad", "warn", "ready", "ok", "idle")     # worst first
DOT_SECONDS = {"ok": 2.4, "ready": 5.6}                  # any other state: the dots stand still
NAME_FS = {"card": 19.0, "card-compact": 18.0, "hero": 22.0, "medallion": 16.0, "step": 16.0, "tile": 16.0}
POSTER_BELOW = 270                                       # a card narrower than this stands up
EM = 0.54                                                # average glyph width in em, the estimator the page's maths uses
MIN_FS = 11.6                                            # 9 px at the 0.774 px/su of a fit view of 1440 x 900
MAX_TRUNK = 48.0
SAMPLES = 20


def r1(v: float) -> float:
    v = round(v, 1)
    return 0.0 if v == 0 else v


# ── Parts ──────────────────────────────────────────────────────────────────────────────────────────────────────

def shape_of(node: dict, kind: str) -> str:
    return node.get("shape") or DEFAULT_SHAPE[kind]


def has_pill(node: dict) -> bool:
    return bool(node.get("pill") or node.get("state") or (node.get("rollup") or {}).get("n"))


def poster(shape: str, w: float, node: dict | None = None) -> bool:
    """A card in a narrow column stands up: the picture on top, the words under it at the card's whole width.
    A compact card stands up only when its name would not fit beside its picture in two lines."""
    if w >= POSTER_BELOW:
        return False
    if shape == "card":
        return True
    if shape == "card-compact" and node is not None:
        return wrap_lines(node.get("name", ""), w - 80 - 14, name_fs(node, shape), True) > 2
    return False


def card_height(node: dict, shape: str, w: float, big: bool = False) -> float:
    """A card is as tall as its words: one or two lines of name, the pill, and (not on a compact card) one or two lines of text."""
    post = poster(shape, w, node) or (big and shape == "card")
    room = w - 32 if post else name_room(shape, w, node)
    fs = name_fs(node, shape)
    if big and shape == "card" and fs >= 19:
        fs = 20.0
    nl = min(2, wrap_lines(node.get("name", ""), room, fs, True))
    ll = 0
    if shape == "card" and node.get("line"):
        ll = min(2, wrap_lines(node["line"], room, 13.6))
    text = nl * 22 + (26 if has_pill(node) else 0) + (ll * 17 + 4 if ll else 0)
    if post:
        return float(14 + 96 + 10 + text + 16) if big and shape == "card" else float(10 + 68 + 6 + text + 14)
    return float(max(88 if shape == "card" else 76, text + 28))


def medallion_height(node: dict, w: float) -> float:
    nl = min(3, wrap_lines(node.get("name", ""), w + 16, 16, True))
    return float(max(BOX["medallion"][1] - 24, 104 + nl * 18 + (24 if has_pill(node) else 0)))


def size_of(node: dict, kind: str, shape: str | None = None, w: float | None = None, big: bool = False) -> tuple[str, float, float]:
    shape = shape or shape_of(node, kind)
    if shape == "tile":
        wt = int((node.get("slot") or {}).get("weight", 2))
        wt = min(5, max(1, wt))
        return shape, TILE_W[wt], TILE_H[wt]
    bw, h = BOX[shape]
    w = min(bw, w) if w else bw
    if shape in ("card", "card-compact"):
        h = card_height(node, shape, w, big)
    elif shape == "medallion":
        h = medallion_height(node, w)
    return shape, w, h


def disc_of(box: dict) -> dict:
    """Where a link meets a part: the white disc of a medallion or a step, the whole box of anything else."""
    if box["shape"] in ("medallion", "step"):
        return {"x": box["x"] + box["w"] / 2 - 44, "y": box["y"] + 6, "w": 88, "h": 88, "shape": box["shape"]}
    return box


def identifier(name: str) -> bool:
    return " " not in name and any(c in name for c in "-_/.")


def wrap_count(text: str, per: int) -> int:
    """Lines a name takes in `per` characters: words wrap at spaces; an identifier also at - _ and /."""
    if per < 1:
        return 99
    pieces: list[str] = []
    for word in text.split():
        cur = ""
        for ch in word:
            cur += ch
            if ch in "-_/" and len(cur) > 1:
                pieces.append(cur)
                cur = ""
        if cur:
            pieces.append(cur)
        pieces.append(" ")
    lines, cur = 1, 0
    for p in pieces:
        if p == " ":
            cur += 1
            continue
        n = len(p)
        if cur + n > per and cur > 0:
            lines += 1
            cur = 0
        while n > per:
            lines += 1
            n -= per
        cur += n
    return lines


NARROW, WIDE = set("iljtfrI.,:;'|!()[]/ -"), set("mwMW@%")


def text_width(text: str, fs: float, bold: bool = False) -> float:
    """The width of a run of text in su, by classes of glyph: close to the page's sans-serif, and never under it."""
    n = 0.0
    for ch in text:
        n += 0.34 if ch in NARROW else 0.9 if ch in WIDE else 0.7 if ch.isupper() or ch == "_" else 0.6 if ch.isdigit() else 0.56
    return n * fs * (1.04 if bold else 1.0)


def wrap_lines(text: str, room: float, fs: float, bold: bool = False) -> int:
    """Lines a text takes in `room` su: words wrap at spaces, and a word too long for a line breaks anywhere (as the page does)."""
    if room <= fs:
        return 99
    lines, cur = 1, 0.0
    space = text_width(" ", fs, bold)
    for word in text.split():
        w = text_width(word, fs, bold)
        if cur and cur + space + w > room:
            lines += 1
            cur = 0.0
        while w > room:
            # a long identifier breaks where the line ends
            lines += 1
            w -= room - cur
            cur = 0.0
        cur += (space if cur else 0.0) + w
    return lines


def name_room(shape: str, w: float, node: dict | None = None) -> float:
    """The width a name has beside or under the picture, in su."""
    if shape in ("card", "card-compact"):
        return w - 32 if poster(shape, w, node) else w - (94 if shape == "card" else 80) - 14
    if shape == "hero":
        return w - 40
    if shape in ("medallion", "step"):
        return w + 16
    return w - 16


def name_fs(node: dict, shape: str) -> float:
    """A long identifier (a file, a command, a setting) is set smaller than a word, so it keeps to its card."""
    fs = NAME_FS.get(shape, 16.0)
    return min(fs, 13.5 if shape == "tile" else 15.5) if long_ident(node.get("name", "")) else fs


def long_ident(name: str) -> bool:
    return any(len(w) > 14 and identifier(w) for w in name.split())


def name_lines(node: dict, shape: str, w: float) -> int:
    return wrap_lines(node.get("name", ""), name_room(shape, w, node), name_fs(node, shape), True)


# ── Rollup and states ──────────────────────────────────────────────────────────────────────────────────────────

def leaf_states(node: dict) -> list[str]:
    kids = node.get("children") or []
    if not kids:
        return [node["state"]] if node.get("state") else []
    out: list[str] = []
    for c in kids:
        out += leaf_states(c)
    return out


def worst(states: list[str]) -> str | None:
    return min(states, key=STATE_ORDER.index) if states else None


def set_rollup(node: dict) -> None:
    """node['rollup'] = {state, n}: the worst state among the leaves below, and how many leaves are in it (bad or warn)."""
    kids = node.get("children") or []
    for c in kids:
        set_rollup(c)
    if not kids:
        node["rollup"] = {"state": node.get("state"), "n": 0}
        return
    sts = leaf_states(node)
    w = worst(sts)
    node["rollup"] = {"state": w, "n": sts.count(w) if w in ("bad", "warn") else 0}


def eff_state(node: dict) -> str | None:
    return node.get("state") or (node.get("rollup") or {}).get("state")


# ── Link geometry ──────────────────────────────────────────────────────────────────────────────────────────────

def cubic(p0, p1, p2, p3, t):
    u = 1 - t
    return (u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
            u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1])


def curve_points(a: tuple[float, float], b: tuple[float, float], horizontal: bool) -> tuple[list[tuple[float, float]], tuple[float, float]]:
    """The S-curve between two anchors: its samples and the point at t = 0.5."""
    if horizontal:
        dx = max(38.0, 0.5 * abs(b[0] - a[0])) * (1 if b[0] >= a[0] else -1)
        p1, p2 = (a[0] + dx, a[1]), (b[0] - dx, b[1])
    else:
        dy = max(38.0, 0.5 * abs(b[1] - a[1])) * (1 if b[1] >= a[1] else -1)
        p1, p2 = (a[0], a[1] + dy), (b[0], b[1] - dy)
    pts = [cubic(a, p1, p2, b, i / SAMPLES) for i in range(SAMPLES + 1)]
    return pts, cubic(a, p1, p2, b, 0.5)


def ribbon_polygon(pts: list[tuple[float, float]], w0: float, w1: float) -> list[tuple[float, float]]:
    n = len(pts)
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        j0, j1 = max(0, i - 1), min(n - 1, i + 1)
        dx, dy = pts[j1][0] - pts[j0][0], pts[j1][1] - pts[j0][1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        t = i / (n - 1)
        s = t * t * (3 - 2 * t)
        hw = (w0 + (w1 - w0) * s) / 2
        left.append((x + nx * hw, y + ny * hw))
        right.append((x - nx * hw, y - ny * hw))
    return left + right[::-1]


def path_of(pts: list[tuple[float, float]], close: bool = False) -> str:
    # A point on the straight line between its neighbours draws nothing, and a whole number needs no ".0": a large document
    # carries a thousand of these paths, and they were a third of its page.
    keep = [p for i, p in enumerate(pts) if i in (0, len(pts) - 1) or abs((pts[i + 1][0] - pts[i - 1][0]) * (p[1] - pts[i - 1][1]) - (pts[i + 1][1] - pts[i - 1][1]) * (p[0] - pts[i - 1][0])) > 0.12 * (abs(pts[i + 1][0] - pts[i - 1][0]) + abs(pts[i + 1][1] - pts[i - 1][1]) + 1)]
    s = "M" + " L".join(f"{r1(x):g} {r1(y):g}" for x, y in keep)
    return s + (" Z" if close else "")


def clip_to_box(box: dict, toward: tuple[float, float]) -> tuple[float, float]:
    """Where the ray from a box's centre to a point leaves the box."""
    cx, cy = box["x"] + box["w"] / 2, box["y"] + box["h"] / 2
    dx, dy = toward[0] - cx, toward[1] - cy
    if dx == 0 and dy == 0:
        return cx, cy
    sx = (box["w"] / 2) / abs(dx) if dx else math.inf
    sy = (box["h"] / 2) / abs(dy) if dy else math.inf
    s = min(sx, sy)
    return cx + dx * s, cy + dy * s


def thickness(link: dict) -> float:
    if link.get("kind", "ribbon") != "ribbon":
        return 3.0
    return min(MAX_TRUNK, 10.0 + 8.0 * (int(link.get("weight", 1)) - 1))


# ── The layout of one scene ────────────────────────────────────────────────────────────────────────────────────

class Scene:
    def __init__(self, node: dict):
        self.node = node
        self.sc = node["scene"]
        self.kind = self.sc["kind"]
        self.kids = node.get("children") or []
        self.problems: list[str] = []
        self.boxes: dict[str, dict] = {}
        self.rail_ids = list((self.sc.get("rail") or {}).get("members") or [])
        self.parts = [c for c in self.kids if c["id"] not in self.rail_ids]
        self.lay: dict[str, Any] = {"heads": [], "links": [], "ports": []}
        self.vertical_only = False
        self.fixed: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {}   # timeline: anchors on the axis

    # -- helpers
    def put(self, c: dict, x: float, y: float, shape: str | None = None, w: float | None = None, big: bool = False) -> dict:
        sh, w, h = size_of(c, self.kind, shape, w, big)
        box = {"x": r1(x), "y": r1(y), "w": w, "h": h, "shape": sh}
        if big and sh == "card":
            box["v"] = "poster big"
        elif poster(sh, w, c):
            box["v"] = "poster"
        if long_ident(c.get("name", "")):
            box["id"] = 1
        self.boxes[c["id"]] = box
        return box

    def problem(self, text: str) -> None:
        self.problems.append(text)

    @property
    def area_h(self) -> int:
        return CONTENT_H_RAIL if self.rail_ids else CONTENT_H

    def links(self) -> list[dict]:
        return [l for l in self.sc.get("links") or [] if isinstance(l, dict)]

    def kid(self, cid: str) -> dict | None:
        return next((c for c in self.kids if c["id"] == cid), None)

    # -- the rail: a band along the bottom, its members as medallions
    def place_rail(self) -> None:
        rail = self.sc.get("rail")
        if not rail:
            return
        members = [self.kid(i) for i in self.rail_ids if self.kid(i)]
        n = len(members)
        self.lay["rail"] = {"x": MARGIN, "y": RAIL_Y, "w": SCENE_W - 2 * MARGIN, "h": RAIL_H, "title": rail.get("title", ""), "icon": rail.get("icon"), "count": n}
        if not n:
            return
        x0, x1 = MARGIN + 20, SCENE_W - MARGIN - 20          # the title sits on the band's top edge, so the members have its whole width
        w = BOX["medallion"][0]
        if n * w + (n - 1) * 20 > x1 - x0:
            self.problem(f"rail: {n} members do not fit in {x1 - x0:.0f} su")
        gap = min(60.0, (x1 - x0 - n * w) / max(1, n - 1)) if n > 1 else 0
        total = n * w + (n - 1) * gap
        start = x0 + (x1 - x0 - total) / 2
        for i, c in enumerate(members):
            self.put(c, start + i * (w + gap), RAIL_Y + 14, "medallion")

    # -- flow
    def ranks(self) -> list[list[dict]]:
        ids = [c["id"] for c in self.parts]
        rank = {i: 0 for i in ids}
        edges = [(l["from"], l["to"]) for l in self.links() if l.get("kind", "ribbon") in ("ribbon", "trigger", "call") and l.get("from") in rank and l.get("to") in rank]
        for _ in range(len(ids)):
            moved = False
            for a, b in edges:
                if rank[b] < rank[a] + 1 and rank[a] + 1 < len(ids):
                    rank[b] = rank[a] + 1
                    moved = True
            if not moved:
                break
        cols: dict[int, list[dict]] = {}
        for c in self.parts:
            cols.setdefault(rank[c["id"]], []).append(c)
        out = [cols[k] for k in sorted(cols)]
        while len(out) > 5:
            i = min(range(len(out) - 1), key=lambda j: (len(out[j]) + len(out[j + 1]), j))
            out[i:i + 2] = [out[i] + out[i + 1]]
        return out

    def flow(self) -> None:
        cols_decl = self.sc.get("cols")
        heads: list[dict | None] = []
        if cols_decl:
            index = {c["id"]: i for i, c in enumerate(cols_decl)}
            groups: list[list[dict]] = [[] for _ in cols_decl]
            for c in self.parts:
                col = (c.get("slot") or {}).get("col")
                if col in index:
                    groups[index[col]].append(c)
                else:
                    self.problem(f"{c['id']}: slot.col {col!r} names no column")
            spans = [int(c.get("span", 1)) for c in cols_decl]
            heads = list(cols_decl)
        else:
            groups = self.ranks()
            spans = [1] * len(groups)
            heads = [None] * len(groups)
        sub = sum(spans)
        if sub > 5:
            self.problem(f"flow: {sub} sub-columns; at most 5")
        want = 90 if sub >= 5 else 120                    # the room a labelled bead needs between two columns
        colw = int(min(320, (SCENE_W - 2 * MARGIN - (sub - 1) * want) // max(1, sub)) // 2 * 2)
        gut = min(240.0, (SCENE_W - 2 * MARGIN - sub * colw) / (sub - 1)) if sub > 1 else 0.0
        total = sub * colw + (sub - 1) * gut
        left = MARGIN + (SCENE_W - 2 * MARGIN - total) / 2
        # crossing reduction by barycentre, unless every part of a column carries a slot.row
        order = [list(g) for g in groups]
        for gi, g in enumerate(order):
            if any((c.get("slot") or {}).get("row") is not None for c in g):
                g.sort(key=lambda c: ((c.get("slot") or {}).get("row", 99), c["id"]))
        col_of = {c["id"]: gi for gi, g in enumerate(order) for c in g}
        fixed = {gi for gi, g in enumerate(order) if any((c.get("slot") or {}).get("row") is not None for c in g)}
        self.crossings_before = self.count_crossings(order, col_of)
        for sweep in range(4):
            rng = range(1, len(order)) if sweep % 2 == 0 else range(len(order) - 2, -1, -1)
            for gi in rng:
                if gi in fixed or len(order[gi]) < 2:
                    continue
                pos = {c["id"]: (i / max(1, len(g) - 1) if len(g) > 1 else 0.5) for g in order for i, c in enumerate(g)}
                keyed = []
                for i, c in enumerate(order[gi]):
                    nb = []
                    for l in self.links():
                        for me, other in ((l.get("to"), l.get("from")), (l.get("from"), l.get("to"))):
                            if me == c["id"] and other in col_of and (col_of[other] < gi if sweep % 2 == 0 else col_of[other] > gi):
                                nb.append(pos[other])
                    keyed.append(((sum(nb) / len(nb)) if nb else i / max(1, len(order[gi]) - 1), c["id"], c))
                keyed.sort(key=lambda t: (t[0], t[1]))
                order[gi] = [t[2] for t in keyed]
        self.crossings_after = self.count_crossings(order, col_of)
        # a scene with one or two parts a column has the room to draw them large: the picture first, the words under it
        roomy = all(len(g) <= 2 for g in order) and all(sp == 1 for sp in spans)
        # place
        sx = 0
        for gi, g in enumerate(order):
            span = spans[gi]
            lanes_n = span
            buckets: list[list[dict]] = [[] for _ in range(lanes_n)]
            per_lane = -(-len(g) // lanes_n)              # a spanning column fills its first sub-column, then the next: the order reads down, then across
            for i, c in enumerate(g):
                buckets[min(lanes_n - 1, i // max(1, per_lane))].append(c)
            for bi, bucket in enumerate(buckets):
                x = left + (sx + bi) * (colw + gut)
                shapes = ["card" if c.get("shape") in (None, "card") else c.get("shape") for c in bucket]
                sizes = [size_of(c, "flow", sh, colw, roomy) for c, sh in zip(bucket, shapes)]
                n = len(sizes)
                if sum(s[2] for s in sizes) + 12 * max(0, n - 1) > self.area_h:
                    # too many for the column: its cards give up their line of text before anything is cut
                    shapes = ["card-compact" if sh == "card" else sh for sh in shapes]
                    sizes = [size_of(c, "flow", sh, colw) for c, sh in zip(bucket, shapes)]
                ids = {c["id"] for c in bucket}
                inner = [l for l in self.links() if l.get("from") in ids and l.get("to") in ids]
                talk = any(l.get("bead") for l in inner)
                free = self.area_h - sum(s[2] for s in sizes)
                if inner and n > 1 and free / (n + 1) < (34 if talk else 26):
                    # two parts of one column that are joined need room to show it: the cards give up their line first
                    shapes = ["card-compact" if sh == "card" else sh for sh in shapes]
                    sizes = [size_of(c, "flow", sh, colw) for c, sh in zip(bucket, shapes)]
                    free = self.area_h - sum(s[2] for s in sizes)
                gap = max(12.0, min(44.0 if talk else 30.0, free / (n + 1))) if n > 1 else 0.0
                tot = sum(s[2] for s in sizes) + gap * max(0, n - 1)
                if tot > self.area_h:
                    self.problem(f"column {gi + 1} holds {len(bucket)} parts, {tot:.0f} su tall in {self.area_h} su")
                y = CONTENT_Y + (self.area_h - tot) / 2
                for c, (sh, w, h) in zip(bucket, sizes):
                    self.put(c, x + (colw - w) / 2, y, sh, colw, roomy and sh == "card")
                    y += h + gap
            if heads[gi]:
                hd = heads[gi]
                xh = left + sx * (colw + gut)
                wh = span * colw + (span - 1) * gut
                self.lay["heads"].append(self.head(hd, xh, wh, g))
            sx += span
        self.col_span = [(left + sum(spans[:gi]) * (colw + gut), spans[gi] * colw + (spans[gi] - 1) * gut) for gi in range(len(order))]

    def count_crossings(self, order, col_of) -> int:
        pos = {c["id"]: i for g in order for i, c in enumerate(g)}
        ls = [l for l in self.links() if l.get("from") in col_of and l.get("to") in col_of and col_of[l["from"]] != col_of[l["to"]]]
        n = 0
        for i in range(len(ls)):
            for j in range(i + 1, len(ls)):
                a, b = ls[i], ls[j]
                if (col_of[a["from"]], col_of[a["to"]]) != (col_of[b["from"]], col_of[b["to"]]):
                    continue
                if (pos[a["from"]] - pos[b["from"]]) * (pos[a["to"]] - pos[b["to"]]) < 0:
                    n += 1
        return n

    def head(self, h: dict, x: float, w: float, parts: list[dict]) -> dict:
        mode = h.get("count", "parts")
        count = None if mode == "none" else (sum(int(p.get("count", 1)) for p in parts) if mode == "sum" else len(parts))
        sts = [eff_state(p) for p in parts if eff_state(p)]
        roll = {s: sts.count(s) for s in STATE_ORDER if sts.count(s)}
        title = str(h.get("title", ""))
        # the page sets it in 14.5 px capitals, letter-spaced: about 10.6 su a character
        need = 10.6 * len(title) + (22 if count is not None else 0) + (70 if sum(roll.values()) >= 4 else 0)
        if need > w + 0.5:
            self.problem(f"column title {title!r}: {need:.0f} su wide in a column of {w:.0f} su; shorten it")
        return {"x": r1(x), "y": HEAD_Y, "w": r1(w), "text": title, "count": count, "roll": roll}

    # -- hub
    def hub(self) -> None:
        hero = next((c for c in self.parts if c.get("shape") == "hero"), None)
        if hero is None:
            self.problem("hub: needs one hero")
            return
        hw, hh = BOX["hero"]
        gy = CONTENT_Y + (self.area_h - hh) / 2
        self.put(hero, (SCENE_W - hw) / 2, gy, "hero")
        groups = {g["id"]: g for g in self.sc.get("groups") or []}
        sides: dict[str, list[dict]] = {"left": [], "right": []}
        for c in self.parts:
            if c is hero:
                continue
            sl = c.get("slot") or {}
            side = sl.get("side") or (groups.get(sl.get("group")) or {}).get("side") or "left"
            sides["left" if side == "left" else "right"].append(c)
        for side, lst in sides.items():
            lst.sort(key=lambda c: ((c.get("slot") or {}).get("order", 99), self.parts.index(c)))
            n = len(lst)
            if not n:
                continue
            sizes = [size_of(c, "hub") for c in lst]
            tallest = max(s[2] for s in sizes)
            pitch = min(tallest + 20, self.area_h / n)
            if pitch < tallest + 6:
                self.problem(f"hub: {n} parts on the {side} do not fit; use card-compact or move some")
            for i, (c, (sh, w, h)) in enumerate(zip(lst, sizes)):
                t = (i + 0.5) / n
                bow = 40 * (1 - (2 * t - 1) ** 2)
                cy = CONTENT_Y + self.area_h / 2 + (i - (n - 1) / 2) * pitch
                cx = (300 + bow) if side == "left" else (SCENE_W - 300 - bow)
                self.put(c, cx - w / 2, cy - h / 2, sh)
            # group headers over each arc
        for gdef in self.sc.get("groups") or []:
            side = gdef.get("side", "left")
            lst = sides["left" if side == "left" else "right"]
            members = [c for c in lst if (c.get("slot") or {}).get("group") == gdef["id"]] or lst
            cx = 300 if side == "left" else SCENE_W - 300
            self.lay["heads"].append(self.head(gdef, cx - 160, 320, members))

    # -- stack
    def stack(self) -> None:
        bands = self.sc.get("bands") or []
        idx = {b["id"]: i for i, b in enumerate(bands)}
        gap = 14
        avail = self.area_h - gap * (len(bands) - 1)
        per: list[list[dict]] = [[] for _ in bands]
        for c in self.parts:
            bi = idx.get((c.get("slot") or {}).get("band"))
            if bi is None:
                self.problem(f"{c['id']}: slot.band names no band")
            else:
                per[bi].append(c)
        weights = [max(1, sum(int((c.get("slot") or {}).get("weight", 2)) for c in p)) for p in per]
        hs = [min(240.0, max(150.0, avail * w / sum(weights))) for w in weights]
        if sum(hs) > avail:
            f = avail / sum(hs)
            hs = [h * f for h in hs]
        y = CONTENT_Y + (self.area_h - (sum(hs) + gap * (len(bands) - 1))) / 2
        self.lay["bands"] = []
        x0, x1 = MARGIN + LABEL_W + 16, SCENE_W - MARGIN - 16
        for bi, b in enumerate(bands):
            h = hs[bi]
            self.lay["bands"].append({"id": b["id"], "title": b.get("title", ""), "icon": b.get("icon"), "x": MARGIN, "y": r1(y), "w": SCENE_W - 2 * MARGIN, "h": r1(h), "count": len(per[bi])})
            lst = sorted(per[bi], key=lambda c: ((c.get("slot") or {}).get("order", 99), self.parts.index(c)))
            sizes = [size_of(c, "stack") for c in lst]
            # row-pack
            rows: list[list[tuple[dict, tuple]]] = [[]]
            cur = 0.0
            for c, s in zip(lst, sizes):
                if rows[-1] and cur + s[1] > x1 - x0:
                    rows.append([])
                    cur = 0.0
                rows[-1].append((c, s))
                cur += s[1] + 20
            rh = [max(s[2] for _, s in r) if r else 0 for r in rows]
            tot = sum(rh) + 12 * (len(rows) - 1)
            if tot > h - 12:
                self.problem(f"band {b['id']} holds {len(lst)} parts, {tot:.0f} su tall in {h:.0f} su")
            yy = y + (h - tot) / 2
            for r, hh in zip(rows, rh):
                rw = sum(s[1] for _, s in r) + 20 * (len(r) - 1)
                xx = x0 + (x1 - x0 - rw) / 2
                for c, s in r:
                    self.put(c, xx, yy + (hh - s[2]) / 2, s[0])
                    xx += s[1] + 20
                yy += hh + 12
            y += h + gap
        self.vertical_only = True

    # -- loop
    def loop(self) -> None:
        n = len(self.parts)
        cx, cy, rx, ry = 800.0, 570.0, 520.0, 290.0
        self.lay["track"] = {"cx": cx, "cy": cy, "rx": rx, "ry": ry}
        parts = sorted(self.parts, key=lambda c: ((c.get("slot") or {}).get("order", 99), self.parts.index(c)))
        self.loop_angle: dict[str, float] = {}
        for i, c in enumerate(parts):
            th = math.radians(-150 + i * 360 / max(1, n))
            self.loop_angle[c["id"]] = th
            sh, w, h = size_of(c, "loop")
            self.put(c, cx + rx * math.cos(th) - w / 2, cy + ry * math.sin(th) - h / 2, sh)
        self.loop_order = [c["id"] for c in parts]

    # -- lanes
    def lanes(self) -> None:
        lanes, steps = self.sc.get("lanes") or [], self.sc.get("steps") or []
        li, si = {l["id"]: i for i, l in enumerate(lanes)}, {s["id"]: i for i, s in enumerate(steps)}
        gap = 10
        lh = min(380.0, (self.area_h - gap * (len(lanes) - 1)) / max(1, len(lanes)))
        x0 = MARGIN + LABEL_W
        cw = (SCENE_W - MARGIN - x0) / max(1, len(steps))
        total = lh * len(lanes) + gap * (len(lanes) - 1)
        y0 = CONTENT_Y + (self.area_h - total) / 2
        self.lay["lanes"] = [{"id": l["id"], "title": l.get("title", ""), "icon": l.get("icon"), "x": MARGIN, "y": r1(y0 + i * (lh + gap)), "w": SCENE_W - 2 * MARGIN, "h": r1(lh)} for i, l in enumerate(lanes)]
        cells: dict[tuple[int, int], list[dict]] = {}
        for c in self.parts:
            sl = c.get("slot") or {}
            if sl.get("lane") not in li or sl.get("step") not in si:
                self.problem(f"{c['id']}: slot lane or step names none")
                continue
            cells.setdefault((li[sl["lane"]], si[sl["step"]]), []).append(c)
        for (l, s), lst in sorted(cells.items()):
            sizes = [size_of(c, "lanes") for c in lst]
            tot = sum(z[2] for z in sizes) + 10 * (len(sizes) - 1)
            if tot > lh - 8:
                self.problem(f"lane {lanes[l]['id']}, step {steps[s]['id']}: {len(lst)} parts, {tot:.0f} su in {lh:.0f}")
            yy = y0 + l * (lh + gap) + (lh - tot) / 2
            for c, z in zip(lst, sizes):
                if z[1] > cw - 10:
                    self.problem(f"{c['id']}: {z[1]:.0f} su wide in a {cw:.0f} su step column")
                self.put(c, x0 + s * cw + (cw - z[1]) / 2, yy, z[0])
                yy += z[2] + 10
        for i, s in enumerate(steps):
            self.lay["heads"].append({"x": r1(x0 + i * cw), "y": HEAD_Y, "w": r1(cw), "text": s.get("title", ""), "count": None, "roll": {}})

    # -- timeline
    def timeline(self) -> None:
        parts = sorted(self.parts, key=lambda c: ((c.get("slot") or {}).get("order", 99), self.parts.index(c)))
        n = len(parts)
        axis_y = 560.0
        w = 320
        for _ in range(3):
            x0, x1 = MARGIN + w / 2 + 6, SCENE_W - MARGIN - w / 2 - 6
            step = (x1 - x0) / max(1, n - 1)
            w = int(min(250, 2 * step - GUTTER) // 2 * 2)      # under 270, so a card along the axis stands up: its picture over its words
        x0, x1 = MARGIN + w / 2 + 6, SCENE_W - MARGIN - w / 2 - 6
        step = (x1 - x0) / max(1, n - 1)
        self.lay["axis"] = {"y": axis_y, "x0": MARGIN, "x1": SCENE_W - MARGIN}
        self.lay["ticks"] = []
        for i, c in enumerate(parts):
            x = x0 + i * step
            above = i % 2 == 0
            sh, bw, bh = size_of(c, "timeline", None, w)
            y = axis_y - 74 - bh if above else axis_y + 74
            self.put(c, x - bw / 2, y, sh, w)
            self.lay["ticks"].append({"id": c["id"], "x": r1(x), "y": axis_y, "text": c.get("badge") or c.get("pill") or "", "above": above})
            self.fixed[c["id"]] = ((x, axis_y), (x, axis_y))

    # -- field
    def field(self) -> None:
        """Clusters on shelves. The tiles shrink together (never one alone) until every cluster holds its own."""
        groups = self.sc.get("groups") or []
        gi = {g["id"]: i for i, g in enumerate(groups)}
        per: list[list[dict]] = [[] for _ in groups]
        for c in self.parts:
            i = gi.get((c.get("slot") or {}).get("group"))
            if i is None:
                self.problem(f"{c['id']}: slot.group names no cluster")
            else:
                per[i].append(c)
        for i, lst in enumerate(per):
            per[i] = sorted(lst, key=lambda c: ((c.get("slot") or {}).get("order", 99), self.parts.index(c)))
        self.lay["clusters"] = []
        self.vertical_only = True
        best = None
        for f in (1.0, 0.9, 0.8, 0.72, 0.64, 0.56):
            for shelves in (1, 2, 3, 4):
                got = self.pack_field(groups, per, f, shelves)
                if got and (best is None or got["waste"] < best["waste"]):
                    best = got
            if best:
                break
        if best is None:
            self.problem(f"field: {len(self.parts)} tiles do not fit, even small; split the field")
            best = self.pack_field(groups, per, 0.56, 4, force=True)
        for cl in best["clusters"]:
            self.lay["clusters"].append(cl)
        for c, x, y, f in best["tiles"]:
            b = self.put(c, x, y, "tile")
            b["w"], b["h"] = r1(b["w"] * f), r1(b["h"] * f)
            if f != 1.0:
                b["k"] = f

    def pack_field(self, groups, per, f: float, shelves: int, force: bool = False):
        gap, head, pad, tg = 18.0, 40.0, 14.0, 12.0 * f
        W = SCENE_W - 2 * MARGIN
        size = lambda c: (size_of(c, "field")[1] * f, size_of(c, "field")[2] * f)
        area = [sum((size(c)[0] + tg) * (size(c)[1] + tg) for c in lst) + 4000 for lst in per]
        n = len(groups)
        if shelves > n:
            return None
        # contiguous shelves of about equal area, in the declared order
        cuts, acc, target, row = [], 0.0, sum(area) / shelves, []
        for i in range(n):
            row.append(i)
            acc += area[i]
            if len(cuts) < shelves - 1 and acc >= target * (len(cuts) + 1) - area[i] * 0.35 and n - i - 1 >= shelves - 1 - len(cuts):
                cuts.append(row)
                row = []
        cuts.append(row)
        cuts = [r for r in cuts if r]
        placed, clusters, y, waste = [], [], 0.0, 0.0
        for shelf in cuts:
            tot = sum(area[i] for i in shelf)
            x = float(MARGIN)
            inner = W - gap * (len(shelf) - 1)
            boxes = []
            # every cluster is at least as wide as its title and its widest tile; the rest of the shelf is shared by area
            least = {i: max(max((size(c)[0] for c in per[i]), default=100) + 2 * pad, text_width(str(groups[i].get("title", "")).upper(), 16.5, True) + 64) for i in shelf}
            width = {i: inner * area[i] / tot for i in shelf}
            for _ in range(len(shelf)):
                short = [i for i in shelf if width[i] < least[i] - 0.01]
                if not short:
                    break
                held = {i for i in shelf if width[i] <= least[i] + 0.01}
                free = [i for i in shelf if i not in held]
                rest = inner - sum(least[i] for i in held)
                for i in held:
                    width[i] = least[i]
                fa = sum(area[i] for i in free) or 1.0
                for i in free:
                    width[i] = rest * area[i] / fa
            for i in shelf:
                cw = width[i]
                rows: list[list[dict]] = [[]]
                cur = 0.0
                for c in per[i]:
                    w = size(c)[0]
                    if rows[-1] and cur + w > cw - 2 * pad:
                        rows.append([])
                        cur = 0.0
                    rows[-1].append(c)
                    cur += w + tg
                rh = [max(size(c)[1] for c in r) if r else 0 for r in rows]
                boxes.append((i, x, cw, rows, rh, head + sum(rh) + tg * (len(rows) - 1) + pad))
                x += cw + gap
            if x - gap > MARGIN + W + 0.5 and not force:
                return None
            sh = max(b[5] for b in boxes)
            for i, x, cw, rows, rh, need in boxes:
                waste += cw * (sh - need)
                clusters.append({"id": groups[i]["id"], "title": groups[i].get("title", ""), "x": r1(x), "y": y, "w": r1(cw), "h": sh, "count": len(per[i])})
                yy = y + head
                for r, hh in zip(rows, rh):
                    rw = sum(size(c)[0] for c in r) + tg * (len(r) - 1)
                    xx = x + (cw - rw) / 2
                    for c in r:
                        w, h = size(c)
                        placed.append((c, xx, yy + (hh - h) / 2, f))
                        xx += w + tg
                    yy += hh + tg
            y += sh + gap
        total = y - gap
        if total > self.area_h and not force:
            return None
        off = CONTENT_Y + max(0.0, (self.area_h - total) / 2)
        for cl in clusters:
            cl["y"] = r1(cl["y"] + off)
            cl["h"] = r1(cl["h"])
        return {"clusters": clusters, "tiles": [(c, x, y + off, f) for c, x, y, f in placed], "waste": waste + (self.area_h - total) * W}

    # ── links ──
    def route(self) -> None:
        links = self.links()
        recs = []
        for i, l in enumerate(links):
            kind = l.get("kind", "ribbon")
            a, b = self.boxes.get(l.get("from")), self.boxes.get(l.get("to"))
            if kind == "rail":
                recs.append({"i": i, "l": l, "kind": kind})
                continue
            if a is None or b is None:
                continue
            recs.append({"i": i, "l": l, "kind": kind, "a": a, "b": b})
        out: list[dict | None] = [None] * len(links)
        for r in recs:
            if r["kind"] == "rail":
                out[r["i"]] = self.rail_link(r["l"])
        if self.kind == "loop":
            for r in recs:
                if r["kind"] != "rail":
                    out[r["i"]] = self.loop_link(r)
        elif self.kind == "timeline":
            for r in recs:
                if r["kind"] != "rail":
                    out[r["i"]] = self.axis_link(r)
        else:
            self.stacked(recs, out)
        self.lay["links"] = [o for o in out if o]

    def sides(self, a: dict, b: dict) -> tuple[str, str]:
        if self.vertical_only or not (a["x"] + a["w"] + 12 <= b["x"] or b["x"] + b["w"] + 12 <= a["x"]):
            if a["y"] + a["h"] <= b["y"] + 4:
                return "bottom", "top"
            if b["y"] + b["h"] <= a["y"] + 4:
                return "top", "bottom"
            return ("right", "left") if a["x"] <= b["x"] else ("left", "right")
        return ("right", "left") if a["x"] + a["w"] <= b["x"] else ("left", "right")

    def stacked(self, recs: list[dict], out: list) -> None:
        ends: dict[tuple[str, str], list[tuple[dict, str]]] = {}
        for r in recs:
            if r["kind"] == "rail":
                continue
            sa, sb = self.sides(r["a"], r["b"])
            r["sa"], r["sb"] = sa, sb
            ends.setdefault((r["l"]["from"], sa), []).append((r, "a"))
            ends.setdefault((r["l"]["to"], sb), []).append((r, "b"))
        anchor: dict[tuple[int, str], tuple[float, float]] = {}
        thick: dict[tuple[int, str], float] = {}
        for (pid, side), lst in sorted(ends.items()):
            box = self.boxes[pid]
            horiz = side in ("left", "right")
            if horiz or side == "top":
                box = disc_of(box)
            span = (box["h"] if horiz else box["w"]) - 12
            lst.sort(key=lambda t: self.other_pos(t[0], t[1], horiz) + (t[0]["i"] * 1e-6,))
            th = [thickness(t[0]["l"]) for t in lst]
            tot = sum(th) + 3 * (len(th) - 1)
            f = min(1.0, span / tot, MAX_TRUNK / tot) if tot else 1.0
            th = [max(3.0, t * f) for t in th]
            tot = sum(th) + 3 * (len(th) - 1) * f
            cur = (box["y"] + box["h"] / 2 - tot / 2) if horiz else (box["x"] + box["w"] / 2 - tot / 2)
            for (r, end), t in zip(lst, th):
                mid = cur + t / 2
                cur += t + 3 * f
                if side == "right":
                    p = (box["x"] + box["w"], mid)
                elif side == "left":
                    p = (box["x"], mid)
                elif side == "bottom":
                    p = (mid, box["y"] + box["h"])
                else:
                    p = (mid, box["y"])
                anchor[(r["i"], end)] = p
                thick[(r["i"], end)] = t
        for r in recs:
            if r["kind"] == "rail":
                continue
            pa, pb = anchor[(r["i"], "a")], anchor[(r["i"], "b")]
            horizontal = r["sa"] in ("left", "right")
            if horizontal and r["sa"] == "right":
                pts, mid = self.around(r, pa, pb)
            elif horizontal and r["sa"] == "left" and pb[0] < pa[0]:
                pts, mid = self.around(r, pb, pa)          # a link running back takes the same gaps, drawn from its far end
                pts = pts[::-1]
            else:
                pts, mid = curve_points(pa, pb, horizontal)
            out[r["i"]] = self.finish(r, pts, mid, thick[(r["i"], "a")], thick[(r["i"], "b")])

    def around(self, r: dict, pa, pb):
        """A link that skips a column never runs under a part it does not touch: where its curve would cross one, it takes
        the nearest gap of that column, level, and curves on from there."""
        straight, mid = curve_points(pa, pb, True)
        ends = (r["l"]["from"], r["l"]["to"])
        between = [(cid, b) for cid, b in self.boxes.items() if cid not in ends and cid not in self.rail_ids and b["x"] >= pa[0] + 8 and b["x"] + b["w"] <= pb[0] - 8]
        if not between:
            return straight, mid
        cols: dict[float, list[dict]] = {}
        for _, b in between:
            key = next((k for k in cols if abs(k - (b["x"] + b["w"] / 2)) < 60), b["x"] + b["w"] / 2)
            cols.setdefault(key, []).append(b)
        def y_at(x: float) -> float:
            for (x0, y0), (x1, y1) in zip(straight, straight[1:]):
                if x0 <= x <= x1:
                    return y0 + (y1 - y0) * (x - x0) / ((x1 - x0) or 1.0)
            return straight[-1][1]
        way: list[tuple[float, float, float]] = []            # (x0, x1, y) of each level run
        for key in sorted(cols):
            bs = sorted(cols[key], key=lambda b: b["y"])
            x0, x1 = min(b["x"] for b in bs) - 10, max(b["x"] + b["w"] for b in bs) + 10
            ys = [y_at(x0), y_at((x0 + x1) / 2), y_at(x1)]
            if not any(b["y"] - 8 < y < b["y"] + b["h"] + 8 for y in ys for b in bs):
                continue
            want = ys[1]
            gaps = [bs[0]["y"] - 20] + [(a["y"] + a["h"] + b["y"]) / 2 for a, b in zip(bs, bs[1:]) if b["y"] - a["y"] - a["h"] >= 10] + [bs[-1]["y"] + bs[-1]["h"] + 20]
            gaps = [g for g in gaps if CONTENT_Y - 14 <= g <= CONTENT_Y + self.area_h + 14]
            if not gaps:
                continue
            way.append((x0, x1, min(gaps, key=lambda g: (abs(g - want), g))))
        if not way:
            return straight, mid
        pts: list[tuple[float, float]] = []
        cur = pa
        for x0, x1, y in way:
            seg, _ = curve_points(cur, (x0, y), True)
            pts += seg if not pts else seg[1:]
            pts.append((x1, y))
            cur = (x1, y)
        seg, _ = curve_points(cur, pb, True)
        pts += seg[1:]
        return pts, pts[len(pts) // 2]

    def other_pos(self, r: dict, end: str, horiz: bool) -> tuple[float]:
        o = r["b"] if end == "a" else r["a"]
        return ((o["y"] + o["h"] / 2) if horiz else (o["x"] + o["w"] / 2),)

    def finish(self, r: dict, pts, mid, w0: float, w1: float) -> dict:
        l = r["l"]
        kind = r["kind"]
        src, dst = self.kid(l["from"]), self.kid(l["to"])
        st = l.get("state") or (eff_state(src) if src else None)
        o: dict[str, Any] = {"i": r["i"], "from": l["from"], "to": l["to"], "kind": kind, "c": path_of(pts),
                             "bead": None, "dur": DOT_SECONDS.get(st or "ok", 0), "s0": eff_state(src) if src else None, "s1": eff_state(dst) if dst else None}
        if kind == "ribbon":
            o["d"] = path_of(ribbon_polygon(pts, w0, w1), True)
            o["w0"], o["w1"] = r1(w0), r1(w1)
        else:
            o["d"] = o["c"]
            o["w0"] = o["w1"] = 2.0
        text = l.get("bead") or ("bolt" if kind == "trigger" else None)
        if text:
            # two beads never lie on each other: the later one slides along its own curve to the first free place
            bw = 20 + (6.7 * len(text) if text != "bolt" else 0) + (16 if kind == "trigger" else 0)
            taken = getattr(self, "beads", None)
            if taken is None:
                taken = self.beads = []
            n = len(pts) - 1
            for t in (0.5, 0.38, 0.62, 0.28, 0.72):
                cand = pts[round(t * n)] if t != 0.5 else mid
                if not any(abs(cand[0] - x) < (bw + w) / 2 + 4 and abs(cand[1] - y) < 26 for x, y, w in taken) and (t == 0.5 or (self.bead_room(r, cand) or 0) >= bw):
                    mid = cand
                    break
            else:
                # no free place along a short curve: the bead steps off it, above or below
                clash = lambda q: any(abs(q[0] - x) < (bw + w) / 2 + 4 and abs(q[1] - y) < 26 for x, y, w in taken)
                for dy in (26, -26, 52, -52):
                    if not clash((mid[0], mid[1] + dy)):
                        mid = (mid[0], mid[1] + dy)
                        break
            taken.append((mid[0], mid[1], bw))
            o["bead"] = {"x": r1(mid[0]), "y": r1(mid[1]), "text": text, "glyph": "bolt" if kind == "trigger" else None}
            room = self.bead_room(r, mid)
            if room is not None:
                o["bead"]["mw"] = r1(room)
                need = 20 + 6.7 * len(text) + (16 if kind == "trigger" else 0)
                if text != "bolt" and need > room + 0.5:
                    self.problem(f"bead {text!r} on {l['from']} -> {l['to']}: {need:.0f} su wide in {room:.0f} su; at most {max(0, int((room - 20 - (16 if kind == 'trigger' else 0)) // 6.7))} characters")
        if kind != "ribbon":
            ex, ey = pts[-1]
            px, py = pts[-2]
            o["arrow"] = {"x": r1(ex), "y": r1(ey), "a": r1(math.degrees(math.atan2(ey - py, ex - px)))}
        return o

    def bead_room(self, r: dict, mid) -> float | None:
        """The width a bead has before it would slide under a card: the free run around its point, between the boxes."""
        if "a" not in r:
            return None
        left, right = MARGIN, SCENE_W - MARGIN
        for b in self.boxes.values():
            if b["y"] - 13 < mid[1] < b["y"] + b["h"] + 13:
                if b["x"] + b["w"] <= mid[0]:
                    left = max(left, b["x"] + b["w"])
                elif b["x"] >= mid[0]:
                    right = min(right, b["x"])
                else:
                    return 0.0
        return max(0.0, 2 * min(mid[0] - left, right - mid[0]) - 8)

    def rail_link(self, l: dict) -> dict | None:
        rail = self.lay.get("rail")
        if not rail:
            return None
        cid = l.get("from")
        members = [h for h in self.lay["heads"] if h.get("id") == cid]
        x = None
        top = CONTENT_Y
        if cid in self.boxes:
            b = self.boxes[cid]
            x, top = b["x"] + b["w"] / 2, b["y"] + b["h"]
        else:
            col = next((i for i, c in enumerate(self.sc.get("cols") or []) if c["id"] == cid), None)
            if col is not None and hasattr(self, "col_span"):
                cx0, cw = self.col_span[col]
                x = cx0 + cw / 2
                bottoms = [b["y"] + b["h"] for c in self.parts if (c.get("slot") or {}).get("col") == cid for b in [self.boxes[c["id"]]]]
                top = max(bottoms) if bottoms else CONTENT_Y
            cl = next((c for c in self.lay.get("clusters", []) if c["id"] == cid), None)
            if cl:
                x, top = cl["x"] + cl["w"] / 2, cl["y"] + cl["h"]
        if x is None:
            return None
        pts = [(x, top + 8), (x, RAIL_Y)]
        o = {"i": -1, "from": cid, "to": "rail", "kind": "rail", "c": path_of(pts), "w0": 2.0, "w1": 2.0, "dur": 0, "s0": None, "s1": None, "bead": None}
        if l.get("bead"):
            o["bead"] = {"x": r1(x), "y": r1((top + 8 + RAIL_Y) / 2), "text": l["bead"], "glyph": None}
        return o

    def loop_link(self, r: dict) -> dict:
        l = r["l"]
        ta, tb = self.loop_angle.get(l["from"]), self.loop_angle.get(l["to"])
        t = self.lay["track"]
        if ta is None or tb is None:
            pa, pb = clip_to_box(r["a"], (r["b"]["x"], r["b"]["y"])), clip_to_box(r["b"], (r["a"]["x"], r["a"]["y"]))
            pts, mid = curve_points(pa, pb, True)
            return self.finish(r, pts, mid, thickness(l), thickness(l))
        while tb <= ta:
            tb += 2 * math.pi
        d = 0.24
        if tb - ta < 2 * d + 0.05:
            d = (tb - ta) / 4
        a0, a1 = ta + d, tb - d
        pts = [(t["cx"] + t["rx"] * math.cos(a0 + (a1 - a0) * i / SAMPLES), t["cy"] + t["ry"] * math.sin(a0 + (a1 - a0) * i / SAMPLES)) for i in range(SAMPLES + 1)]
        mid = (t["cx"] + t["rx"] * math.cos((a0 + a1) / 2), t["cy"] + t["ry"] * math.sin((a0 + a1) / 2))
        w = thickness(l)
        return self.finish(r, pts, mid, w, w)

    def axis_link(self, r: dict) -> dict:
        l = r["l"]
        (ax, ay), (bx, by) = self.fixed[l["from"]][0], self.fixed[l["to"]][0]
        pts = [(ax + (bx - ax) * i / SAMPLES, ay + (by - ay) * i / SAMPLES) for i in range(SAMPLES + 1)]
        w = thickness(l)
        return self.finish(r, pts, ((ax + bx) / 2, (ay + by) / 2), w, w)

    def field_rails(self) -> None:
        rail = self.lay.get("rail")
        if not rail:
            self.problem("field: a rail is required")
            return
        have = {l["from"] for l in self.lay["links"] if l["kind"] == "rail"}
        floor = max((c["y"] for c in self.lay.get("clusters", [])), default=0)
        for c in self.lay.get("clusters", []):
            if c["id"] in have or c["y"] < floor:        # only the bottom shelf reaches the rail: a line from above would cross a cluster
                continue
            x, top = c["x"] + c["w"] / 2, c["y"] + c["h"]
            pts = [(x, top), (x, RAIL_Y)]
            self.lay["links"].append({"i": -1, "from": c["id"], "to": "rail", "kind": "rail", "c": path_of(pts), "w0": 2.0, "w1": 2.0, "dur": 0, "s0": None, "s1": None, "bead": None})

    # ── legend, ports, checks ──
    def legend(self) -> None:
        lg = self.sc.get("legend")
        if lg is None:
            return
        states = self.node.get("_states") or {}
        used = []
        for c in self.kids:
            s = eff_state(c)
            if s and s not in used:
                used.append(s)
        rows = [{"type": "state", "key": s, "word": (states.get(s) or {}).get("word", s)} for s in STATE_ORDER if s in used]
        kinds = []
        for l in self.links():
            k = l.get("kind", "ribbon")
            if k not in kinds:
                kinds.append(k)
        words = {"ribbon": "carries something", "call": "asks or reads", "trigger": "starts something", "rail": "stands on"}
        rows += [{"type": "line", "key": k, "word": words[k]} for k in ("ribbon", "call", "trigger", "rail") if k in kinds]
        x, y, w = LEGEND_BOX
        self.lay["legend"] = {"x": x, "y": y, "w": w, "read": lg.get("read", ""), "rows": rows[:7]}

    def finish_checks(self) -> None:
        for cid, b in self.boxes.items():
            if b["x"] < MARGIN - 0.5 or b["x"] + b["w"] > SCENE_W - MARGIN + 0.5 or b["y"] < HEAD_Y - 0.5 or b["y"] + b["h"] > SCENE_H - 40 + 0.5:
                self.problem(f"{cid}: box outside the {MARGIN} su margin")
        ids = sorted(self.boxes)
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                p, q = self.boxes[a], self.boxes[b]
                if p["x"] < q["x"] + q["w"] - 0.5 and q["x"] < p["x"] + p["w"] - 0.5 and p["y"] < q["y"] + q["h"] - 0.5 and q["y"] < p["y"] + p["h"] - 0.5:
                    self.problem(f"{a} and {b} overlap")
        for c in self.kids:
            b = self.boxes.get(c["id"])
            if b and b["shape"] in ("card", "card-compact", "hero", "medallion", "step", "tile"):
                n = name_lines(c, b["shape"], b["w"] / b.get("k", 1))
                if n > (3 if b["shape"] in ("medallion", "step", "tile") else 2):
                    self.problem(f"{c['id']}: name too long for width {b['w']:.0f} su ({n} lines)")


def layout(node: dict) -> dict:
    """Lay out one container's scene. Returns {boxes: {child id: box}, lay: scene.lay, problems: [...], crossings: (before, after)}."""
    s = Scene(node)
    s.place_rail()
    getattr(s, s.kind)()
    s.route()
    if s.kind == "field":
        s.field_rails()
    s.legend()
    s.finish_checks()
    s.lay["problems"] = s.problems
    for h in s.lay["heads"]:
        h.setdefault("id", None)
    return {"boxes": s.boxes, "lay": s.lay, "problems": s.problems,
            "crossings": (getattr(s, "crossings_before", 0), getattr(s, "crossings_after", 0))}


def contains(node: dict, target: str) -> bool:
    if node.get("id") == target:
        return True
    return any(contains(c, target) for c in node.get("children") or [])


def derive_ports(node: dict, byid: dict[str, dict]) -> None:
    """A link with `via` ends deep inside a child: every scene down that chain gets a port on its left or right edge."""
    sc = node.get("scene")
    if not sc:
        return
    for i, l in enumerate(sc.get("links") or []):
        via = l.get("via") or {}
        for end, other, side in (("from", "to", "right"), ("to", "from", "left")):
            deep = via.get(end)
            if not deep:
                continue
            other_node = byid.get(l.get(other))
            cur = byid.get(l.get(end))
            while cur is not None and cur["id"] != deep:
                hop = next((c for c in cur.get("children") or [] if contains(c, deep)), None)
                if hop is None:
                    break
                lay = (cur.get("scene") or {}).get("lay")
                box = hop.get("lay")
                if lay is not None and box:
                    y = box["y"] + box["h"] / 2
                    px = box["x"] if side == "left" else box["x"] + box["w"]
                    # the line from a part to its port runs level to the frame's edge; where another part stands in its way
                    # it would read as a link through that part, so only a stub at the edge is left
                    for c in cur.get("children") or []:
                        b = c.get("lay")
                        if b and c is not hop and b["y"] - 6 < y < b["y"] + b["h"] + 6 and (b["x"] + b["w"] <= px + 1 if side == "left" else b["x"] >= px - 1):
                            px = 44.0 if side == "left" else SCENE_W - 44.0
                            break
                    lay.setdefault("ports", []).append({"link": i, "side": side, "y": r1(y), "part": hop["id"],
                                                          "px": r1(px),
                                                          "other": {"id": other_node["id"], "name": other_node.get("name", ""), "icon": other_node.get("icon")} if other_node else None})
                cur = hop
    for c in node.get("children") or []:
        derive_ports(c, byid)


def merge_ports(node: dict, limit: int = 6) -> None:
    lay = (node.get("scene") or {}).get("lay")
    if lay and lay.get("ports"):
        keep: list[dict] = []
        for side in ("left", "right"):
            ps = sorted((p for p in lay["ports"] if p["side"] == side), key=lambda p: (p["y"], p["link"]))
            if len(ps) > limit:
                extra = len(ps) - (limit - 1)
                ps = ps[:limit - 1] + [{"link": -1, "side": side, "y": ps[limit - 1]["y"], "px": ps[limit - 1]["px"], "part": ps[limit - 1]["part"], "other": None, "more": extra}]
            keep += ps
        lay["ports"] = keep
    for c in node.get("children") or []:
        merge_ports(c, limit)


def bake(root: dict, states: dict | None = None) -> None:
    """Fill `lay` on every child, `scene.lay` on every container, and the ports. Idempotent."""
    set_rollup(root)

    def walk(n: dict) -> None:
        sc = n.get("scene")
        if sc:
            n["_states"] = states or {}
            res = layout(n)
            n.pop("_states", None)
            for c in n.get("children") or []:
                b = res["boxes"].get(c["id"])
                if b:
                    c["lay"] = b
            sc["lay"] = res["lay"]
            n["peek"] = [{"icon": c.get("icon"), "state": eff_state(c)} for c in (n.get("children") or [])[:12]]
            for c in n.get("children") or []:
                walk(c)

    walk(root)
    byid: dict[str, dict] = {}

    def index(n: dict) -> None:
        byid[n["id"]] = n
        for c in n.get("children") or []:
            index(c)

    index(root)
    derive_ports(root, byid)
    merge_ports(root)
