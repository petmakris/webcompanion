"""Show a set of screenshots as one canvas that pans and zooms like Figma's (the `webcompanion-canvas` command).

Run:  webcompanion-canvas build MANIFEST.json --out DIR
      webcompanion-canvas check MANIFEST.json [--layout]
      webcompanion-canvas outline MANIFEST.json [--tree | --index]
      webcompanion-canvas template -o viewer.html
      webcompanion-canvas nodes-check PAGE.html --wide NODE_ID [--link-node ID] [--shots DIR]

Answering a canvas built with a session (webcompanion.canvas.answer), from a Claude Code session:
      webcompanion-canvas list                         every canvas built here: who is attached, batches waiting, link
      webcompanion-canvas attach SLUG                  this Claude session answers the canvas from now on
      webcompanion-canvas watch SLUG                   wait for Send; ends with CANVAS_SUPERSEDED once another attaches
      webcompanion-canvas pending SLUG                 events not acked, batches waiting (each comment in full), not sent
      webcompanion-canvas event SLUG EVENT_ID          one event
      webcompanion-canvas comment SLUG COMMENT_ID      one comment: its board, point, words, thread and images
      webcompanion-canvas reply SLUG COMMENT_ID [TEXT|-] [--event EID]   an answer in the comment's thread
      webcompanion-canvas ack SLUG EVENT_ID            the event is read
      webcompanion-canvas status SLUG                  Claude's state on the canvas, written again

Without it installed: `uv run --with webcompanion webcompanion-canvas ...`.

`build` writes DIR/index.html, the images it shows and their thumbnails (DIR may be the manifest's
own folder). `check` prints what is wrong with a manifest and exits 1, or prints "ok". `outline` prints a depth
manifest's nodes: `--index` (the default) is one line per node, `id | depth | tone | title | summary`;
`--tree` is an indented tree with each container's roll-up. `template` writes the page with no data in it,
for a project that fills it in itself. `nodes-check` is a real-browser check of a canvas of nodes (it needs
playwright and its Chromium). The manifest's format is in webcompanion/canvas/canvas.py.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from webcompanion.canvas import canvas, depth

ANSWER = ("list", "attach", "watch", "pending", "event", "comment", "reply", "ack", "status")


def answer_main(a) -> int:
    """The answering commands: JSON out, a refusal on stderr with exit 1."""
    from webcompanion import api as wc
    from webcompanion.canvas import answer
    try:
        if a.what == "watch":
            return answer.watch(a.slug, a.session)
        if a.what == "list":
            res = answer.listing()
        elif a.what == "attach":
            res = answer.attach(a.slug, a.session, a.machine, a.cwd)
        elif a.what == "pending":
            res = answer.pending(a.slug)
        elif a.what == "event":
            res = answer.event(a.slug, a.event_id)
        elif a.what == "comment":
            res = answer.comment(a.slug, a.comment_id)
        elif a.what == "reply":
            res = answer.reply(a.slug, a.comment_id, a.text if a.text not in (None, "-") else sys.stdin.read(), a.event)
        elif a.what == "ack":
            res = answer.ack(a.slug, a.event_id)
        else:
            res = answer.status(a.slug)
    except (answer.Refused, wc.DaemonError) as e:
        print(f"canvas: {e}", file=sys.stderr)
        return 1
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="webcompanion-canvas", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="what", required=True)
    b = sub.add_parser("build", help="write the canvas folder")
    b.add_argument("manifest", type=Path)
    b.add_argument("--out", type=Path, help="the folder to write (default: the manifest's)")
    c = sub.add_parser("check", help="validate a manifest")
    c.add_argument("manifest", type=Path)
    c.add_argument("--layout", action="store_true", help="format 2: also print each scene's kind, parts, links and crossings from the layout")
    o = sub.add_parser("outline", help="print a depth manifest's nodes")
    o.add_argument("manifest", type=Path)
    og = o.add_mutually_exclusive_group()
    og.add_argument("--tree", action="store_true", help="an indented tree with each container's roll-up")
    og.add_argument("--index", action="store_true", help="one line per node: id | depth | tone | title | summary (default)")
    t = sub.add_parser("template", help="write the page with no data in it")
    t.add_argument("-o", "--out", type=Path, required=True)
    n = sub.add_parser("nodes-check", help="a real-browser check of a canvas of nodes (needs playwright)")
    n.add_argument("page", type=Path)
    n.add_argument("--wide", required=True, help="the id of a card that has all three levels")
    n.add_argument("--link-node", help="the id of a card with an internal #link")
    n.add_argument("--shots", type=Path, default=Path("shots"))
    import os
    import socket
    sub.add_parser("list", help="every canvas built here with a session")
    for name in ("attach", "watch", "pending", "status"):
        x = sub.add_parser(name, help={"attach": "this Claude session answers the canvas from now on",
                                       "watch": "wait for Send (run it under the Monitor tool)",
                                       "pending": "events not acked and batches waiting, each comment in full",
                                       "status": "Claude's state on the canvas"}[name])
        x.add_argument("slug")
        if name in ("attach", "watch"):
            x.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID", ""))
        if name == "attach":
            x.add_argument("--machine", default=socket.gethostname().split(".")[0])
            x.add_argument("--cwd", default=os.getcwd())
    for name, arg in (("event", "event_id"), ("ack", "event_id"), ("comment", "comment_id")):
        x = sub.add_parser(name, help={"event": "one event", "ack": "the event is read",
                                       "comment": "one comment with its board's images"}[name])
        x.add_argument("slug")
        x.add_argument(arg)
    x = sub.add_parser("reply", help="an answer in a comment's thread")
    x.add_argument("slug")
    x.add_argument("comment_id")
    x.add_argument("text", nargs="?", help="the answer; `-` or nothing reads it from stdin")
    x.add_argument("--event", default="")
    a = ap.parse_args(argv)
    if a.what in ANSWER:
        return answer_main(a)
    if a.what == "nodes-check":
        from webcompanion.canvas import nodes_check
        return nodes_check.run(a)
    if a.what == "template":
        a.out.write_text(canvas.template())
        print(a.out)
        return 0
    try:
        m = json.loads(a.manifest.read_text())
    except (OSError, ValueError) as e:
        print(f"{a.manifest}: {e}", file=sys.stderr)
        return 1
    errs = canvas.check(m, a.manifest.resolve().parent)
    if errs:
        print("\n".join(errs), file=sys.stderr)
        return 1
    if a.what == "check":
        for w in depth.warnings(m):
            print(f"warning: {w}", file=sys.stderr)
        if a.layout and (m.get("depth") or {}).get("format") == 2:
            from webcompanion.canvas import scene_layout
            stack = [m["depth"]["root"]]
            while stack:
                n = stack.pop()
                if n.get("scene"):
                    res = scene_layout.layout(n)
                    b, af = res["crossings"]
                    print(f"{n['id']}: {n['scene']['kind']}, {len(n['children'])} parts, {len(res['lay']['links'])} links, crossings {b} -> {af}")
                stack += list(reversed(n.get("children") or []))
        print("ok")
        return 0
    if a.what == "outline":
        if not (m.get("depth") or {}).get("root"):
            print(f"{a.manifest}: no depth outline in this manifest.", file=sys.stderr)
            return 1
        prepared = depth.prepare(m["depth"])["root"]
        if a.tree:
            stack = [prepared]
            while stack:
                n = stack.pop()
                roll = n["rollup"]
                if "name" in n and "title" not in n:   # format 2
                    note = "" if n["leaf"] else f"  [{n['scene']['kind']}" + (f", {roll['n']} {roll['state']}" if roll.get("n") else "") + "]"
                    print("  " * n["depth"] + f"{n['id']}: {n['name']}" + (f" ({n['state']})" if n.get("state") else "") + note)
                    stack += list(reversed(n.get("children") or []))
                    continue
                note = "" if n["leaf"] else f"  [{roll['tone']}" + (f", {roll['open']} open" if roll["open"] else "") + "]"
                tone = f" ({n['tone']})" if n["leaf"] and n.get("tone", "neutral") != "neutral" else ""
                print("  " * n["depth"] + f"{n['id']}: {n['title']}{tone}{note}")
                stack += list(reversed(n.get("children") or []))
        else:
            for r in depth.outline_index(m["depth"]["root"]):
                print(" | ".join([r["id"], str(r["depth"]), r["tone"], r["title"], r["summary"]]))
        return 0
    print(canvas.build(a.manifest, a.out or a.manifest.resolve().parent))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
