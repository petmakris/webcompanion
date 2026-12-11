"""The canvas viewer: a set of screenshots as one Figma-like page that pans and zooms.

A manifest (JSON) names the groups, their boards and each board's shots; `build` writes a folder
with one self-contained index.html, the images, and thumbnails made here. `check` validates a
manifest. `template` writes the page with no data in it, for a project that cannot reach this
repo to vendor and fill in itself. See the canvas skill.

Manifest:

    {
      "title": "Shop journey", "subtitle": "…", "id": "shop",
      "status": {"kind": "passed", "label": "Passed"},          optional chip by the title
      "meta": ["Run 29 Oct 2026, 18:10", "12 min"],              optional lines under it
      "banner": "The run failed in …",                            optional alert
      "brief": [{"heading": "Problem to solve", "text": "…"}],    optional, a neutral panel of short boxes
      "session": {"kind": "journey", "slug": "shop", "cwd": "/path/to/the/app's/checkout",
                  "title": "Shop journey", "reruns": true},              optional, see below
      "comments": {"canvas": "shop", "name": "Shop",
                   "scopes": {"app": "This app", "both": "Both apps"}},   only with a session
      "board_width": 480,                                         the first shot's drawn width
      "fit": "page",                                              optional: "screen" (default) or "page", see below
      "groups": [
        {"name": "Account", "id": "account", "status": "passed", "note": "2 min", "empty": "Not run.",
         "boards": [
           {"number": 1, "title": "Sign in", "caption": "How it is reached …",
            "id": "account/01-sign-in",                           optional, see below
            "status": "failure", "error": "…",                    a failure board, optional
            "shots": [
              {"label": "Desktop", "file": "01-sign-in.png", "width": 1600, "height": 1000,
               "viewport": {"width": 1600, "height": 1000}},
              {"label": "Phone", "file": "01-sign-in.phone.png", "width": 390, "height": 844,
               "viewport": {"width": 390, "height": 844}}]}]}]
    }

`fit` is how a full-page shot starts on the canvas, until the person picks with the toolbar's switch (kept per
canvas in the browser): "screen" draws its first screen (the viewport's height, the rest behind a ↓), "page" its
whole image, so a board is as tall as its tallest shot and every comment's pin shows. Use "page" for long pages
someone reviews; "screen" for a quick look across many boards.

A group can ask one question (opt-in; a group without `question` draws as before). Its options are columns and
its boards the cells: each board names its `option` and its `row` (a state, such as "closed" or "typing"), and boards
of one row line up. The page draws the question above the grid, each option's name and why at the top of its column,
and, on a canvas with comments, a Pick button under it. A pick is an ordinary comment on that column's first board,
"Picked “<name>” for: <question>" with the person's note under it, so Send, `pending` and `reply` carry it as they
carry any comment; one pick a question, picking again replaces it. An option with `"now": true` is how it is today:
it is drawn first, muted, and cannot be picked.

      {"name": "Drawer", "id": "drawer", "question": "Which drawer should Talk use?",
       "options": [{"id": "now", "name": "Now", "why": "Today's controls.", "now": true},
                   {"id": "grow", "name": "Grows with the text", "why": "One box, a Full screen button."}],
       "boards": [{"number": 1, "title": "Closed", "option": "now", "row": "closed", "shots": [...]},
                  {"number": 2, "title": "Closed", "option": "grow", "row": "closed", "shots": [...]}]}

A board's `number` is shown beside its title. Without ids it must be unique on the canvas: #board-<n>
(or #<n>) links and comments go by it. A board's `id` (letters, digits and - _ . /, up to 160) is its lasting
name instead, unique on the canvas: #board-<id> links and comments go by it, so a canvas whose
groups each number their boards from 1 can give every board an id and repeat numbers.

A canvas with a `session` lives in a webcompanion session (contract in docs/contract.md of the
webcompanion repository): `build` finds the live session of that kind and slug, or reopens or creates it
(in `cwd`), registers the built folder as its page (`wc-boot.js`, which opens `assets/index.html`),
and puts its sid and link in the page. The page then keeps its comments in the session's threads
(one thread per board, each message one op of canvas-store.js); its link is the session's page,
so build it outside ~/Outbox. With `reruns`, every group whose
`id` is set gets a Re-run button and the toolbar Re-run all and Send: each is an event on the
session for the Claude session attached to it (`webcompanion-canvas attach <slug>`, which glasshouse's
`/canvas attach` and `/journey` run; Send's batch waits in the comments while none is), and the group shows
the run's state from the session's `run/<group id>` item. Without the daemon the canvas builds
without its session and says so.

A canvas of nodes instead of screenshots (semantic zoom): `nodes` places cards by hand or by a generator, and
each card shows more as the view zooms in. A manifest with `nodes` may have no `groups`.

      "nodes": {
        "levels": [0.46, 0.98],           the zoom from which every card shows its level 1, then its level 2
        "start_narrow": {"w": 1340, "h": 1400},   on a screen under 600 px wide, start fitted to this much of the top left, not the whole
        "variants": [{"id": "today", "label": "Today"}, {"id": "target", "label": "Target"}],
                                          optional toggle; a frame, node or edge with a `variant` shows only in it
        "frames": [{"id": "f1", "x": 0, "y": 0, "w": 3000, "h": 4000, "title": "Today", "variant": "today",
                    "shape": "panel" | "heading" | "funnel", "narrow": 360,   a panel, a heading set on the backdrop, or a funnel narrowing to `narrow`
                    "subtitle": "a line under the title",
                    "legend": [{"tone": "warn", "label": "Blocked", "note": "what it means"}]}],
        "items": [{"id": "s0", "x": 40, "y": 120, "w": 2200, "h": 560, "title": "Back-end API",
                   "shape": "card" | "pill",          a pill is a small token on the way (its `title` in monospace, a `glyph`)
                   "icon": "data:image/webp;base64,…",   the card's picture (a data URI, so the page stays one file)
                   "kicker": "source", "badge": "shop", "tone": "event" | "hand" | "manual" | "source" | "store" | "ok" | "ready" | "warn" | "bad",
                   "state": {"tone": "ok" | "ready" | "warn" | "bad" | "idle", "label": "Blocked: token", "short": "Blocked"},
                   "variant": "today", "href": "https://…" | "#node-id",
                   "glance": ["a short line"],                          level 0, with the picture, the title and the state: counter-scaled so it stays readable
                   "summary": "one line under the title",              levels 1 and 2
                   "chips": [{"kind": "repo" | "workflow" | "file" | "pr" | "run" | "release" | "link" | "code",
                              "label": "acme/shop", "sub": ".github/workflows/x.yml", "href": "https://…",
                              "state": "open", "tone": "warn"}],       link chips, with the kind's mark
                   "trigger": {"glyph": "push" | "dispatch" | "schedule" | "webhook" | "manual" | "artifact" | "session", "label": "push to master", "sub": "…"},
                   "rebuilds": {"label": "sync code_ui", "sub": "…"}, "figure": {"value": "4 min 40", "unit": "s", "label": "what was measured"},
                   "owner": {"label": "@acme/web", "sub": "approves the change", "href": "https://…"},
                   "callout": "one sentence on the state",              level 1
                   "tokens": [{"name": "GH_ORG_TOKEN_READ", "tone": "ok", "note": "exists", "sub": "what it is for (level 2)"}], "tokens_title": "Secrets",   level 2 (level 1 on a tall card)
                   "status": [{"tone": "warn", "label": "shop#6736", "note": "open, review required", "href": "https://…"}], "status_title": "Open",
                   "code": [{"title": "notify/web-notify.yml", "lang": "yaml", "href": "https://…", "start": 3, "kind": "file" | "patch",
                             "note": "a line under the panel",
                             "lines": [[["name", "#7ee787"], [": x", "#e6edf3"]],              a line is its tokens, [text, colour]
                                       {"t": [["+ step", "#e6edf3"]], "m": "+", "n": 12, "hl": true},   or an object: mark + or -, its number, highlighted
                                       {"gap": "8 lines"}]}],                                   or a gap
                   "cols": 2,                                            a tall card's code panels in two columns
                   "scale": 1.25,                                        a tall card's level 1 drawn this much larger (0.5 to 3)
                   "facts": [{"k": "Repository", "v": "acme/shop", "href": "https://…", "code": true}],   plain rows, level 1
                   "details": [{"k": "Secrets", "v": "…"}]}],                                                    plain rows, level 2
        "edges": [{"from": "u0", "to": "f1" | {"x": 1200, "y": 300}, "tone": "event", "variant": "today",
                   "w": [64, 44], "tone_to": "store",     a ribbon that narrows from 64 to 44 world pixels, its colour running into `tone_to`
                   "from_y": 300, "to_y": 900,            where it leaves and arrives (world y), else the middle of each node
                   "flow": true | "slow"}]                dots that move along it
      }

A card has three faces, one per level, and they cross-fade as the zoom passes a level. The colours of a code panel's
tokens are the generator's (GitHub Dark Default from Shiki is the house look); the page only draws them.
A row's or chip's `href` is a link that opens (https:// in a new tab, #id zooms to that node); a click on a card zooms to it,
and a click on the open card goes on to its level 2.
Nodes are in world pixels: levels, the zoom and every position are the page's, so a generator can rebuild the
canvas from its source and nothing is dragged by hand.

A shot's file is relative to the manifest. Its width and height are its size in CSS pixels (a 2x
PNG of a 390 px window is 390 wide); left out, they are the image's own. With a viewport the shot
is drawn as its first screen, the rest of a full-page shot in the viewer a click opens.
Each shot gets WebP thumbnails at its drawn width and twice it; one that fits its frame also shows
its own image once the zoom needs more than twice, so the text of a slide or a screen stays sharp.

What changed since an earlier capture, all optional (the project compares; the page only shows):

      "changes": {"since": "29 Oct 2026, 08:00",                 the earlier capture, for the count
                  "removed": [{"number": 64, "title": "…", "group": "Coach"}]},
      board:  "change": "changed" | "unchanged" | "new",          a mark on the board
              "change_label": "renamed",                           the mark's word, else the change
              "change_note": "Was “Sunday morning”.",              shown in the viewer
      shot:   "change": "changed" | "unchanged" | "new",          which of a board's shots moved
              "previous": "previous/01-sign-in.png",               the earlier image, before and after
              "diff": {"x": 120, "y": 40, "width": 300, "height": 18}   where it differs, CSS pixels

A shot may also carry `marks`, a list of boxes like `diff` drawn on it whatever changed: what to look at,
such as what a slide's reveal step shows that the step before did not (the slides skill's deck-canvas).
A changed board whose shots have a `previous` gets a Before button that shows those images instead.

A canvas with `changes` gets a Changed only button and a count; a board with no `change` counts
as unchanged. A shot's `previous` is relative to the manifest, as its file is; it gets no
thumbnail (the canvas draws only the new image).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable

from . import depth as depth_mod

STATIC = Path(__file__).resolve().parent / "static"
DATA_MARK = "/*CANVAS:DATA*/"
# Read in this order into the page's one script: maths, depth maths, store, chrome, then the closure: page, session,
# comments, question (a group's compare grid), blocks (shared by the two modes below), depth, nodes. Nodes stays last.
SCRIPTS = ["canvas-math.js", "canvas-depth-math.js", "canvas-store.js", "canvas-chrome.js"]
CLOSURE = ["canvas-page.js", "canvas-session.js", "canvas-comments.js", "canvas-question.js", "canvas-depth-scene.js", "canvas-blocks.js", "canvas-depth.js", "canvas-nodes.js"]
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
BOARD_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/._-]{0,159}$")
SHOT_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,19}$")
KIND = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
# The page a canvas session's shell opens (registered as the session's renderer entry).
BOOT = "wc-boot.js"
BOOT_JS = "// The session's shell page opens the canvas itself (webcompanion.canvas).\nlocation.replace('assets/index.html' + location.hash);\n"
# Azure's browser speech SDK, for spoken comments (shared page file).
SPEECH_SDK = Path(__file__).resolve().parents[1] / "shared" / "static" / "vendor" / "speech-sdk.min.js"
CHANGES = ("changed", "unchanged", "new")
# Captions are drawn under their board, in this much of the surface (canvas-math.js).
CAPTION_H = 128
TALL = 2.4
NODE_TONES = ("event", "hand", "manual", "source", "store", "neutral", "ok", "ready", "warn", "bad", "idle")
STATE_TONES = ("ok", "ready", "warn", "bad", "idle")
CHIP_KINDS = ("repo", "workflow", "file", "pr", "run", "release", "link", "code")
TRIGGER_GLYPHS = ("push", "dispatch", "schedule", "webhook", "manual", "artifact", "session")
ICON = re.compile(r"^data:image/(png|webp|svg\+xml|jpeg);base64,[A-Za-z0-9+/=]+$")
COLOUR = re.compile(r"^#[0-9a-fA-F]{3,8}$")
HREF = re.compile(r"^(https://\S+|#[A-Za-z0-9][A-Za-z0-9_.-]*)$")


def template() -> str:
    """The page with every script and style in it and DATA_MARK where the data goes."""
    css = "\n".join((STATIC / f).read_text() for f in ("canvas.css", "canvas-comments.css", "canvas-question.css", "canvas-nodes.css", "canvas-depth.css", "canvas-depth-scene.css"))
    js = "\n".join((STATIC / f).read_text() for f in SCRIPTS)
    js += "\n(function () {\n" + "\n".join((STATIC / f).read_text() for f in CLOSURE) + "\n})();\n"
    page = (STATIC / "template.html").read_text()
    return page.replace("/*CANVAS:CSS*/", css).replace("/*CANVAS:JS*/", js)


def fill(page: str, data: dict) -> str:
    """The template with the canvas data in it. `<` is escaped so no text can end the script."""
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return page.replace(DATA_MARK, blob, 1)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "canvas"


def _mark(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:8]


def canvas_id(title: str) -> str:
    """A canvas's id from its title. One with no letter of a-z (Greek, say) gets a mark of its own: two such
    canvases must not share the view and folds a browser keeps under the id."""
    s = slug(title)
    return s if s != "canvas" or title.lower().strip() == "canvas" else f"canvas-{_mark(title)}"


def shot_keys(labels: Any) -> dict[str, str]:
    """The key of each shot label. Labels in other letters ("Υπολογιστής", "Κινητό") slug to the same word; they get
    a key of their own."""
    out: dict[str, str] = {}
    for label in labels:
        same = [x for x in labels if slug(x) == slug(label)]
        out[label] = f"s-{_mark(label)}" if len(set(same)) > 1 and not label.isascii() else slug(label)
    return out


def _url(f: str) -> str:
    """A file's path as a link: a # or a ? in its name must not end it."""
    return re.sub(r'[%#?"\\]', lambda m: f"%{ord(m.group()):02X}", f)


def _file_problem(f: Any, base: Path | None) -> str | None:
    if not isinstance(f, str) or not f or f.startswith("/") or ".." in Path(f).parts or "\0" in f:
        return "a path relative to the manifest, inside its folder."
    if base is not None and not (base / f).is_file():
        return f"{f} does not exist."
    return None


def question_options(g: dict, at: str, errs: list[str]) -> set | None:
    """A question group's option ids, after checking `question` and `options`; None for a group with no question."""
    q, opts = g.get("question"), g.get("options")
    if q is None and opts is None:
        return None
    if not (isinstance(q, str) and q.strip()):
        errs.append(f"{at}.question: the one question its options answer, a non-empty string.")
    if not (isinstance(opts, list) and len(opts) >= 2 and all(isinstance(o, dict) for o in opts)):
        errs.append(f'{at}.options: a list of at least two {{"id", "name", "why"}}.')
        return set()
    ids: set = set()
    for oi, o in enumerate(opts):
        oat = f"{at}.options[{oi}]"
        if not (isinstance(o.get("id"), str) and SLUG.match(o["id"])):
            errs.append(f"{oat}.id: lower-case letters, digits and -, up to 40.")
        elif o["id"] in ids:
            errs.append(f"{oat}.id: {o['id']} twice.")
        ids.add(o.get("id"))
        if not (isinstance(o.get("name"), str) and o["name"].strip()):
            errs.append(f"{oat}.name: a non-empty string is required.")
        if "why" in o and not isinstance(o["why"], str):
            errs.append(f"{oat}.why: one line, a string.")
        if "now" in o and not isinstance(o["now"], bool):
            errs.append(f"{oat}.now: true or false.")
    if all(o.get("now") for o in opts):
        errs.append(f"{at}.options: at least one option that is not now, to pick.")
    return ids


def check(m: Any, base: Path | None = None) -> list[str]:
    """What is wrong with a manifest, one line each; empty when it builds. `base` checks the files."""
    errs: list[str] = []
    if not isinstance(m, dict):
        return ["The manifest must be a JSON object."]
    if not isinstance(m.get("title"), str) or not m["title"].strip():
        errs.append("title: a non-empty string is required.")
    if "id" in m and not (isinstance(m["id"], str) and SLUG.match(m["id"])):
        errs.append("id: lower-case letters, digits and -, up to 40.")
    if "fit" in m and m["fit"] not in ("screen", "page"):
        errs.append('fit: "screen" or "page".')
    se = m.get("session")
    if se is not None:
        if not isinstance(se, dict) or not (isinstance(se.get("kind"), str) and KIND.match(se["kind"])):
            errs.append("session.kind: a webcompanion kind (a-z, 0-9, - and _).")
        elif not (isinstance(se.get("slug"), str) and SLUG.match(se["slug"])):
            errs.append("session.slug: lower-case letters, digits and -, up to 40.")
        elif not (isinstance(se.get("cwd"), str) and se["cwd"].startswith("/")):
            errs.append("session.cwd: the absolute folder the session belongs to.")
    c = m.get("comments")
    if c is not None:
        if not isinstance(c, dict):
            errs.append('comments: {"canvas", "name", "scopes"}.')
        elif not (isinstance(c.get("canvas"), str) and SLUG.match(c["canvas"])):
            errs.append("comments.canvas: lower-case letters, digits and -, up to 40.")
        sc = c.get("scopes") if isinstance(c, dict) else None
        if sc is not None and not (isinstance(sc, dict) and isinstance(sc.get("app"), str) and isinstance(sc.get("both"), str)):
            errs.append('comments.scopes: {"app": label, "both": label}.')
    ch = m.get("changes")
    if ch is not None:
        if not isinstance(ch, dict) or not isinstance(ch.get("since", ""), str):
            errs.append('changes: {"since": text, "removed": [...]}.')
        else:
            removed = ch.get("removed", [])
            if not isinstance(removed, list) or not all(isinstance(r, dict) and isinstance(r.get("title"), str) for r in removed):
                errs.append('changes.removed: a list of {"number", "title", "group"}.')
    if "board_width" in m and not (isinstance(m["board_width"], (int, float)) and 40 <= m["board_width"] <= 4000):
        errs.append("board_width: a number of pixels from 40 to 4000.")
    if "nodes" in m:
        errs += check_nodes(m["nodes"])
    if m.get("depth") is not None:
        # A depth outline stands alone: no boards, nodes, session or comments beside it (v1).
        errs += depth_mod.check_depth(m)
        if not m.get("groups"):
            return errs
    groups = m.get("groups")
    if "nodes" in m and groups in (None, []):
        return errs
    if not isinstance(groups, list) or not groups:
        errs.append("groups: a non-empty list is required.")
        return errs
    seen: dict[str, str] = {}
    for gi, g in enumerate(groups):
        at = f"groups[{gi}]"
        if not isinstance(g, dict):
            errs.append(f"{at}: must be an object.")
            continue
        if not isinstance(g.get("name"), str) or not g["name"].strip():
            errs.append(f"{at}.name: a non-empty string is required.")
        if "id" in g and not (isinstance(g["id"], str) and SLUG.match(g["id"])):
            errs.append(f"{at}.id: lower-case letters, digits and -, up to 40.")
        boards = g.get("boards", [])
        if not isinstance(boards, list):
            errs.append(f"{at}.boards: must be a list.")
            continue
        opts = question_options(g, at, errs)
        cells: set = set()
        for bi, b in enumerate(boards):
            bat = f"{at}.boards[{bi}]"
            if not isinstance(b, dict):
                errs.append(f"{bat}: must be an object.")
                continue
            n = b.get("number")
            bid = b.get("id")
            if bid is not None:
                if not (isinstance(bid, str) and BOARD_ID.match(bid)):
                    errs.append(f"{bat}.id: letters, digits and - _ . /, up to 160.")
                elif "id:" + bid in seen:
                    errs.append(f"{bat}.id: {bid} is also {seen['id:' + bid]}; #board-{bid} links and comments need it once.")
                else:
                    seen["id:" + bid] = bat
            if not (isinstance(n, int) and not isinstance(n, bool) and n >= 0):
                errs.append(f"{bat}.number: a whole number from 0 is required.")
            elif b.get("status") != "failure" and bid is None:
                if str(n) in seen:
                    errs.append(f"{bat}.number: {n} is also {seen[str(n)]}; #board-{n} links and comments need it once.")
                seen[str(n)] = bat
            if not isinstance(b.get("title"), str):
                errs.append(f"{bat}.title: a string is required.")
            if opts is not None:
                o, r = b.get("option"), b.get("row")
                if o not in opts:
                    errs.append(f"{bat}.option: one of the group's options ({', '.join(sorted(opts))}).")
                if not (isinstance(r, str) and SLUG.match(r)):
                    errs.append(f"{bat}.row: the state it shows, lower-case letters, digits and -, up to 40.")
                elif (o, r) in cells:
                    errs.append(f"{bat}: option {o} has row {r} twice.")
                cells.add((o, r))
            elif "option" in b or "row" in b:
                errs.append(f"{bat}: option and row are for a group with a question.")
            for k in ("caption", "error"):
                if k in b and not isinstance(b[k], str):
                    errs.append(f"{bat}.{k}: must be a string.")
            if "status" in b and b["status"] not in ("failure",):
                errs.append(f'{bat}.status: only "failure" is known.')
            if "change" in b and b["change"] not in CHANGES:
                errs.append(f"{bat}.change: one of {', '.join(CHANGES)}.")
            for k in ("change_label", "change_note"):
                if k in b and not isinstance(b[k], str):
                    errs.append(f"{bat}.{k}: must be a string.")
            shots = b.get("shots")
            if not isinstance(shots, list) or not shots:
                errs.append(f"{bat}.shots: a non-empty list is required.")
                continue
            keys: dict[str, str] = {}
            names = shot_keys([s["label"] for s in shots if isinstance(s, dict) and isinstance(s.get("label"), str)])
            for si, s in enumerate(shots):
                sat = f"{bat}.shots[{si}]"
                if not isinstance(s, dict):
                    errs.append(f"{sat}: must be an object.")
                    continue
                label = s.get("label", "Shot")
                if not isinstance(label, str) or not SHOT_SLUG.match(slug(label)):
                    errs.append(f"{sat}.label: a short name such as Desktop or Phone.")
                elif names.get(label, slug(label)) in keys:
                    errs.append(f"{sat}.label: {label} twice on one board.")
                else:
                    keys[names.get(label, slug(label))] = label
                why = _file_problem(s.get("file"), base)
                if why:
                    errs.append(f"{sat}.file: {why}")
                if "previous" in s:
                    why = _file_problem(s["previous"], base)
                    if why:
                        errs.append(f"{sat}.previous: {why}")
                if "change" in s and s["change"] not in CHANGES:
                    errs.append(f"{sat}.change: one of {', '.join(CHANGES)}.")
                d = s.get("diff")
                if d is not None and not (isinstance(d, dict) and all(isinstance(d.get(k), (int, float)) and d[k] >= 0 for k in ("x", "y", "width", "height"))):
                    errs.append(f'{sat}.diff: {{"x", "y", "width", "height"}} in CSS pixels.')
                for k in ("width", "height"):
                    if k in s and not (isinstance(s[k], (int, float)) and s[k] > 0):
                        errs.append(f"{sat}.{k}: a positive number of pixels.")
                vp = s.get("viewport")
                if vp is not None and not (isinstance(vp, dict) and all(isinstance(vp.get(k), (int, float)) and vp[k] > 0 for k in ("width", "height"))):
                    errs.append(f'{sat}.viewport: {{"width": px, "height": px}}.')
    return errs


def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _rows_problems(rows: Any, at: str) -> list[str]:
    if not isinstance(rows, list):
        return [f"{at}: a list of rows."]
    errs = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or not isinstance(r.get("v"), str):
            errs.append(f'{at}[{i}]: {{"k": label, "v": text, "href"?, "code"?}} with a text v.')
            continue
        if "k" in r and not isinstance(r["k"], str):
            errs.append(f"{at}[{i}].k: must be a string.")
        if "href" in r and not (isinstance(r["href"], str) and HREF.match(r["href"])):
            errs.append(f"{at}[{i}].href: an https:// link or #node-id.")
    return errs


def _text_parts(v: Any, at: str, need: tuple[str, ...], also: tuple[str, ...] = ()) -> list[str]:
    """An object whose `need` keys are text and whose `also` keys, when there, are text too."""
    if not isinstance(v, dict) or not all(isinstance(v.get(k), str) for k in need) or not all(isinstance(v[k], str) for k in also if k in v):
        return [f"{at}: an object with text {', '.join(need)}" + (f" (and optional {', '.join(also)})" if also else "") + "."]
    errs = []
    if "href" in v and not (isinstance(v["href"], str) and HREF.match(v["href"])):
        errs.append(f"{at}.href: an https:// link or #node-id.")
    if "tone" in v and v["tone"] not in STATE_TONES:
        errs.append(f"{at}.tone: one of {', '.join(STATE_TONES)}.")
    return errs


def _code_problems(panels: Any, at: str) -> list[str]:
    if not isinstance(panels, list):
        return [f"{at}: a list of code panels."]
    errs = []
    for i, c in enumerate(panels):
        here = f"{at}[{i}]"
        if not isinstance(c, dict) or not isinstance(c.get("lines"), list):
            errs.append(f"{here}: a panel with `lines`.")
            continue
        errs += [e for e in _text_parts(c, here, (), ("title", "lang", "href", "note", "kind")) if "tone" not in e]
        if "start" in c and not (isinstance(c["start"], int) and c["start"] > 0):
            errs.append(f"{here}.start: the first line's number.")
        for j, ln in enumerate(c["lines"]):
            if isinstance(ln, dict) and "gap" in ln:
                continue
            toks = ln.get("t") if isinstance(ln, dict) else ln
            if not isinstance(toks, list) or not all(isinstance(t, list) and len(t) == 2 and isinstance(t[0], str) and isinstance(t[1], str) and COLOUR.match(t[1]) for t in toks):
                errs.append(f"{here}.lines[{j}]: tokens of [text, #colour].")
            elif isinstance(ln, dict) and ln.get("m", "") not in ("", "+", "-"):
                errs.append(f"{here}.lines[{j}].m: + or -.")
    return errs


def _card_problems(it: dict, at: str) -> list[str]:
    """What is wrong with a card's parts beyond its box, title and rows."""
    errs: list[str] = []
    if it.get("shape", "card") not in ("card", "pill"):
        errs.append(f"{at}.shape: card or pill.")
    if "icon" in it and not (isinstance(it["icon"], str) and ICON.match(it["icon"])):
        errs.append(f"{at}.icon: a data:image/…;base64 URI (the page is one file).")
    for k in ("summary", "callout", "glyph", "tokens_title", "status_title"):
        if k in it and not isinstance(it[k], str):
            errs.append(f"{at}.{k}: must be a string.")
    if "state" in it:
        errs += _text_parts(it["state"], f"{at}.state", ("label",), ("short",))
    if "trigger" in it:
        errs += _text_parts(it["trigger"], f"{at}.trigger", ("label",), ("sub", "k", "glyph"))
        if isinstance(it["trigger"], dict) and it["trigger"].get("glyph", "dispatch") not in TRIGGER_GLYPHS:
            errs.append(f"{at}.trigger.glyph: one of {', '.join(TRIGGER_GLYPHS)}.")
    if "rebuilds" in it:
        errs += _text_parts(it["rebuilds"], f"{at}.rebuilds", ("label",), ("sub", "k"))
    if "figure" in it:
        errs += _text_parts(it["figure"], f"{at}.figure", ("value",), ("unit", "label", "k"))
    if "owner" in it:
        errs += _text_parts(it["owner"], f"{at}.owner", ("label",), ("sub", "k"))
    for k, need, also in (("chips", ("label",), ("sub", "state", "kind")), ("tokens", ("name",), ("note", "sub")), ("status", ("label",), ("note",))):
        if k not in it:
            continue
        if not isinstance(it[k], list):
            errs.append(f"{at}.{k}: must be a list.")
            continue
        for i, c in enumerate(it[k]):
            errs += _text_parts(c, f"{at}.{k}[{i}]", need, also)
            if k == "chips" and isinstance(c, dict) and c.get("kind", "link") not in CHIP_KINDS:
                errs.append(f"{at}.chips[{i}].kind: one of {', '.join(CHIP_KINDS)}.")
    if "code" in it:
        errs += _code_problems(it["code"], f"{at}.code")
    if "scale" in it and not (_num(it["scale"]) and 0.5 <= it["scale"] <= 3):
        errs.append(f"{at}.scale: a factor from 0.5 to 3.")
    if "cols" in it and it["cols"] != 2:
        errs.append(f"{at}.cols: 2, or leave it out.")
    return errs


def check_nodes(n: Any) -> list[str]:
    """What is wrong with a manifest's `nodes`, one line each."""
    if not isinstance(n, dict):
        return ["nodes: must be an object."]
    errs: list[str] = []
    lv = n.get("levels")
    if lv is not None and not (isinstance(lv, list) and len(lv) == 2 and all(_num(x) and 0 < x <= 4 for x in lv) and lv[0] < lv[1]):
        errs.append("nodes.levels: two zoom factors up to 4, the first the smaller.")
    sn = n.get("start_narrow")
    if sn is not None and not (isinstance(sn, dict) and all(_num(sn.get(k)) and sn[k] > 0 for k in ("w", "h"))):
        errs.append('nodes.start_narrow: {"w", "h"} in world pixels.')
    variants = n.get("variants", [])
    vids: set[str] = set()
    if not isinstance(variants, list) or not all(isinstance(v, dict) and isinstance(v.get("id"), str) and isinstance(v.get("label"), str) for v in variants):
        errs.append('nodes.variants: a list of {"id", "label"}.')
    else:
        vids = {v["id"] for v in variants}
    ids: set[str] = set()
    for kind in ("frames", "items"):
        lst = n.get(kind, [])
        if not isinstance(lst, list):
            errs.append(f"nodes.{kind}: must be a list.")
            continue
        for i, it in enumerate(lst):
            at = f"nodes.{kind}[{i}]"
            if not isinstance(it, dict):
                errs.append(f"{at}: must be an object.")
                continue
            iid = it.get("id")
            if not (isinstance(iid, str) and BOARD_ID.match(iid) and "/" not in iid):
                errs.append(f"{at}.id: letters, digits and - _ ., up to 160.")
            elif iid in ids:
                errs.append(f"{at}.id: {iid} is used twice.")
            else:
                ids.add(iid)
            for k in ("x", "y", "w", "h"):
                if not _num(it.get(k)) or (k in ("w", "h") and it[k] <= 0):
                    errs.append(f"{at}.{k}: a number of world pixels{' above 0' if k in ('w', 'h') else ''}.")
            if "title" in it and not isinstance(it["title"], str):
                errs.append(f"{at}.title: must be a string.")
            if "variant" in it and not (isinstance(it["variant"], str) and it["variant"] in vids):
                errs.append(f"{at}.variant: one of the canvas's variants ({', '.join(sorted(vids)) or 'none declared'}).")
            if kind == "frames":
                if it.get("shape", "panel") not in ("panel", "heading", "funnel"):
                    errs.append(f"{at}.shape: panel, heading or funnel.")
                if "subtitle" in it and not isinstance(it["subtitle"], str):
                    errs.append(f"{at}.subtitle: must be a string.")
                for j, l in enumerate(it.get("legend", []) if isinstance(it.get("legend", []), list) else [None]):
                    errs += _text_parts(l, f"{at}.legend[{j}]", ("label",), ("note",))
                continue
            if it.get("tone", "neutral") not in NODE_TONES:
                errs.append(f"{at}.tone: one of {', '.join(NODE_TONES)}.")
            for k in ("kicker", "badge"):
                if k in it and not isinstance(it[k], str):
                    errs.append(f"{at}.{k}: must be a string.")
            if "href" in it and not (isinstance(it["href"], str) and HREF.match(it["href"])):
                errs.append(f"{at}.href: an https:// link or #node-id.")
            if "glance" in it and not (isinstance(it["glance"], list) and all(isinstance(x, str) for x in it["glance"])):
                errs.append(f"{at}.glance: a list of short lines.")
            for k in ("facts", "details"):
                if k in it:
                    errs += _rows_problems(it[k], f"{at}.{k}")
            errs += _card_problems(it, at)
    edges = n.get("edges", [])
    if not isinstance(edges, list):
        errs.append("nodes.edges: must be a list.")
        edges = []
    for i, e in enumerate(edges):
        at = f"nodes.edges[{i}]"
        if not isinstance(e, dict) or not isinstance(e.get("from"), str):
            errs.append(f'{at}: {{"from": id, "to": id or {{"x","y"}}}}.')
            continue
        t = e.get("to")
        if not (isinstance(t, str) or (isinstance(t, dict) and _num(t.get("x")) and _num(t.get("y")))):
            errs.append(f"{at}.to: an id or a point.")
        if "w" in e and not (isinstance(e["w"], list) and len(e["w"]) == 2 and all(_num(x) and x > 0 for x in e["w"])):
            errs.append(f"{at}.w: a ribbon's two widths in world pixels.")
        for k in ("tone", "tone_to"):
            if k in e and e[k] not in NODE_TONES:
                errs.append(f"{at}.{k}: one of {', '.join(NODE_TONES)}.")
        for k in ("from_y", "to_y"):
            if k in e and not _num(e[k]):
                errs.append(f"{at}.{k}: a world y.")
        if "flow" in e and e["flow"] not in (True, False, "slow"):
            errs.append(f'{at}.flow: true or "slow".')
    # Every id an edge or an internal link names must exist.
    for i, e in enumerate(edges):
        if isinstance(e, dict):
            for end in (e.get("from"), e.get("to")):
                if isinstance(end, str) and end not in ids:
                    errs.append(f"nodes.edges[{i}]: {end} is no node or frame.")
    for it in n.get("items", []) if isinstance(n.get("items"), list) else []:
        if not isinstance(it, dict):
            continue
        links = [it.get("href")] + [r.get("href") for k in ("facts", "details", "chips", "status", "code") for r in (it[k] if isinstance(it.get(k), list) else []) if isinstance(r, dict)]
        links += [it[k].get("href") for k in ("owner",) if isinstance(it.get(k), dict)]
        for h in links:
            if isinstance(h, str) and h.startswith("#") and h[1:] not in ids:
                errs.append(f"nodes {it.get('id')}: link {h} names no node.")
    return errs


def frame_aspect(s: dict) -> float:
    """Height over width of a shot's frame on the canvas (canvas-math.js frameOf)."""
    vp = s.get("viewport")
    if vp:
        return vp["height"] / vp["width"]
    return min(s["height"], s["width"] * TALL) / s["width"]


def _image():
    try:
        from PIL import Image  # noqa: WPS433
    except ImportError as e:  # pragma: no cover - the message is the point
        raise SystemExit("canvas build needs Pillow: install webcompanion with its dependencies (`uv run --with webcompanion webcompanion-canvas build …`).") from e
    return Image


def _scale(src: Path, width: float) -> float:
    """The image's pixels per CSS pixel (2 for a 2x capture)."""
    Image = _image()
    with Image.open(src) as im:
        return im.size[0] / width if width else 1.0


def _size(f: Path) -> tuple[int, int] | None:
    try:
        with _image().open(f) as im:
            return im.size
    except OSError:
        return None


def make_thumbs(src: Path, out: Path, stem: str, aspect: float, frame_w: float) -> tuple[list[str], int, int, bool]:
    """WebP thumbnails of the frame's part of the image, at the drawn width and twice it.

    Returns their paths relative to `out`, the first one's size and whether the frame crops the image.
    An existing thumbnail newer than its source and of the size wanted is kept.
    """
    Image = _image()
    with Image.open(src) as im:
        im.load()
        w, h = im.size
        crop_h = min(h, max(1, round(w * aspect)))
        cropped = h > crop_h * 1.01
        part = im.crop((0, 0, w, crop_h)) if crop_h < h else im
        if part.mode not in ("RGB", "RGBA"):
            part = part.convert("RGBA" if "A" in part.getbands() else "RGB")
        paths, size = [], (0, 0)
        for tier in (1, 2):
            tw = max(1, min(w, round(frame_w * tier)))
            th = max(1, round(crop_h * tw / w))
            rel = f"thumbs/{stem}.{tier}.webp"
            dest = out / rel
            if not (dest.is_file() and dest.stat().st_mtime >= src.stat().st_mtime and _size(dest) == (tw, th)):
                dest.parent.mkdir(parents=True, exist_ok=True)
                half = dest.with_name(dest.name + ".part")      # a build stopped halfway leaves no cut thumbnail behind
                part.resize((tw, th), Image.LANCZOS).save(half, "WEBP", quality=90, method=4)
                os.replace(half, dest)
            paths.append(rel)
            if tier == 1:
                size = (tw, th)
        return paths, size[0], size[1], cropped


def _stem(f: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(Path(f).with_suffix("")))


WEBP_MAX = 16383  # WebP's largest side


def make_full_thumbs(src: Path, out: Path, stem: str, frame_w: float) -> tuple[list[str], int, int]:
    """WebP thumbnails of the whole image, at the drawn width and twice it, for Whole page (the page's `fit`).
    A tier that would pass WebP's largest side is drawn narrower. Kept like make_thumbs' when still good."""
    Image = _image()
    with Image.open(src) as im:
        im.load()
        w, h = im.size
        part = im if im.mode in ("RGB", "RGBA") else im.convert("RGBA" if "A" in im.getbands() else "RGB")
        paths, size = [], (0, 0)
        for tier in (1, 2):
            tw = max(1, min(w, round(frame_w * tier), int(WEBP_MAX * w / h)))
            th = max(1, min(WEBP_MAX, round(h * tw / w)))
            rel = f"thumbs/{stem}.full.{tier}.webp"
            dest = out / rel
            if not (dest.is_file() and dest.stat().st_mtime >= src.stat().st_mtime and _size(dest) == (tw, th)):
                dest.parent.mkdir(parents=True, exist_ok=True)
                half = dest.with_name(dest.name + ".part")
                part.resize((tw, th), Image.LANCZOS).save(half, "WEBP", quality=90, method=4)
                os.replace(half, dest)
            paths.append(rel)
            if tier == 1:
                size = (tw, th)
        return paths, size[0], size[1]


def data_for(m: dict, base: Path, out: Path, thumbs: Callable = make_thumbs,
             full_thumbs: Callable = make_full_thumbs) -> dict:
    """The page's data for a manifest: sizes filled in, thumbnails made, images copied into `out`."""
    Image = None
    groups = m.get("groups") or []
    for g in groups:
        for b in g.get("boards", []):
            for s in b["shots"]:
                if "width" not in s or "height" not in s:
                    Image = Image or _image()
                    with Image.open(base / s["file"]) as im:
                        w, h = im.size
                    # one of the two given: the other keeps the image's proportions
                    if "width" in s or "height" in s:
                        w, h = (s["width"], s["width"] * h / w) if "width" in s else (s["height"] * w / h, s["height"])
                    s["width"], s["height"] = w, h
    first = next((s for g in groups for b in g.get("boards", []) for s in b["shots"][:1]), None)
    if first is None:
        height = 300.0
    else:
        aspect = frame_aspect(first)
        width = m.get("board_width") or (480 if aspect <= 1 else 300)
        height = width * aspect
    labels: list[str] = []
    all_shots = [s for g in groups for b in g.get("boards", []) for s in b["shots"]]
    keys = shot_keys(list(dict.fromkeys(s.get("label", "Shot") for s in all_shots)))
    # Two pictures must not write one thumbnail: `a/b.png` and `a-b.png`, two Greek names, one file in two frames.
    drawn: dict[str, set] = {}
    for s in all_shots:
        drawn.setdefault(_stem(s["file"]), set()).add((s["file"], frame_aspect(s)))
    out_groups = []
    captions = False
    for g in groups:
        boards = []
        for b in g.get("boards", []):
            shots = []
            for s in b["shots"]:
                label = s.get("label", "Shot")
                if label not in labels:
                    labels.append(label)
                key = keys[label]
                aspect = frame_aspect(s)
                frame_w = height / aspect
                if out.resolve() != base.resolve():
                    for f in (s["file"], s.get("previous")):
                        if f:
                            dest = out / f
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(base / f, dest)
                stem = _stem(s["file"])
                if len(drawn[stem]) > 1:
                    stem += "-" + _mark(f"{s['file']} {aspect:.6f}")
                paths, tw, th, cropped = thumbs(base / s["file"], out, stem, aspect, frame_w)
                # Zoomed in past twice the drawn size, a shot that is all in its frame shows its own image:
                # a slide or a desktop screen is read there, and a thumbnail blurs its text.
                if not cropped and len(paths) == 2 and tw * 2 < s["width"] * _scale(base / s["file"], s["width"]):
                    paths = paths + [_url(s["file"])]
                shot = {"label": label, "key": key, "file": _url(s["file"]), "width": s["width"], "height": s["height"],
                        "thumbs": paths, "thumbW": tw, "thumbH": th, "cropped": cropped}
                if cropped:
                    # Whole page draws the whole image: its own thumbnails (the page's `fit`).
                    fpaths, fw, fh = full_thumbs(base / s["file"], out, stem, frame_w)
                    shot.update({"fullThumbs": fpaths, "fullThumbW": fw, "fullThumbH": fh})
                if s.get("viewport"):
                    shot["viewport"] = {"width": s["viewport"]["width"], "height": s["viewport"]["height"]}
                for k in ("previous", "change", "diff", "marks"):
                    if s.get(k):
                        shot[k] = _url(s[k]) if k == "previous" else s[k]
                shots.append(shot)
            board = {"number": b["number"], "title": b.get("title", ""), "shots": shots}
            if b.get("id"):
                board["id"] = b["id"]
            if g.get("question"):
                board["option"], board["row"] = b["option"], b["row"]
            for k, dk in (("caption", "caption"), ("status", "status"), ("error", "error"), ("change", "change"),
                          ("change_label", "changeLabel"), ("change_note", "changeNote")):
                if b.get(k):
                    board[dk] = b[k]
            captions = captions or bool(b.get("caption") or b.get("error"))
            boards.append(board)
        grp = {"name": g["name"], "boards": boards}
        for k, dk in (("id", "id"), ("status", "status"), ("status_label", "statusLabel"), ("note", "note"), ("empty", "empty")):
            if g.get(k):
                grp[dk] = g[k]
        if g.get("question"):
            # The now option first: today's look is the left column.
            opts = sorted(g["options"], key=lambda o: not o.get("now"))
            grp["question"] = g["question"]
            grp["options"] = [{"id": o["id"], "name": o["name"], "why": o.get("why", ""), "now": bool(o.get("now"))} for o in opts]
        out_groups.append(grp)
    data = {"title": m["title"], "id": m.get("id") or canvas_id(m["title"]), "height": round(height, 2),
            "fit": m.get("fit") or "screen",
            "captionH": CAPTION_H if captions else 0, "labels": labels, "groups": out_groups}
    if m.get("nodes"):
        data["nodes"] = m["nodes"]
    if m.get("depth"):
        data["depth"] = depth_mod.prepare(m["depth"])
    for k in ("subtitle", "status", "meta", "banner", "brief", "comments", "changes"):
        if m.get(k):
            data[k] = m[k]
    data["built"] = _now_iso()
    return data


def _now_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class SessionUnavailable(Exception):
    """The canvas names a session and the webcompanion daemon could not give one."""


def ensure_session(se: dict, out: Path) -> dict:
    """The live webcompanion session of `se`'s kind and slug, reopened or made if need be, with
    `out` registered as its page. Returns {sid, slug, kind, url}: url is the session's page on its
    devdomains name (https://webcompanion.<machine>…/s/<sid>/) when it has one."""
    from webcompanion import api as wc  # noqa: WPS433

    kind, slug = se["kind"], se["slug"]
    if os.environ.get("CANVAS_NO_SESSION"):
        raise SessionUnavailable("CANVAS_NO_SESSION is set")
    try:
        rows = wc.all_sessions(kind)
        mine = [r for r in rows if r.get("slug") == slug]
        row = next((r for r in mine if r.get("state", "live") == "live"), None)
        if row is None and mine:
            wc.request("POST", f"/s/{mine[0]['sid']}/api/unfinish")
            row = mine[0]
        if row is None:
            row = wc.request("POST", "/api/sessions", {"kind": kind, "cwd": se["cwd"], "slug": slug,
                                                       "title": se.get("title") or slug})
            if row.get("slug") != slug:
                raise SessionUnavailable(f"asked for {kind} session {slug} and got {row.get('slug')}")
        (out / BOOT).write_text(BOOT_JS)
        wc.register_assets(row["sid"], str(out.resolve()), BOOT, kind=kind)
    except wc.DaemonError as e:
        raise SessionUnavailable(str(e)) from None
    return {"sid": row["sid"], "slug": slug, "kind": kind, "url": public_url(row["sid"])}


def remember_built(m: dict, se: dict, out: Path) -> str:
    """Record the built canvas for the sessions that answer it (webcompanion.canvas.answer): its boards' image files
    in `canvas-boards.json` beside the page, and its kind, folder and comments id by its slug. Returns the command
    that attaches a session, which the page shows: the manifest's `session.attach`, else the kind's own."""
    from webcompanion.canvas import answer  # noqa: WPS433

    attach = se.get("attach") or answer.default_attach(se["kind"], se["slug"])
    boards = [{"name": g.get("name"), "boards": [{"number": b["number"], **({"id": b["id"]} if b.get("id") else {}),
                                                  "title": b.get("title", ""),
                                                  "shots": [{"label": s.get("label", "Shot"), "file": s["file"]}
                                                            for s in b.get("shots") or []]}
                                                 for b in g.get("boards") or []]}
              for g in m.get("groups") or []]
    (out / "canvas-boards.json").write_text(json.dumps({"title": m.get("title"), "groups": boards}, indent=1) + "\n")
    try:
        answer.remember(se["kind"], se["slug"], str(out.resolve()), (m.get("comments") or {}).get("canvas"), attach,
                        m.get("title") or "")
    except (answer.Refused, OSError):
        pass  # a canvas no session can answer by slug still builds
    return attach


def public_url(sid: str) -> str:
    """The session page's link from every machine: webcompanion's devdomains name, else loopback."""
    from webcompanion import devdomains
    base = os.environ.get("WEBCOMPANION_PUBLIC_URL", "")
    if not base:
        tool = shutil.which("@devdomains") or ""
        base = devdomains.webcompanion_url(tool)
    if not base.startswith("http"):
        base = "http://127.0.0.1:3080"
    return f"{base.rstrip('/')}/s/{sid}/"


def build(manifest: Path, out: Path) -> Path:
    """Write out/index.html (and the images and thumbnails it needs). Returns the page's path."""
    m = json.loads(manifest.read_text())
    base = manifest.resolve().parent
    errs = check(m, base)
    if errs:
        raise ValueError("\n".join(errs))
    out.mkdir(parents=True, exist_ok=True)
    data = data_for(m, base, out)
    se = m.get("session")
    if not se:
        # Comments live only in a canvas's session. A manifest from before sessions (its comments
        # named the journey-comments service, `comments.url`) builds without them.
        data.pop("comments", None)
    if se:
        try:
            data["session"] = {**ensure_session(se, out), "reruns": bool(se.get("reruns"))}
            data["session"]["attach"] = remember_built(m, se, out)
        except SessionUnavailable as e:
            data.pop("comments", None)
            data["banner"] = ((data.get("banner") or "") + " " +
                              f"Built without its webcompanion session ({e}), so it takes no comments.").strip()
        else:
            if data.get("comments") and SPEECH_SDK.is_file():
                (out / "vendor").mkdir(exist_ok=True)
                shutil.copy2(SPEECH_SDK, out / "vendor" / "speech-sdk.min.js")
    page = out / "index.html"
    tmp = page.with_name(f".index.{os.getpid()}.html")
    tmp.write_text(fill(template(), data))
    tmp.replace(page)
    return page
