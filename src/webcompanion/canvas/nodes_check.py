"""A real-browser check of a canvas of nodes (semantic zoom), outside the pytest suite.

Run:  webcompanion-canvas nodes-check PAGE.html --wide NODE_ID [--link-node ID] [--shots DIR]

It opens the built page at 1440x900 and 390x844, in light and dark, and reports with getComputedStyle and
getBoundingClientRect: the zoom of the first view and that it shows only glances; on the wide card, which face
each zoom shows and how large its title and smallest text are on screen; that at every level no card's content
is cut (a box that scrolls, a name with an ellipsis, a part outside its card); that every text keeps 4.5:1
against what is behind it (the card, a tile, a state's ground, a code line, the backdrop); that faces
cross-fade and the flow dots move, and stop under prefers-reduced-motion; that a click on a card zooms to it
without dropping frames and a second click reaches its code; that variant buttons and internal links work when the canvas has them.
Exit 1 when a check fails; the JSON is the evidence. Playwright's Chromium must be installed
(`uv run --with webcompanion --with playwright webcompanion-canvas nodes-check ...` after `playwright install chromium`).
"""
import argparse
import json
import sys


LUM = """
(() => {
 const cv = document.createElement('canvas'); cv.width = cv.height = 1; const cx = cv.getContext('2d', {willReadFrequently: true});
 // Any computed colour syntax (rgb, color-mix results in color()) is read back as rgba bytes.
 const parse = c => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = c; cx.fillRect(0, 0, 1, 1); return [...cx.getImageData(0, 0, 1, 1).data]; };
 const lum = v => { const f = x => { x /= 255; return x <= .03928 ? x / 12.92 : Math.pow((x + .055) / 1.055, 2.4); }; return .2126 * f(v[0]) + .7152 * f(v[1]) + .0722 * f(v[2]); };
 const over = (top, under) => { const a = top[3] / 255; return [0, 1, 2].map(i => top[i] * a + under[i] * (1 - a)).concat(255); };
 // What is behind an element: every ground up to the first solid one, laid over each other; the page's backdrop under them all.
 const ground = e => { const layers = []; for (let n = e; n; n = n.parentElement) { const p = parse(getComputedStyle(n).backgroundColor); if (p[3] > 0) layers.push(p); if (p[3] === 255) break; }
   let g = parse(getComputedStyle(document.documentElement).getPropertyValue('--backdrop-base') || '#fff'); for (const l of layers.reverse()) g = over(l, g); return g; };
 window.__ratio = e => { const g = ground(e), a = lum(over(parse(getComputedStyle(e).color), g)), b = lum(g); return +((Math.max(a, b) + .05) / (Math.min(a, b) + .05)).toFixed(2); };
})()
"""
RECT = "e => { const r = e.getBoundingClientRect(); return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)}; }"
TEXT = (".n-title, .n-state, .n-glance p, .n-kicker, .n-kbadge, .n-summary, .c-label, .c-sub, .c-state, .t-k, .t-v, .t-sub, .n-badge, .n-callout, .n-sec h4, "
        ".n-token code, .n-token span, .n-token em, .s-label, .s-note, .s-mark, .code-title, .code-lang, .cn, .ct span, .cl.gap .ct, figcaption, .n-row dt, .n-row dd, .n-pill-in code")
# Cut content at one level: run with the card set to that level and at rest.
CUT = """([lvl, text]) => { const bad = [];
  for (const n of document.querySelectorAll('.node')) {
    if (getComputedStyle(n).display === 'none' || !n.classList.contains('lv-' + lvl)) continue;
    const face = n.classList.contains('pill') ? n : n.querySelector('.n-f' + lvl), box = n.getBoundingClientRect(), id = n.dataset.node;
    for (const e of face.querySelectorAll('*')) {
      const cs = getComputedStyle(e); if (cs.display === 'none' || cs.display === 'inline' || e.closest('svg')) continue;
      const r = e.getBoundingClientRect(); if (!r.width && !r.height) continue;
      const what = e.className && e.className.baseVal === undefined ? '.' + String(e.className).split(' ')[0] : e.tagName.toLowerCase();
      if (r.left < box.left - 1 || r.right > box.right + 1 || r.top < box.top - 1 || r.bottom > box.bottom + 1) bad.push([id, what, 'outside its card']);
      else if (cs.overflowY !== 'visible' && cs.whiteSpace !== 'nowrap' && e.scrollHeight - e.clientHeight > 1) bad.push([id, what, 'cut by ' + (e.scrollHeight - e.clientHeight) + ' px']);
      else if (cs.overflowX !== 'visible' && e.scrollWidth - e.clientWidth > 1 && (cs.textOverflow === 'ellipsis' ? e.matches('.n-title, .n-summary, .c-label, .n-glance p, .n-pill-in code') : true)) bad.push([id, what, 'cut across by ' + (e.scrollWidth - e.clientWidth) + ' px']);
    }
  } return bad.slice(0, 60); }"""
CONTRAST = """([lvl, text]) => { const worst = {};
  const note = (e, where) => { const key = e.matches('.ct span') ? '.ct span' : '.' + String(e.className).split(' ')[0] || e.tagName; const v = window.__ratio(e);
    if (!(key in worst) || v < worst[key][0]) worst[key] = [v, where]; };
  for (const n of document.querySelectorAll('.node')) { if (getComputedStyle(n).display === 'none' || !n.classList.contains('lv-' + lvl)) continue;
    const face = n.classList.contains('pill') ? n : n.querySelector('.n-f' + lvl);
    for (const e of face.querySelectorAll(text)) if (e.textContent.trim() && getComputedStyle(e).display !== 'none') note(e, n.dataset.node); }
  for (const e of document.querySelectorAll('.n-frame-title, .n-frame-sub, .n-legend b, .n-legend span')) if (e.textContent.trim()) note(e, 'frame');
  return worst; }"""


def check(browser, page_url, wide, link_node, shots, w, h, scheme):
    problems, r = [], {"viewport": f"{w}x{h}", "scheme": scheme}
    ctx = browser.new_context(viewport={"width": w, "height": h}, color_scheme=scheme)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(page_url)
    page.wait_for_selector(".node")
    page.evaluate(LUM)
    page.wait_for_timeout(500)
    tag = f"{w}-{scheme}"
    if errors:
        problems.append(f"page errors: {errors}")
    lv0, lv1 = page.evaluate("window.canvasNodes.levels()")
    r["first_view_zoom"] = round(page.evaluate("window.canvasView.view().z"), 3)
    r["first_view_levels"] = sorted({n["level"] for n in page.evaluate("window.canvasNodes.nodes()")})
    if r["first_view_levels"] != [0]:
        problems.append(f"the first view shows levels {r['first_view_levels']}, not only the glance (0)")
    r["strip"] = page.eval_on_selector(".strip", RECT)
    r["first_view_card"] = page.eval_on_selector("#node-" + wide, RECT)
    if page.evaluate("document.documentElement.scrollWidth - innerWidth") > 0:
        problems.append("the page scrolls sideways")
    page.screenshot(path=str(shots / f"{tag}-0-first.png"))
    r["levels"] = {}
    zooms = ((0, r["first_view_zoom"]), (0, lv0 * 0.9), (1, lv0 * 1.02), (1, (lv0 + lv1) / 2), (2, lv1 * 1.02), (2, lv1 * 1.6))
    for lvl, z in zooms:
        page.evaluate(f"window.canvasNodes.at({json.dumps(wide)}, {z}, {'true' if lvl else 'false'})")
        page.wait_for_timeout(700)
        info = page.evaluate("""([id, lvl, text]) => { const n = document.getElementById('node-' + id), cs = getComputedStyle(n), rr = %s;
          const faces = [0, 1, 2].map(i => { const f = n.querySelector('.n-f' + i), c = getComputedStyle(f); return c.visibility === 'visible' && +c.opacity > .99 ? i : null; }).filter(i => i !== null);
          const face = n.querySelector('.n-f' + lvl), t = face.querySelector('.n-title'), z = window.canvasView.view().z;
          let small = [1e9, '']; for (const e of face.querySelectorAll(text)) { const c = getComputedStyle(e); if (c.display === 'none' || !e.textContent.trim()) continue;
            const px = parseFloat(c.fontSize) * z * (parseFloat(getComputedStyle(face).zoom) || 1); if (px < small[0]) small = [+px.toFixed(1), '.' + String(e.className).split(' ')[0]]; }
          return {cls: n.className, zoom: +z.toFixed(3), box: rr(n), bg: cs.backgroundColor, color: cs.color, faces_shown: faces,
            title_px_on_screen: +(parseFloat(getComputedStyle(t).fontSize) * z * (parseFloat(getComputedStyle(face).zoom) || 1)).toFixed(1), title_box: rr(t), smallest_text_on_screen: small,
            icon: face.querySelector('.n-icon') ? rr(face.querySelector('.n-icon')) : null}; }""" % RECT, [wide, lvl, TEXT])
        r["levels"][f"{lvl}@{z:.2f}"] = info
        if f"lv-{lvl}" not in info["cls"].split() or info["faces_shown"] != [lvl]:
            problems.append(f"at zoom {z:.2f} the card has {info['cls']} and shows faces {info['faces_shown']}, not only {lvl}")
        if info["smallest_text_on_screen"][0] < 9:
            problems.append(f"level {lvl} at zoom {z:.2f}: {info['smallest_text_on_screen'][1]} is {info['smallest_text_on_screen'][0]} px on screen")
        page.screenshot(path=str(shots / f"{tag}-{lvl}-zoom{int(z * 100)}.png"))
    # Nothing cut, and contrast, at each level: level 0 at the first view and just under level 1, the others where they begin.
    r["cut"], r["worst_contrast"] = {}, {}
    for lvl, z in ((0, r["first_view_zoom"]), (0, lv0 * 0.9), (1, lv0 * 1.02), (2, lv1 * 1.02)):
        page.evaluate(f"window.canvasNodes.at({json.dumps(wide)}, {z})")
        page.wait_for_timeout(700)
        bad = page.evaluate(CUT, [lvl, TEXT])
        r["cut"][f"{lvl}@{z:.2f}"] = bad
        if bad:
            problems.append(f"content cut at level {lvl} (zoom {z:.2f}): {bad[:6]}")
        worst = page.evaluate(CONTRAST, [lvl, TEXT])
        r["worst_contrast"][f"{lvl}@{z:.2f}"] = worst
        for k, (v, nid) in worst.items():
            if v < 4.5:
                problems.append(f"level {lvl}: {k} is {v}:1 on {nid}")
    # Motion: faces cross-fade, dots travel at rest, and neither under prefers-reduced-motion.
    r["motion"] = page.evaluate("""() => { const f = getComputedStyle(document.querySelector('.n-face')), d = document.querySelector('.n-flow');
      return {face_transition: f.transitionDuration, flow: d ? getComputedStyle(d).animationName + ' ' + getComputedStyle(d).animationDuration + ' ' + getComputedStyle(d).animationPlayState : null,
              flows: document.querySelectorAll('.n-flow').length}; }""")
    if not any(float(x.strip().rstrip("s")) > 0 for x in r["motion"]["face_transition"].split(",")):
        problems.append("faces do not cross-fade")
    if r["motion"]["flows"] and "n-flow" not in (r["motion"]["flow"] or ""):
        problems.append("the flow dots do not move")
    page.emulate_media(reduced_motion="reduce", color_scheme=scheme)
    r["reduced_motion"] = page.evaluate("""() => { const f = getComputedStyle(document.querySelector('.n-face')), d = document.querySelector('.n-flow');
      return {face_transition: f.transitionDuration, flow: d ? getComputedStyle(d).animationName : null}; }""")
    if r["reduced_motion"]["flow"] not in (None, "none"):
        problems.append("the dots still move under prefers-reduced-motion")
    page.emulate_media(reduced_motion="no-preference", color_scheme=scheme)
    # Variants, when the canvas has them.
    buttons = page.evaluate("[...document.querySelectorAll('[data-variant]')].map(b => [b.dataset.variant, b.getBoundingClientRect().width, b.getBoundingClientRect().height])")
    if buttons:
        r["variant_buttons"] = buttons
        if any(bw < 24 or bh < 24 for _, bw, bh in buttons if bw):
            problems.append("a variant button is under 24 px")
        first = buttons[0][0]
        page.evaluate(f"window.canvasNodes.setVariant({json.dumps(first)})")
        page.wait_for_timeout(300)
        r["variant_hides_the_rest"] = page.evaluate("[...document.querySelectorAll('.node')].some(n => getComputedStyle(n).display === 'none')")
        page.evaluate("window.canvasNodes.setVariant('both')")
    # A click on a card zooms to it; a second click reaches its code.
    page.evaluate("document.getElementById('canvas').focus()")
    page.evaluate(f"window.canvasNodes.at({json.dumps(wide)}, {r['first_view_zoom']})")
    page.wait_for_timeout(500)
    z0 = page.evaluate("window.canvasView.view().z")
    box = page.eval_on_selector("#node-" + wide, RECT)
    # The frames of the glide from the whole picture into the card, through a level change.
    page.evaluate("window.__frames = []; (function tick(prev) { requestAnimationFrame(now => { window.__frames.push(now - prev); if (window.__frames.length < 60) tick(now); }); })(performance.now())")
    page.mouse.click(box["x"] + box["w"] / 2, box["y"] + box["h"] / 2)
    page.wait_for_timeout(1100)
    frames = sorted(page.evaluate("window.__frames.slice(1)"))
    r["glide_frames_ms"] = {"count": len(frames), "median": round(frames[len(frames) // 2], 1), "p95": round(frames[int(len(frames) * .95) - 1], 1), "max": round(frames[-1], 1)}
    if r["glide_frames_ms"]["p95"] > 34:
        problems.append(f"the glide into a card drops frames: {r['glide_frames_ms']}")
    z1 = page.evaluate("window.canvasView.view().z")
    card = page.eval_on_selector("#node-" + wide, RECT)
    page.mouse.click(min(w - 20, card["x"] + card["w"] / 2), card["y"] + card["h"] / 2)
    page.wait_for_timeout(1100)
    z2 = page.evaluate("window.canvasView.view().z")
    r["click_zoom"] = [round(z0, 3), round(z1, 3), round(z2, 3)]
    r["level_after_clicks"] = page.evaluate("window.canvasNodes.level()")
    r["hash_after_click"] = page.evaluate("location.hash")
    if not z1 > z0 * 2:
        problems.append(f"a click on a card did not zoom to it ({z0} -> {z1})")
    if r["level_after_clicks"] != 2:
        problems.append(f"a second click on the open card did not reach its level 2 (zoom {z2})")
    page.screenshot(path=str(shots / f"{tag}-3-after-two-clicks.png"))
    if link_node:
        page.evaluate(f"window.canvasNodes.at({json.dumps(link_node)}, {lv1 * 1.1})")
        page.wait_for_timeout(500)
        href = page.evaluate("document.querySelector('#node-%s a[data-node-link]')?.getAttribute('href')" % link_node)
        r["internal_link"] = href
        if href:
            page.click(f"#node-{link_node} .n-f2 a[data-node-link]")
            page.wait_for_timeout(900)
            r["after_link"] = page.evaluate("location.hash")
            if r["after_link"] != "#node-" + href[1:]:
                problems.append(f"the link {href} left the hash {r['after_link']}")
        else:
            problems.append(f"{link_node} has no internal link")
    ext = page.evaluate("[...document.querySelectorAll('.node a:not([data-node-link])')].filter(a => a.target !== '_blank' || !/noopener/.test(a.rel)).length")
    r["external_links"] = page.evaluate("document.querySelectorAll('.node a:not([data-node-link])').length")
    if ext:
        problems.append(f"{ext} external links do not open in a new tab with noopener")
    ctx.close()
    r["problems"] = problems
    return r


def run(a: argparse.Namespace) -> int:
    from playwright.sync_api import sync_playwright

    a.shots.mkdir(parents=True, exist_ok=True)
    res = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for w, h in ((1440, 900), (390, 844)):
            for scheme in ("light", "dark"):
                res.append(check(b, a.page.resolve().as_uri(), a.wide, a.link_node, a.shots, w, h, scheme))
        b.close()
    print(json.dumps(res, indent=1))
    bad = [(r["viewport"], r["scheme"], r["problems"]) for r in res if r["problems"]]
    for v, s, pr in bad:
        print(f"FAIL {v} {s}: {pr}", file=sys.stderr)
    print("ok" if not bad else f"{len(bad)} of {len(res)} runs failed", file=sys.stderr)
    return 1 if bad else 0
