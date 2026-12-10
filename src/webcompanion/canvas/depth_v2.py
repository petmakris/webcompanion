"""The depth format, version 2 (`depth.format: 2`): scenes, not a grid of cards. See references/depth-contract.md, 3b.

A container carries a `scene` (a kind, columns or lanes or bands, links) and 2 to 28 `children`; a leaf carries a `plate`
or `opens` another node. Nobody writes x or y: `scene_layout` places every part in a 1600 x 1000 space at build time.
This module is the validator (`check_v2`), the outline rows talk reads and the data the page gets (`prepare_v2`).
"""
from __future__ import annotations

import copy
import re
from typing import Any

from . import scene_layout as SL

NODE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ICON_KEY = re.compile(r"^[a-z0-9][a-z0-9/-]*$")
ICON = re.compile(r"^data:image/(png|webp|svg\+xml|jpeg);base64,[A-Za-z0-9+/=]+$")
FORMAT2 = 2
NODE_KEYS_V2 = ("id", "name", "line", "say", "icon", "shape", "state", "pill", "badge", "count", "slot", "n", "opens", "scene", "children", "plate")
V1_ONLY = ("title", "summary", "tone", "glyph", "refs", "body")
LAYOUT_KEYS = ("x", "y", "w", "h", "levels", "scale", "lay")
STATES = ("ok", "ready", "warn", "bad", "idle")
LINK_KINDS = ("ribbon", "call", "trigger", "rail")
SCENE_KEYS = ("kind", "caption", "cols", "lanes", "steps", "bands", "groups", "rail", "links", "legend")
FIELD_WORDS = 320
DEPTH_KEYS = ("format", "root", "start", "icons", "states")
LIMITS = {"name": 28, "identifier": 40, "line": 48, "pill": 22, "say": 200, "badge": 6, "caption": 160, "bead": 16, "legend": 200}
MAX_CHILDREN, MAX_HEAVY, MAX_LIGHT, MAX_FIELD_TILES, MAX_LINKS, MAX_LAYERS, MAX_FIELDS = 28, 12, 22, 64, 18, 8, 4
SCENE_WORDS, SCENE_WORDS_WARN = 140, 120
VERBS = {"is", "are", "was", "were", "has", "have"}
BLOCK_KINDS_V2 = ("text", "bullets", "code", "chips", "status", "table", "figure", "quote", "svg", "ref", "tree")
STATE_TONE = {"ok": "ok", "ready": "ready", "warn": "open", "bad": "real", "idle": "withdrawn"}
CHAIN = re.compile(r"steps? \d+ (to|-) \d+", re.I)


def is_v2(d: Any) -> bool:
    return isinstance(d, dict) and d.get("format") == FORMAT2


def _s(v: Any, limit: int | None = None) -> bool:
    return isinstance(v, str) and bool(v.strip()) and (limit is None or len(v) <= limit)


def _walk(node: dict, at: str = "depth.root", depth: int = 0, parent: dict | None = None):
    yield node, at, depth, parent
    kids = node.get("children")
    for j, c in enumerate(kids if isinstance(kids, list) else []):
        if isinstance(c, dict):
            yield from _walk(c, f"{at}.children[{j}]", depth + 1, node)


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _slot(c: dict) -> dict:
    return c["slot"] if isinstance(c.get("slot"), dict) else {}


def _order(c: dict) -> float:
    v = _slot(c).get("order", 99)
    return v if _num(v) else 99


def _kind(node: dict | None) -> str | None:
    """The kind of a node's scene, or None when it has no scene or one of no known kind."""
    sc = (node or {}).get("scene")
    return sc["kind"] if isinstance(sc, dict) and sc.get("kind") in SL.KINDS else None


def _drawable(c: dict) -> bool:
    """Whether the layout can place a part: what it reads is of the type it reads. check_v2 says what is not."""
    return (_s(c.get("name")) and all(isinstance(c.get(k) or "", str) for k in ("line", "pill", "badge", "icon"))
            and (c.get("state") is None or c["state"] in STATES) and (c.get("shape") is None or c["shape"] in SL.SHAPES)
            and ("slot" not in c or isinstance(c["slot"], dict)) and all(k not in c or _num(c[k]) for k in ("count", "n")))


def _words(node: dict) -> int:
    n = 0
    sc = node.get("scene") or {}
    for c in node.get("children") or []:
        shape = c.get("shape") or SL.DEFAULT_SHAPE.get(sc.get("kind"), "card")
        # only a card and a hero show their line; a tile shows its pill only when one is written on it
        for k in ("name", "pill", "badge") + (("line",) if shape in ("card", "hero") else ()):
            n += len(str(c.get(k) or "").split())
    n += len(str(sc.get("caption") or "").split())
    for col in (sc.get("cols") or []) + (sc.get("lanes") or []) + (sc.get("steps") or []) + (sc.get("bands") or []) + (sc.get("groups") or []):
        n += len(str(col.get("title") or "").split()) if isinstance(col, dict) else 0
    for l in sc.get("links") or []:
        n += len(str((l or {}).get("bead") or "").split())
    return n


def check_v2(m: dict, plate_errors=None) -> list[str]:
    """Errors for a format-2 manifest's `depth`, one line each. `plate_errors(block, at, ids)` checks a v1 block."""
    d = m["depth"]
    errs: list[str] = []
    for other in ("groups", "nodes", "session", "comments"):
        if m.get(other):
            errs.append(f"depth: not supported with {other}.")
    for k in d:
        if k not in DEPTH_KEYS:
            errs.append(f"depth.{k}: not a field of a format 2 depth ({', '.join(DEPTH_KEYS)}).")
    if not isinstance(d.get("root"), dict):
        return errs + ['depth: {"format": 2, "root": node, "icons": {...}}.']
    icons = d.get("icons") or {}
    if not isinstance(icons, dict):
        errs.append("depth.icons: an object of key to data URI.")
        icons = {}
    for k, v in icons.items():
        if not ICON_KEY.match(str(k)):
            errs.append(f"depth.icons.{k}: a key of lower-case letters, digits, / and -.")
        if not (isinstance(v, str) and ICON.match(v)):
            errs.append(f"depth.icons.{k}: a data:image/(png|webp|svg+xml|jpeg);base64 URI.")
    states = d.get("states")
    if states is not None:
        if not isinstance(states, dict) or len(states) > 5:
            errs.append("depth.states: at most 5 of ok, ready, warn, bad, idle, each {word}.")
        else:
            for k, v in states.items():
                if k not in STATES or not (isinstance(v, dict) and _s(v.get("word"), 22)):
                    errs.append(f"depth.states.{k}: one of {', '.join(STATES)} with a word of at most 22 characters.")
    all_nodes = list(_walk(d["root"]))
    ids = [n.get("id") for n, *_ in all_nodes]
    idset = {i for i in ids if isinstance(i, str)}
    seen: set[str] = set()
    used_states: set[str] = set()
    fields = 0
    byid = {n.get("id"): n for n, *_ in all_nodes if isinstance(n.get("id"), str)}
    if d.get("start") is not None and not (isinstance(d["start"], str) and d["start"] in idset):
        errs.append(f"depth.start: {d['start']!r} names no node.")
    for node, at, depth, parent in all_nodes:
        nid = node.get("id")
        if not (isinstance(nid, str) and NODE_ID.match(nid)):
            errs.append(f"{at}.id: lower-case letters, digits and -, up to 64, starting with a letter or digit.")
        elif nid == "all":
            errs.append(f'{at}.id: "all" is the root in a [[go: all]] tag; pick another id.')
        elif nid in seen:
            errs.append(f"{at}.id: {nid} is used twice; ids are unique across the tree.")
        else:
            seen.add(nid)
        for k in node:
            if k in V1_ONLY:
                errs.append(f"{at}.{k}: a format 1 field; format 2 has name, line and say.")
            elif k in LAYOUT_KEYS:
                errs.append(f"{at}.{k}: canvas lays out; leave {k} out.")
            elif k not in NODE_KEYS_V2:
                errs.append(f"{at}.{k}: not a field of a node ({', '.join(NODE_KEYS_V2)}).")
        name = node.get("name")
        if not _s(name):
            errs.append(f"{at}.name: a noun, at most {LIMITS['name']} characters ({LIMITS['identifier']} for an identifier).")
        else:
            lim = LIMITS["identifier"] if SL.identifier(name) else LIMITS["name"]
            if len(name) > lim:
                errs.append(f"{at}.name: {len(name)} characters; at most {lim}.")
            elif ". " in name or name.rstrip().endswith((".", "…")) and not SL.identifier(name) or "..." in name:
                errs.append(f"{at}.name: a noun, never a sentence or an ellipsis.")
            elif not SL.identifier(name) and VERBS & set(name.lower().split()):
                errs.append(f"{at}.name: a noun phrase has no is, are, was, were, has or have.")
            if CHAIN.search(name):
                errs.append(f"{at}.name: {name!r} hides a chain of steps; show each step.")
        for k in ("line", "pill", "say", "badge"):
            if k in node and not _s(node[k], LIMITS[k]):
                errs.append(f"{at}.{k}: a text of at most {LIMITS[k]} characters.")
        if "count" in node and not (isinstance(node["count"], int) and not isinstance(node["count"], bool) and node["count"] >= 0):
            errs.append(f"{at}.count: a whole number.")
        if "n" in node and not (isinstance(node["n"], int) and not isinstance(node["n"], bool)):
            errs.append(f"{at}.n: the step's number.")
        if "state" in node:
            if node["state"] not in STATES:
                errs.append(f"{at}.state: one of {', '.join(STATES)}.")
            else:
                used_states.add(node["state"])
        shape = node.get("shape")
        if shape is not None and shape not in SL.SHAPES:
            errs.append(f"{at}.shape: one of {', '.join(SL.SHAPES)}.")
        # the icon
        icon = node.get("icon")
        if icon is not None and not (isinstance(icon, str) and icon in icons):
            errs.append(f"{at}.icon: {icon!r} is not a key of depth.icons.")
        kids = node.get("children")
        sc = node.get("scene")
        plate = node.get("plate")
        opens = node.get("opens")
        container = sc is not None or kids is not None
        parent_kind = _kind(parent)
        eff_shape = shape or (SL.DEFAULT_SHAPE.get(parent_kind) if parent_kind else None)
        if parent is not None and icon is None and eff_shape not in ("step", "bead") and "n" not in node:      # a part with a number shows the number where its picture would be
            errs.append(f"{at}.icon: required (a key of depth.icons) except on a step or a bead.")
        if parent is None and icon is None:
            errs.append(f"{at}.icon: the root needs an icon.")
        # shape of node: container, plate or alias
        if container:
            if sc is None or kids is None:
                errs.append(f"{at}: a container has both scene and children.")
            if sc is not None and not isinstance(sc, dict):
                errs.append(f"{at}.scene: an object {{kind, links, ...}}.")
            if kids is not None and not isinstance(kids, list):
                errs.append(f"{at}.children: a list of nodes.")
            for j, c in enumerate(kids if isinstance(kids, list) else []):
                if not isinstance(c, dict):
                    errs.append(f"{at}.children[{j}]: a node object.")
            if plate is not None or opens is not None:
                errs.append(f"{at}: a container has no plate and no opens.")
        else:
            if parent is None:
                errs.append(f"{at}: the root has a scene and children; it is what the page opens on.")
            n = sum(1 for x in (plate, opens) if x is not None)
            if n != 1:
                errs.append(f"{at}: a leaf has exactly one of plate or opens.")
            if opens is not None and (not isinstance(opens, str) or opens not in idset):
                errs.append(f"{at}.opens: {opens!r} names no node.")
            elif opens is not None and byid[opens].get("opens") is not None:
                errs.append(f"{at}.opens: {opens!r} {'is this node itself' if opens == nid else 'opens another node'}; name the node to land on.")
        if plate is not None:
            errs += _plate_errors(plate, f"{at}.plate", idset, plate_errors)
        if "slot" in node and not isinstance(node["slot"], dict):
            errs.append(f"{at}.slot: an object of {{col, row, lane, step, band, group, side, order, weight}}.")
        if depth >= MAX_LAYERS and kids:
            errs.append(f"{at}.children: layer {depth + 2} of at most {MAX_LAYERS}.")
        if container and isinstance(sc, dict) and isinstance(kids, list):
            errs += _scene_errors(node, at, byid, depth, parent_kind)
            if sc.get("kind") == "field":
                fields += 1
    if fields > MAX_FIELDS:
        errs.append(f"depth: {fields} field scenes; at most {MAX_FIELDS} (a field is the last resort).")
    if len(used_states) > 5:
        errs.append("depth: at most 5 distinct states.")
    return errs


def _plate_errors(plate: Any, at: str, ids: set[str], block_errors) -> list[str]:
    if not isinstance(plate, dict):
        return [f"{at}: {{caption?, blocks: [...]}}."]
    errs = [f"{at}.{k}: not a field of a plate." for k in plate if k not in ("caption", "blocks")]
    if "caption" in plate and not _s(plate["caption"], 140):
        errs.append(f"{at}.caption: at most 140 characters.")
    blocks = plate.get("blocks")
    if not isinstance(blocks, list) or not 1 <= len(blocks) <= 3:
        return errs + [f"{at}.blocks: 1 to 3 blocks, one of them the proof."]
    prose = 0
    proved = False
    for j, b in enumerate(blocks):
        a = f"{at}.blocks[{j}]"
        if not isinstance(b, dict):
            errs.append(f"{a}: a block is an object with a kind.")
            continue
        kind = b.get("kind")
        if kind == "ref":
            errs += [f"{a}.{k}: not a field of a ref block." for k in b if k not in ("kind", "file", "line", "quote", "href")]
            if not (_s(b.get("file")) and isinstance(b.get("line"), int) and _s(b.get("quote"), 300)):
                errs.append(f"{a}: a ref needs file, line (a number) and the quoted line.")
            if "href" in b and not (isinstance(b["href"], str) and b["href"].startswith("https://")):
                errs.append(f"{a}.href: an https:// link.")
            proved = True
        elif kind == "tree":
            rows = b.get("rows")
            errs += [f"{a}.{k}: not a field of a tree block." for k in b if k not in ("kind", "rows", "src")]
            if not (isinstance(rows, list) and 1 <= len(rows) <= 24 and all(isinstance(r, dict) and _s(r.get("path")) and isinstance(r.get("depth"), int) for r in rows)):
                errs.append(f"{a}.rows: 1 to 24 rows of {{path, depth, dir?}}.")
            proved = True
        elif kind in BLOCK_KINDS_V2 and block_errors:
            errs += block_errors(b, a, ids)
            if kind in ("code", "quote") or _s(b.get("src")):
                proved = True
        else:
            errs.append(f"{a}.kind: one of {', '.join(BLOCK_KINDS_V2)}.")
        if kind == "text" and _s(b.get("text")):
            prose += len(b["text"].split())
            if len(b["text"].split()) > 60:
                errs.append(f"{a}.text: at most 60 words.")
        if kind == "bullets":
            prose += sum(len(str(i).split()) for i in b["items"]) if isinstance(b.get("items"), list) else 0
    if prose > 60:
        errs.append(f"{at}: {prose} words of prose; at most 60.")
    if not proved:
        errs.append(f"{at}: a plate needs a proof (a ref, code, a quote, or a block with a src).")
    return errs


def _contains(node: dict, target: str) -> bool:
    return any(n.get("id") == target for n, *_ in _walk(node))


def _scene_errors(node: dict, at: str, byid: dict, depth: int, parent_kind: str | None) -> list[str]:
    sc, kids = node["scene"], node["children"]
    errs: list[str] = []
    kind = sc.get("kind")
    for k in sc:
        if k not in SCENE_KEYS:
            errs.append(f"{at}.scene.{k}: not a field of a scene ({', '.join(SCENE_KEYS)}).")
    if kind not in SL.KINDS:
        return errs + [f"{at}.scene.kind: one of {', '.join(SL.KINDS)}."]
    if "caption" in sc and not _s(sc["caption"], LIMITS["caption"]):
        errs.append(f"{at}.scene.caption: at most {LIMITS['caption']} characters.")
    if not 2 <= len(kids) <= (MAX_FIELD_TILES if kind == "field" else MAX_CHILDREN):
        errs.append(f"{at}.children: {len(kids)} parts; 2 to {MAX_CHILDREN}.")
    kids = [c for c in kids if isinstance(c, dict)]
    kid_ids = [c.get("id") for c in kids]
    if not all(isinstance(i, str) for i in kid_ids):
        return errs   # a part with no id: that is said of the part, and nothing here can be about it
    lg = sc.get("legend")
    if lg is not None and not (isinstance(lg, dict) and _s(lg.get("read", "x"), LIMITS["legend"])):
        errs.append(f"{at}.scene.legend: {{read}}, a text of at most {LIMITS['legend']} characters.")
    rail = sc.get("rail")
    rail_ids: list[str] = []
    if rail is not None:
        if kind == "loop":
            errs.append(f"{at}.scene.rail: a loop has no rail.")
        if not (isinstance(rail, dict) and isinstance(rail.get("members"), list) and rail["members"]):
            errs.append(f"{at}.scene.rail: {{title, icon?, members: [part ids]}}.")
        else:
            rail_ids = list(rail["members"])
            errs += [f"{at}.scene.rail.members: {i!r} is not a child." for i in rail_ids if i not in kid_ids]
    # heavy and light
    heavy = light = 0
    for c in kids:
        sh = c.get("shape") or SL.DEFAULT_SHAPE[kind]
        if c.get("id") in rail_ids:
            sh = "medallion"
        if sh in ("card", "hero"):      # a compact card is a light part: a name and a picture, no line
            heavy += 1
        elif kind != "field":
            light += 1
    if heavy > MAX_HEAVY or light > MAX_LIGHT:
        errs.append(f"{at}.children: {heavy} heavy and {light} light parts; at most {MAX_HEAVY} and {MAX_LIGHT}.")
    if kind == "field" and len(kids) > MAX_FIELD_TILES:
        errs.append(f"{at}.children: {len(kids)} tiles; at most {MAX_FIELD_TILES}.")
    # slots
    allowed = SL.SLOT_KEYS[kind]
    for c in kids:
        sl = c.get("slot") or {}
        if not isinstance(sl, dict):
            continue
        for k in sl:
            if k in LAYOUT_KEYS:
                errs.append(f"{at}.children[{c.get('id')}].slot.{k}: canvas lays out.")
            elif k not in allowed and k != "weight" and k != "order":
                errs.append(f"{at}.children[{c.get('id')}].slot.{k}: a {kind} scene does not read {k}.")
        if "weight" in sl and not (isinstance(sl["weight"], int) and 1 <= sl["weight"] <= 5):
            errs.append(f"{at}.children[{c.get('id')}].slot.weight: 1 to 5.")
        for k in ("order", "row"):
            if k in sl and k in allowed | {"order"} and not _num(sl[k]):
                errs.append(f"{at}.children[{c.get('id')}].slot.{k}: a number.")
    # declared lists
    def titled(key: str, lo: int, hi: int) -> list[str]:
        v = sc.get(key)
        if v is None:
            return []
        if not (isinstance(v, list) and lo <= len(v) <= hi and all(isinstance(x, dict) and isinstance(x.get("id"), str) and _s(x.get("title")) for x in v)):
            errs.append(f"{at}.scene.{key}: {lo} to {hi} of {{id, title}}.")
            return []
        return [x["id"] for x in v]
    cols = titled("cols", 1, 5)
    lanes = titled("lanes", 2, 5)
    steps = titled("steps", 3, 7)
    bands = titled("bands", 2, 5)
    groups = titled("groups", 1, 7)
    for key, lst in (("cols", cols),):
        for x in sc[key] if isinstance(sc.get(key), list) else []:
            if isinstance(x, dict) and x.get("span", 1) not in (1, 2):
                errs.append(f"{at}.scene.cols: span is 1 or 2.")
            if isinstance(x, dict) and x.get("count", "parts") not in ("sum", "parts", "none"):
                errs.append(f"{at}.scene.cols: count is sum, parts or none.")
    for c in kids:
        sl = c.get("slot") or {}
        if not isinstance(sl, dict):
            continue
        for key, lst, slotkey in (("cols", cols, "col"), ("lanes", lanes, "lane"), ("steps", steps, "step"), ("bands", bands, "band"), ("groups", groups, "group")):
            if slotkey in sl and sl[slotkey] not in lst:
                errs.append(f"{at}.children[{c.get('id')}].slot.{slotkey}: {sl[slotkey]!r} names none of the scene's {key}.")
    # links
    links = sc.get("links")
    if not isinstance(links, list):
        errs.append(f"{at}.scene.links: a list of links.")
        links = []
    if len(links) > MAX_LINKS:
        errs.append(f"{at}.scene.links: {len(links)} links; at most {MAX_LINKS}, merge strands that share an end.")
    touched: set[str] = set()
    good: list[dict] = []
    for j, l in enumerate(links):
        a = f"{at}.scene.links[{j}]"
        if not isinstance(l, dict):
            errs.append(f"{a}: an object {{from, to, kind}}.")
            continue
        for k in l:
            if k not in ("from", "to", "kind", "bead", "weight", "state", "via"):
                errs.append(f"{a}.{k}: not a field of a link.")
        lk = l.get("kind", "ribbon")
        if lk not in LINK_KINDS:
            errs.append(f"{a}.kind: one of {', '.join(LINK_KINDS)}.")
            continue
        if lk == "rail":
            if l.get("to") != "rail" or not (l.get("from") in cols + groups + kid_ids):
                errs.append(f'{a}: a rail link goes from a column, group or part to "rail".')
            continue
        if l.get("from") not in kid_ids or l.get("to") not in kid_ids:
            errs.append(f"{a}: from and to are children of this scene.")
            continue
        if "bead" in l and not _s(l["bead"], LIMITS["bead"]):
            errs.append(f"{a}.bead: at most {LIMITS['bead']} characters.")
        if "weight" in l and not (isinstance(l["weight"], int) and 1 <= l["weight"] <= 6):
            errs.append(f"{a}.weight: 1 to 6.")
        if "state" in l and l["state"] not in STATES:
            errs.append(f"{a}.state: one of {', '.join(STATES)}.")
        via = l.get("via")
        if via is not None:
            if not isinstance(via, dict):
                errs.append(f"{a}.via: {{from?, to?}} of deep ids.")
            else:
                for end in ("from", "to"):
                    if end in via:
                        head = byid.get(l[end])
                        if not (head and isinstance(via[end], str) and via[end] in byid and _contains(head, via[end])):
                            errs.append(f"{a}.via.{end}: {via[end]!r} is not inside {l[end]!r}.")
        touched |= {l["from"], l["to"]}
        good.append(l)
    # kind minimums
    parts = [c for c in kids if c.get("id") not in rail_ids]
    if kind == "flow":
        heads = sc["cols"] if cols else []      # only when the columns are well formed
        sub = sum(2 if c.get("span", 1) == 2 else 1 for c in heads) if heads else None
        if sub is not None and sub < (2 if rail else 3):
            errs.append(f"{at}.scene: a flow has at least 3 columns (2 with a rail).")
        if sub is not None and sub > 5:
            errs.append(f"{at}.scene.cols: at most 5 sub-columns.")
        order = {c["id"]: i for i, c in enumerate(heads)}
        colof = {c["id"]: _slot(c)["col"] for c in kids if isinstance(_slot(c).get("col"), str)}
        for l in good:
            if l.get("kind", "ribbon") == "ribbon" and colof.get(l["from"]) in order and colof.get(l["to"]) in order and order[colof[l["to"]]] < order[colof[l["from"]]]:
                errs.append(f"{at}.scene.links: a ribbon {l['from']} to {l['to']} runs right to left; reverse it or make it a call.")
        if len(parts) > 5:
            ins = {c["id"]: 0 for c in parts}
            outs = dict(ins)
            for l in good:
                if l["from"] in outs and l["to"] in ins:
                    outs[l["from"]] += 1
                    ins[l["to"]] += 1
            if all(ins[i] <= 1 and outs[i] <= 1 for i in ins):
                errs.append(f"{at}.scene: a pure chain of {len(parts)} parts is a list with arrows; use lanes, loop or group the steps.")
    elif kind == "hub":
        heroes = [c for c in kids if c.get("shape") == "hero"]
        if len(heroes) != 1:
            errs.append(f"{at}.scene: a hub has exactly one hero part.")
        else:
            hid = heroes[0]["id"]
            for l in good:
                if hid not in (l["from"], l["to"]):
                    errs.append(f"{at}.scene.links: every link of a hub touches its hero ({hid}).")
            for c in parts:
                if c is not heroes[0] and c["id"] not in touched:
                    errs.append(f"{at}.children: {c['id']} is not joined to the hub's hero.")
        if len(parts) > 10:
            errs.append(f"{at}.children: a hub has at most 10 parts.")
    elif kind == "stack":
        if not bands:
            errs.append(f"{at}.scene.bands: a stack needs 2 to 5 bands.")
        for b in bands:
            if not any(_slot(c).get("band") == b for c in kids):
                errs.append(f"{at}.scene.bands: band {b!r} holds no part.")
        bandof = {c["id"]: _slot(c).get("band") for c in kids}
        linked = {(bands.index(bandof[l["from"]]), bands.index(bandof[l["to"]])) for l in good if bandof.get(l["from"]) in bands and bandof.get(l["to"]) in bands}
        for i in range(len(bands) - 1):
            if (i, i + 1) not in linked and (i + 1, i) not in linked:
                errs.append(f"{at}.scene.links: bands {bands[i]!r} and {bands[i + 1]!r} are not linked.")
    elif kind == "loop":
        if not 3 <= len(parts) <= 8:
            errs.append(f"{at}.children: a loop has 3 to 8 parts.")
        elif good:
            order = sorted(parts, key=_order)
            if not any(l["from"] == order[-1]["id"] and l["to"] == order[0]["id"] for l in good):
                errs.append(f"{at}.scene.links: a loop needs a link from the last part ({order[-1]['id']}) back to the first ({order[0]['id']}).")
    elif kind == "lanes":
        if not lanes or not steps:
            errs.append(f"{at}.scene: lanes need 2 to 5 lanes and 3 to 7 steps.")
        for lane in lanes:
            if not any(_slot(c).get("lane") == lane for c in kids):
                errs.append(f"{at}.scene.lanes: lane {lane!r} holds no part.")
        laneof = {c["id"]: _slot(c).get("lane") for c in kids}
        if good and not any(laneof.get(l["from"]) != laneof.get(l["to"]) for l in good):
            errs.append(f"{at}.scene.links: at least one link crosses lanes.")
    elif kind == "timeline":
        if len(parts) < 3:
            errs.append(f"{at}.children: a timeline has at least 3 stations.")
        for c in parts:
            if not isinstance(c.get("slot"), dict) or "order" not in c["slot"]:
                errs.append(f"{at}.children[{c.get('id')}].slot.order: stations carry their order.")
    elif kind == "field":
        if depth < 2:
            errs.append(f"{at}.scene: a field is the last resort: level 2 or deeper only.")
        if parent_kind == "field":
            errs.append(f"{at}.scene: a field inside a field.")
        if not 2 <= len(groups) <= 7:
            errs.append(f"{at}.scene.groups: a field has 2 to 7 clusters.")
        if not rail:
            errs.append(f"{at}.scene.rail: a field needs a rail.")
        for c in kids:
            if c.get("id") in rail_ids:
                continue
            if c.get("children") or c.get("scene"):
                errs.append(f"{at}.children[{c.get('id')}]: the tiles of a field are leaves.")
            if not (c.get("badge") or c.get("pill") or "n" in c):
                errs.append(f"{at}.children[{c.get('id')}]: a tile carries a badge, a pill or a number with a real value.")
    # no loose cards
    if kind != "field":
        for c in kids:
            cid = c.get("id")
            if cid in touched or cid in rail_ids:
                continue
            if kind == "flow" and any(l.get("kind") == "rail" and l.get("from") == _slot(c).get("col") for l in links if isinstance(l, dict)):
                continue
            errs.append(f"{at}.children: {cid} is not touched by a link and is not in the rail.")
    # layout, capacity and text fit
    if not errs and all(_drawable(c) for c in kids):
        res = SL.layout(node)
        errs += [f"{at}: {p}" for p in res["problems"]]
        cap = FIELD_WORDS if kind == "field" else SCENE_WORDS      # a field is a catalogue: its tiles' names are what one zooms in for
        if _words(node) > cap:
            errs.append(f"{at}.scene: {_words(node)} words in view; at most {cap}.")
    return errs


def warnings_v2(m: dict) -> list[str]:
    d = m.get("depth")
    out: list[str] = []
    if not (is_v2(d) and isinstance(d.get("root"), dict)):
        return out
    for node, at, depth, parent in _walk(d["root"]):
        if node.get("scene"):
            w = _words(node)
            if SCENE_WORDS_WARN < w <= SCENE_WORDS:
                out.append(f"{node.get('id')}: {w} words in view; 120 or fewer read better.")
            links = [l for l in node["scene"].get("links") or [] if isinstance(l, dict)]
            if node["scene"].get("kind") == "field" and node["scene"].get("rail") and not any(l.get("kind") == "rail" for l in links):
                pass
    return out


def outline_rows(root: dict) -> list[dict]:
    """The rows talk reads, same keys as format 1. Aliases (`opens`) are left out: a `go` to one lands on its owner."""
    rows = []
    stack = [(root, None, 0)]
    while stack:
        node, parent, depth = stack.pop()
        if not node.get("opens"):
            rows.append({"id": node.get("id"), "title": node.get("name", ""), "summary": node.get("say") or node.get("line") or "",
                         "parent": parent, "depth": depth, "leaf": not node.get("children"),
                         "tone": STATE_TONE.get(node.get("state"), "neutral")})
        for c in reversed(node.get("children") or []):
            stack.append((c, node.get("id"), depth + 1))
    return rows


def prepare_v2(depth: dict) -> dict:
    out = copy.deepcopy(depth)

    def visit(node: dict, parent: str | None, level: int) -> None:
        kids = node.get("children") or []
        node["parent"], node["depth"], node["leaf"] = parent, level, not kids
        for c in kids:
            visit(c, node.get("id"), level + 1)

    visit(out["root"], None, 0)
    SL.bake(out["root"], out.get("states") or {})
    # an alias knows its owner's name and icon for the corner arrow
    byid: dict[str, dict] = {}
    stack = [out["root"]]
    while stack:
        n = stack.pop()
        byid[n["id"]] = n
        stack += n.get("children") or []
    for n in byid.values():
        if n.get("opens") and n["opens"] in byid:
            n["target"] = {"id": n["opens"], "name": byid[n["opens"]].get("name", "")}
    return out
