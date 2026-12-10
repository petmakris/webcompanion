"""The depth format: one outline of nodes that is read by zooming, not by scrolling.

A manifest carries `depth: {"root": node, "start"?: id}` next to `groups` and `nodes`. This module is the
Python side of it: the shared constants, the tree walk, the outline index the talk model reads, the
validator (`check_depth`) and the data the page gets (`prepare`). The format is in
the canvas skill's references/depth-contract.md.

`check_depth` (the contract's section 3.4) and `prepare` (section 3.5) are filled in by the canvas engine batch.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Iterator

from . import depth_v2 as V2

DEPTH_TONES = ("real", "withdrawn", "ok", "ready", "open", "neutral")
NODE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def walk(root: dict) -> Iterator[tuple[dict, str | None, int]]:
    """Yield (node, parent_id or None, depth) in preorder, children in their authored order."""
    stack: list[tuple[dict, str | None, int]] = [(root, None, 0)]
    while stack:
        node, parent, depth = stack.pop()
        yield node, parent, depth
        for child in reversed(node.get("children") or []):
            stack.append((child, node.get("id"), depth + 1))


def outline_index(root: dict) -> list[dict]:
    """One row per authored node, preorder: id, title, summary, parent, depth, leaf, tone."""
    if "name" in root and "title" not in root:  # format 2: the name is the title, the claim (`say`) the summary
        return V2.outline_rows(root)
    rows = []
    for node, parent, depth in walk(root):
        rows.append({
            "id": node.get("id"),
            "title": node.get("title", ""),
            "summary": node.get("summary", ""),
            "parent": parent,
            "depth": depth,
            "leaf": not node.get("children"),
            "tone": node.get("tone", "neutral"),
        })
    return rows


# Worst first: the tone a container shows is the worst of its leaves' (a still-open item never looks settled from above).
TONE_ORDER = ("open", "real", "ready", "ok", "withdrawn", "neutral")
BLOCK_KINDS = ("text", "bullets", "code", "chips", "status", "table", "figure", "quote", "svg")
NODE_KEYS = ("id", "title", "summary", "tone", "glyph", "refs", "body", "children")
FORBIDDEN = ("x", "y", "w", "h", "levels", "scale")
MAX_FAN, MAX_DEPTH, MAX_CODE_LINE, WIDE_CODE_LINE = 7, 7, 140, 70
# The glyph names canvas-blocks.js draws (a test keeps the two lists equal).
GLYPH_NAMES = ("github", "file", "workflow", "pr", "run", "release", "link", "ext", "push", "dispatch", "schedule", "webhook",
               "manual", "artifact", "session", "key", "timer", "owner", "rebuild", "check", "block", "open", "dot", "code")
CHIP_KINDS = ("repo", "workflow", "file", "pr", "run", "release", "link", "code")
STATE_TONES = ("ok", "ready", "warn", "bad", "idle")
HTTPS = re.compile(r"^https://\S+$")
HREF = re.compile(r"^(https://\S+|#[A-Za-z0-9][A-Za-z0-9_.-]*)$")
COLOUR = re.compile(r"^#[0-9a-fA-F]{3,8}$")
ON_ATTR = re.compile(r"""\son[a-z]+\s*=""", re.I)
JS_LINK = re.compile(r"""href\s*=\s*["']?\s*javascript:""", re.I)
# What each kind of block may carry (a field not here is an error: the page would ignore it).
BLOCK_FIELDS = {
    "text": {"kind", "text", "src"},
    "bullets": {"kind", "items", "src"},
    "code": {"kind", "title", "lang", "start", "lines", "href", "note", "from", "src"},
    "chips": {"kind", "items", "src"},
    "status": {"kind", "rows", "src"},
    "table": {"kind", "cols", "rows", "src"},
    "figure": {"kind", "value", "unit", "line", "src"},
    "quote": {"kind", "text", "who", "date", "href"},
    "svg": {"kind", "svg", "alt", "src"},
}


def _str(v: Any, limit: int | None = None) -> bool:
    return isinstance(v, str) and bool(v.strip()) and (limit is None or len(v) <= limit)


def _line_text(ln: Any) -> str:
    toks = ln.get("t") if isinstance(ln, dict) else ln
    if not isinstance(toks, list):
        return ""
    return "".join(t[0] for t in toks if isinstance(t, list) and t and isinstance(t[0], str))


def _hidden_handler(s: str) -> bool:
    """An on*= attribute with no space before it, as a browser also reads one: `<svg/onload=`, `<g a=""onclick=`."""
    return any(re.search(r"""[/"']on[a-z]+\s*=""", re.sub(r'"[^"]*"|\'[^\']*\'', '""', tag), re.I) for tag in re.findall(r"<[^<]*", s))


def _code_errors(b: dict, at: str) -> list[str]:
    errs: list[str] = []
    lines = b.get("lines")
    if not isinstance(lines, list) or not lines:
        return [f"{at}.lines: a code block needs lines ([[text, #colour], ...] each); fill them with tools/depth_code.py."]
    for j, ln in enumerate(lines):
        if isinstance(ln, dict) and "gap" in ln:
            continue
        toks = ln.get("t") if isinstance(ln, dict) else ln
        if not isinstance(toks, list) or not all(isinstance(t, list) and len(t) == 2 and isinstance(t[0], str) and isinstance(t[1], str)
                                                 and (t[1] == "" or COLOUR.match(t[1])) for t in toks):
            errs.append(f"{at}.lines[{j}]: tokens of [text, #colour].")
        elif len(_line_text(ln)) > MAX_CODE_LINE:
            errs.append(f"{at}.lines[{j}]: {len(_line_text(ln))} characters; at most {MAX_CODE_LINE}.")
        elif isinstance(ln, dict) and ln.get("m", "") not in ("", "+", "-"):
            errs.append(f"{at}.lines[{j}].m: + or -.")
    for k in ("title", "lang", "note"):
        if k in b and not isinstance(b[k], str):
            errs.append(f"{at}.{k}: must be a string.")
    if "start" in b and not (isinstance(b["start"], int) and not isinstance(b["start"], bool) and b["start"] > 0):
        errs.append(f"{at}.start: the first line's number.")
    if "href" in b and not (isinstance(b["href"], str) and HTTPS.match(b["href"])):
        errs.append(f"{at}.href: an https:// link.")
    fr = b.get("from")
    if fr is not None and not (isinstance(fr, dict) and all(isinstance(fr.get(k), str) for k in ("repo", "ref", "path"))):
        errs.append(f'{at}.from: {{"repo", "ref", "path", "start", "end"}}.')
    return errs


def _block_errors(b: Any, at: str, ids: set[str]) -> list[str]:
    if not isinstance(b, dict):
        return [f"{at}: a block is an object with a kind."]
    kind = b.get("kind")
    if kind not in BLOCK_KINDS:
        return [f"{at}.kind: one of {', '.join(BLOCK_KINDS)}."]
    errs = [f"{at}.{k}: not a field of a {kind} block." for k in b if k not in BLOCK_FIELDS[kind]]
    if "src" in b and not _str(b["src"]):
        errs.append(f"{at}.src: a text naming where it was read.")
    if kind == "text":
        if not _str(b.get("text"), 400):
            errs.append(f"{at}.text: text of at most 400 characters.")
    elif kind == "bullets":
        it = b.get("items")
        if not (isinstance(it, list) and 1 <= len(it) <= 6 and all(_str(x, 140) for x in it)):
            errs.append(f"{at}.items: 1 to 6 lines of at most 140 characters.")
    elif kind == "code":
        errs += _code_errors(b, at)
    elif kind == "chips":
        it = b.get("items")
        if not (isinstance(it, list) and it):
            errs.append(f"{at}.items: a list of {{kind, label, href}}.")
        else:
            for j, c in enumerate(it):
                if not (isinstance(c, dict) and _str(c.get("label")) and isinstance(c.get("href"), str) and HREF.match(c["href"])):
                    errs.append(f"{at}.items[{j}]: {{kind, label, href}} with an https:// or #id href.")
                elif c.get("kind", "link") not in CHIP_KINDS:
                    errs.append(f"{at}.items[{j}].kind: one of {', '.join(CHIP_KINDS)}.")
                elif c["href"].startswith("#") and c["href"][1:] not in ids:
                    errs.append(f"{at}.items[{j}].href: {c['href']} names no node.")
                elif "sub" in c and not isinstance(c["sub"], str):
                    errs.append(f"{at}.items[{j}].sub: must be a string.")
    elif kind == "status":
        rows = b.get("rows")
        if not (isinstance(rows, list) and rows):
            errs.append(f"{at}.rows: a list of {{label, tone, note?}}.")
        else:
            for j, r in enumerate(rows):
                if not (isinstance(r, dict) and _str(r.get("label")) and r.get("tone") in STATE_TONES):
                    errs.append(f"{at}.rows[{j}]: {{label, tone}} with a tone of {', '.join(STATE_TONES)}.")
                elif "note" in r and not isinstance(r["note"], str):
                    errs.append(f"{at}.rows[{j}].note: must be a string.")
    elif kind == "table":
        cols, rows = b.get("cols"), b.get("rows")
        if not (isinstance(cols, list) and 1 <= len(cols) <= 4 and all(_str(c) for c in cols)):
            errs.append(f"{at}.cols: 1 to 4 column names.")
        elif not (isinstance(rows, list) and 1 <= len(rows) <= 8):
            errs.append(f"{at}.rows: 1 to 8 rows.")
        else:
            for j, r in enumerate(rows):
                if not (isinstance(r, list) and len(r) == len(cols)):
                    errs.append(f"{at}.rows[{j}]: {len(cols)} cells, one per column.")
                    continue
                for k, c in enumerate(r):
                    if isinstance(c, dict):
                        if not _str(c.get("t")) or set(c) - {"t", "to"}:
                            errs.append(f"{at}.rows[{j}][{k}]: a string or {{t, to?}}.")
                        elif "to" in c and not (isinstance(c["to"], str) and c["to"] in ids):
                            errs.append(f"{at}.rows[{j}][{k}].to: {c['to']!r} names no node.")
                    elif not isinstance(c, str):
                        errs.append(f"{at}.rows[{j}][{k}]: a string or {{t, to?}}.")
    elif kind == "figure":
        if not _str(b.get("value")):
            errs.append(f'{at}.value: a text, or "Not measured".')
        for k in ("unit", "line"):
            if k in b and not isinstance(b[k], str):
                errs.append(f"{at}.{k}: must be a string.")
    elif kind == "quote":
        for k in ("text", "who", "date"):
            if not _str(b.get(k)):
                errs.append(f"{at}.{k}: a quote needs it, verbatim.")
        if not (isinstance(b.get("href"), str) and HTTPS.match(b["href"])):
            errs.append(f"{at}.href: a quote needs an https:// link to where it was said.")
    elif kind == "svg":
        s = b.get("svg")
        if not (isinstance(s, str) and s.lstrip().startswith("<svg")):
            errs.append(f"{at}.svg: must start with <svg.")
        elif "<script" in s.lower() or ON_ATTR.search(s) or _hidden_handler(s) or JS_LINK.search(s):
            errs.append(f"{at}.svg: no <script>, no on*= attribute and no javascript: link.")
        elif len(s.encode()) > 60_000:
            errs.append(f"{at}.svg: at most 60 KB.")
        if not _str(b.get("alt")):
            errs.append(f"{at}.alt: a text for a screen reader.")
    return errs


def _proved(body: list) -> bool:
    """A leaf is proved by code, a quote, a chip link, or a figure, table, status, list or text that says where it was read."""
    for b in body:
        if not isinstance(b, dict):
            continue
        k = b.get("kind")
        if k in ("code", "quote"):
            return True
        if k == "chips" and any(isinstance(c, dict) and isinstance(c.get("href"), str) and c["href"].startswith("https://")
                              for c in (b["items"] if isinstance(b.get("items"), list) else [])):
            return True
        if k in ("figure", "table", "status", "bullets", "text", "svg") and _str(b.get("src")):
            return True
    return False


def _collect_ids(root: Any) -> list[str]:
    ids: list[str] = []
    stack = [root]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            if isinstance(n.get("id"), str):
                ids.append(n["id"])
            stack += [c for c in n.get("children") or [] if isinstance(c, dict)] if isinstance(n.get("children"), list) else []
    return ids


def _block_errors_v2(b: dict, at: str, ids: set[str]) -> list[str]:
    return _block_errors(b, at, ids)


def check_depth(m: dict) -> list[str]:
    """Errors for a manifest's `depth` key, one line each, as canvas.check words them ("depth.root.children[1].title: ...")."""
    d = m.get("depth")
    if d is None:
        return []
    if V2.is_v2(d):
        return V2.check_v2(m, _block_errors_v2)
    if isinstance(d, dict) and "format" in d:
        return [f"depth.format: 1 (leave it out) or 2, not {d['format']!r}."]
    errs: list[str] = []
    for other in ("groups", "nodes", "session", "comments"):
        if m.get(other):
            errs.append(f"depth: not supported with {other} in v1.")
    if not isinstance(d, dict) or not isinstance(d.get("root"), dict):
        return errs + ['depth: {"root": node, "start"?: id}.']
    for k in d:
        if k not in ("root", "start"):
            errs.append(f"depth.{k}: not a field; the outline is `root` (and `start`).")
    all_ids = _collect_ids(d["root"])
    ids = set(all_ids)
    seen: set[str] = set()
    sums: dict[str, str] = {}
    stack: list[tuple[dict, str, int]] = [(d["root"], "depth.root", 0)]
    while stack:
        n, at, depth = stack.pop()
        kids = n.get("children")
        leaf = not kids
        nid = n.get("id")
        if not (isinstance(nid, str) and NODE_ID.match(nid)):
            errs.append(f"{at}.id: lower-case letters, digits and -, up to 64, starting with a letter or digit.")
        elif nid == "all":
            errs.append(f'{at}.id: "all" is the root in a [[go: all]] tag; pick another id.')
        elif nid in seen:
            errs.append(f"{at}.id: {nid} is used twice; ids are unique across the tree.")
        else:
            seen.add(nid)
        for k in n:
            if k in FORBIDDEN:
                errs.append(f"{at}.{k}: canvas lays out; leave {k} out.")
            elif k not in NODE_KEYS:
                errs.append(f"{at}.{k}: not a field of a node ({', '.join(NODE_KEYS)}).")
        title, summ = n.get("title"), n.get("summary")
        if not _str(title, 100):
            errs.append(f"{at}.title: a sentence stating the claim, at most 100 characters.")
        if not _str(summ, 200):
            errs.append(f"{at}.summary: the node's whole content at its altitude, at most 200 characters.")
        elif summ == title:
            errs.append(f"{at}.summary: must say more than the title.")
        if "tone" in n:
            if not leaf:
                errs.append(f"{at}.tone: only a leaf has a tone; a container shows the roll-up of its leaves.")
            elif n["tone"] not in DEPTH_TONES:
                errs.append(f"{at}.tone: one of {', '.join(DEPTH_TONES)}.")
        if "glyph" in n and n["glyph"] not in GLYPH_NAMES:
            errs.append(f"{at}.glyph: one of {', '.join(GLYPH_NAMES)}.")
        if "refs" in n:
            refs = n["refs"]
            if not isinstance(refs, list) or not all(isinstance(r, str) for r in refs):
                errs.append(f"{at}.refs: a list of node ids.")
            else:
                errs += [f"{at}.refs: {r!r} names no node." for r in refs if r not in ids]
        body = n.get("body", [])
        if not isinstance(body, list):
            errs.append(f"{at}.body: a list of blocks.")
            body = []
        for j, b in enumerate(body):
            errs += _block_errors(b, f"{at}.body[{j}]", ids)
        if not leaf and len(body) > 1:
            errs.append(f"{at}.body: a container has at most one overview block.")
        if kids is not None and not isinstance(kids, list):
            errs.append(f"{at}.children: a list of 2 to {MAX_FAN} nodes.")
            continue
        if kids is not None and len(kids) == 0:
            errs.append(f"{at}.children: leave it out for a leaf, or give 2 to {MAX_FAN}.")
        elif kids is not None and len(kids) == 1:
            errs.append(f"{at}.children: one child; merge it into the parent.")
        elif kids is not None and len(kids) > MAX_FAN:
            errs.append(f"{at}.children: {len(kids)} children; at most {MAX_FAN}, group them under a new layer.")
        if leaf and n.get("tone") != "open" and not _proved(body):
            errs.append(f"{at}.body: a leaf needs a proof (code, a quote, a link, or a figure, table or status with a src); "
                        'or tone "open", saying in its summary what is missing.')
        if depth >= MAX_DEPTH and kids:
            errs.append(f"{at}.children: layer {depth + 2} of at most {MAX_DEPTH + 1}.")
            continue
        bad = [c for c in kids or [] if not isinstance(c, dict)]
        for j, c in enumerate(kids or []):
            if not isinstance(c, dict):
                errs.append(f"{at}.children[{j}]: a node object.")
        if bad:
            kids = [c for c in kids if isinstance(c, dict)]
        sib: dict[str, int] = {}
        for j, c in enumerate(kids or []):
            s = c.get("summary")
            if isinstance(s, str):
                if s in sib:
                    errs.append(f"{at}.children[{j}].summary: the same as children[{sib[s]}]; each sibling says its own thing.")
                sib.setdefault(s, j)
        for j in range(len(kids or []) - 1, -1, -1):
            stack.append((kids[j], f"{at}.children[{j}]", depth + 1))
    start = d.get("start")
    if start is not None and not (isinstance(start, str) and start in ids):
        errs.append(f"depth.start: {start!r} names no node.")
    return errs


def warnings(m: dict) -> list[str]:
    """What is allowed but worth a second look (contract 3.4): a container of more than six, a leaf of more than four blocks."""
    d = m.get("depth")
    if not (isinstance(d, dict) and isinstance(d.get("root"), dict)):
        return []
    if V2.is_v2(d):
        return V2.warnings_v2(m)
    out = []
    for node, _parent, _depth in walk(d["root"]):
        kids, body = node.get("children") or [], node.get("body") or []
        if len(kids) > 6:
            out.append(f"{node.get('id')}: {len(kids)} children; six or fewer read better.")
        if not kids and len(body) > 4:
            out.append(f"{node.get('id')}: {len(body)} blocks on one leaf; one leaf is one claim and one proof.")
        for b in body:
            if isinstance(b, dict) and b.get("kind") == "code":
                wide = sum(1 for ln in b.get("lines") or [] if not (isinstance(ln, dict) and "gap" in ln) and len(_line_text(ln)) > WIDE_CODE_LINE)
                if wide:
                    out.append(f"{node.get('id')}: {wide} code line(s) over {WIDE_CODE_LINE} characters wrap onto a second row.")
    return out


def _worst(tones: list[str]) -> str:
    return min(tones, key=lambda t: TONE_ORDER.index(t) if t in TONE_ORDER else len(TONE_ORDER)) if tones else "neutral"


def prepare(depth: dict) -> dict:
    """The data the page gets (contract 3.5): a copy of the outline where each node has `parent`, `depth`, `leaf` and
    `rollup: {tone, open}`, and a code block's `from.repo` (a path on the author's machine) is dropped."""
    if V2.is_v2(depth):
        return V2.prepare_v2(depth)
    out = copy.deepcopy(depth)

    def visit(node: dict, parent: str | None, level: int) -> tuple[list[str], int]:
        kids = node.get("children") or []
        node["parent"], node["depth"], node["leaf"] = parent, level, not kids
        for b in node.get("body") or []:
            if isinstance(b, dict) and isinstance(b.get("from"), dict):
                b["from"].pop("repo", None)
        if not kids:
            tone = node.get("tone", "neutral")
            node["rollup"] = {"tone": tone, "open": 1 if tone == "open" else 0}
            return [tone], node["rollup"]["open"]
        tones: list[str] = []
        opened = 0
        for c in kids:
            t, o = visit(c, node.get("id"), level + 1)
            tones += t
            opened += o
        node["rollup"] = {"tone": _worst(tones), "open": opened}
        return tones, opened

    visit(out["root"], None, 0)
    return out
