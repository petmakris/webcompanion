// The canvas viewer's maths: where the one surface sits, how far it is zoomed,
// where every board goes and which images to load. Pure functions, run by the
// page and by the tests under node (skills/canvas/tests/test_canvas_math.py).
// Lifted from a journey canvas (canvas-view.ts, comment-point.ts), with
// the grid layout, the first view and the thumbnail choice added.
//
// A view is { x, y, z }: the surface's point (wx, wy) is drawn on screen at
// (x + wx * z, y + wy * z), relative to the canvas's top-left corner.
var CanvasMath = (function () {
  // Figma's range is 2 % to 400 %. Fit all may go lower when the surface needs it.
  var MIN_ZOOM = 0.02, MAX_ZOOM = 4;

  function clampZoom(z, min, max) {
    return Math.min(max, Math.max(min, z));
  }

  // The view at zoom z that keeps the surface point under (px, py) where it is.
  function zoomAt(view, px, py, z) {
    var wx = (px - view.x) / view.z, wy = (py - view.y) / view.z;
    return { x: px - wx * z, y: py - wy * z, z: z };
  }

  // Two fingers: the view that keeps the surface point first under their
  // midpoint (m0x, m0y) under their midpoint now, scaled by how far they spread.
  function pinchView(start, m0x, m0y, d0, mx, my, d, min, max) {
    var z = clampZoom(start.z * (d0 > 0 ? d / d0 : 1), min, max);
    var wx = (m0x - start.x) / start.z, wy = (m0y - start.y) / start.z;
    return { x: mx - wx * z, y: my - wy * z, z: z };
  }

  // One wheel event, as Chromium reports it, turned into a pan (dx, dy, in
  // screen pixels) or a zoom factor. A trackpad pinch arrives as a wheel with
  // ctrlKey; Ctrl or Cmd with a mouse wheel zooms too. Shift turns a mouse
  // wheel sideways. Lines and pages are scaled to pixels. ctrlHeld says the
  // Control key itself is down (a pinch sets ctrlKey without it): macOS zooms
  // in on a scroll up then, which Chromium reports as deltaY > 0 under natural
  // scrolling, so the sign flips; a pinch keeps spread-to-zoom-in.
  function wheelAction(deltaX, deltaY, deltaMode, ctrl, shift, pageH, ctrlHeld) {
    var unit = deltaMode === 1 ? 16 : deltaMode === 2 ? pageH : 1;
    var dx = deltaX * unit, dy = deltaY * unit;
    if (ctrl) {
      // A pinch sends small deltas many times a second; a mouse notch sends
      // 100 at once. Capping one event keeps a notch to about 1.5x.
      var capped = Math.max(-40, Math.min(40, dy));
      return { dx: 0, dy: 0, factor: Math.exp((ctrlHeld ? capped : -capped) * 0.01) };
    }
    if (shift && dx === 0) { dx = dy; dy = 0; }
    return { dx: dx, dy: dy, factor: 1 };
  }

  // Whether a press has moved far enough to be a drag. A drag never opens a
  // board; a finger is allowed more wobble than a mouse.
  function isDrag(dx, dy, pointerType) {
    var slop = pointerType === 'touch' ? 10 : 4;
    return dx * dx + dy * dy > slop * slop;
  }

  // The view that shows the box (bx, by, bw, bh) whole and centred in a
  // vw × vh canvas, with pad screen pixels round it, no larger than max zoom.
  function fitView(bx, by, bw, bh, vw, vh, pad, max) {
    var availW = Math.max(1, vw - pad * 2), availH = Math.max(1, vh - pad * 2);
    var z = Math.min(max, availW / Math.max(1, bw), availH / Math.max(1, bh));
    return { x: (vw - bw * z) / 2 - bx * z, y: (vh - bh * z) / 2 - by * z, z: z };
  }

  // The point (px, py) as a fraction of the box, each rounded to 1/10000;
  // null when it falls outside the box.
  function pointInBox(px, py, left, top, width, height) {
    if (!(width > 0) || !(height > 0)) return null;
    var fx = (px - left) / width, fy = (py - top) / height;
    if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return null;
    return { fx: Math.round(fx * 10000) / 10000, fy: Math.round(fy * 10000) / 10000 };
  }

  // Where the fraction (fx, fy) of a shot lies on screen, for the shot's box
  // (bx, by, bw, bh) on the surface and the view.
  function pinOnScreen(view, bx, by, bw, bh, fx, fy) {
    return { x: view.x + (bx + fx * bw) * view.z, y: view.y + (by + fy * bh) * view.z };
  }

  // A shot's frame on the surface: drawn `height` tall at its viewport's
  // aspect (a full-page shot shows its first screen; the rest is cropped), or
  // at its own aspect when it has no viewport, never taller than 2.4 widths.
  // `whole` (Whole page, the page's `fit`): the same width, and the frame as tall as the whole image.
  function frameOf(shot, height, whole) {
    var vw = shot.viewport ? shot.viewport.width : shot.width;
    var vh = shot.viewport ? shot.viewport.height : Math.min(shot.height, shot.width * 2.4);
    var w = height * vw / vh;
    // The whole shot drawn at the frame's scale: how far down it runs.
    var fullH = w * shot.height / shot.width;
    return { w: w, h: whole ? Math.max(height, fullH) : height, fullH: fullH };
  }

  // Every board at one size, in a grid under its group's title: boards wrap
  // into lines `lineW` wide. `shown(label)` says which shots are on show, and
  // `o.keep(board)`, when given, which boards: a group left with none of its
  // boards is left out whole. `o.folded(i)`, when given, says which groups
  // are collapsed: they keep their place and title, with no boards and a
  // panel `o.foldH` tall, the next group `o.foldGap` below.
  // A group that asks a question (canvas.py) is a grid: one column per option, in its
  // order, one line per row id, in the order the boards first name it. A column is as
  // wide as its widest board, a line as tall as its tallest. Above the grid, `head`
  // world pixels hold the question and each option's card; `u` is the unit the page
  // sizes that text by, a 45th of the narrowest column, so it reads at the zoom the
  // boards read at.
  function layoutQuestion(grp, shown, o, gy) {
    var cols = grp.options.map(function (op) { return { id: op.id, x: 0, w: 0 }; }), rows = [], rowH = {}, cells = [];
    var colOf = {}, b, s, c;
    cols.forEach(function (col, ci) { colOf[col.id] = ci; });
    for (b = 0; b < grp.boards.length; b++) {
      var bd = grp.boards[b], shots = [], sx = 0, boardH = o.height;
      if (o.keep && !o.keep(bd)) continue;
      for (s = 0; s < bd.shots.length; s++) {
        if (!shown(bd.shots[s].label) && bd.shots.length > 1) continue;
        var f = frameOf(bd.shots[s], o.height, o.whole);
        if (shots.length) sx += o.shotGap;
        shots.push({ i: s, x: sx, w: f.w, h: f.h, fullH: f.fullH });
        sx += f.w;
        if (f.h > boardH) boardH = f.h;
      }
      c = colOf[bd.option];
      if (!shots.length || c === undefined) continue;
      if (!(bd.row in rowH)) { rows.push(bd.row); rowH[bd.row] = 0; }
      rowH[bd.row] = Math.max(rowH[bd.row], boardH + o.captionH);
      cols[c].w = Math.max(cols[c].w, sx);
      cells.push({ i: b, c: c, row: bd.row, w: sx, h: boardH, shots: shots });
    }
    var narrow = Infinity, x = 0;
    cols.forEach(function (col) { if (!col.w) col.w = o.height * 0.45; narrow = Math.min(narrow, col.w); });
    cols.forEach(function (col) { col.x = x; x += col.w + o.boardGap; });
    var u = narrow / 45, head = Math.round(u * 30), rowY = {}, top = gy + head;
    rows.forEach(function (r) { rowY[r] = top; top += rowH[r] + o.rowGap; });
    var boards = cells.map(function (cl) { return { i: cl.i, x: cols[cl.c].x, y: rowY[cl.row], w: cl.w, h: cl.h, shots: cl.shots }; });
    var w = Math.max(x - o.boardGap, o.emptyW), h = rows.length ? top - o.rowGap - gy : head + o.emptyH;
    return { x: 0, y: gy, w: w, h: h, boards: boards, grid: { cols: cols, u: u, head: head } };
  }

  function layoutAt(groups, shown, o, lineW) {
    var out = [], y = 0, worldW = 0;
    for (var g = 0; g < groups.length; g++) {
      var grp = groups[g], gy = y, x = 0, lineTop = y, boards = [], lineH = 0, gw = 0;
      if (o.keep && !grp.boards.some(o.keep)) continue;
      if (o.folded && o.folded(g)) {
        out.push({ i: g, x: 0, y: gy, w: o.emptyW, h: o.foldH, boards: [], folded: true });
        y = gy + o.foldH + o.foldGap;
        continue;
      }
      if (grp.options) {
        var q = layoutQuestion(grp, shown, o, gy);
        q.i = g;
        out.push(q);
        if (q.w > worldW) worldW = q.w;
        y = gy + q.h + o.groupGap;
        continue;
      }
      for (var b = 0; b < grp.boards.length; b++) {
        var bd = grp.boards[b], shots = [], sx = 0, boardH = o.height;
        if (o.keep && !o.keep(bd)) continue;
        for (var s = 0; s < bd.shots.length; s++) {
          if (!shown(bd.shots[s].label) && bd.shots.length > 1) continue;
          var f = frameOf(bd.shots[s], o.height, o.whole);
          if (shots.length) sx += o.shotGap;
          shots.push({ i: s, x: sx, w: f.w, h: f.h, fullH: f.fullH });
          sx += f.w;
          if (f.h > boardH) boardH = f.h;
        }
        if (!shots.length) continue;
        // A board is as tall as its tallest frame (only Whole page makes them differ); a line as its tallest board.
        var bw = sx, bh = boardH + o.captionH;
        if (x > 0 && x + bw > lineW) { x = 0; lineTop += lineH + o.rowGap; lineH = 0; }
        boards.push({ i: b, x: x, y: lineTop, w: bw, h: boardH, shots: shots });
        x += bw + o.boardGap;
        if (bh > lineH) lineH = bh;
        if (x - o.boardGap > gw) gw = x - o.boardGap;
      }
      var gh = boards.length ? lineTop + lineH - gy : o.emptyH;
      out.push({ i: g, x: 0, y: gy, w: Math.max(gw, o.emptyW), h: gh, boards: boards });
      if (gw > worldW) worldW = gw;
      y = gy + gh + o.groupGap;
    }
    return { groups: out, w: Math.max(worldW, o.emptyW), h: Math.max(0, y - o.groupGap) };
  }

  // One column of groups, each under the one before, in reading order. Boards
  // wrap at six typical boards a line (more makes each board a speck when a
  // group fills the window's width), or the widest board when it is wider.
  var LINE_BOARDS = 6;

  // The room round boards, in proportion to their drawn height: a fixed 48 px
  // panel padding and 64 px between boards framed a 16:9 slide (270 tall) in a
  // thick border (1 December 2026). Tall boards (a phone) keep the old sizes,
  // the caps; short ones get less. The gap between groups keeps 80 px between
  // one panel's bottom and the next panel's title row.
  function spacing(height) {
    var clamp = function (v, lo, hi) { return Math.round(Math.max(lo, Math.min(hi, v))); };
    var pad = clamp(height * 0.08, 12, 48);
    return { pad: pad, boardGap: clamp(height * 0.12, 16, 64), rowGap: clamp(height * 0.15, 40, 72),
             groupGap: 2 * pad + 24 + 80 };
  }
  function layoutCanvas(groups, shown, opts) {
    var o = {
      height: opts.height, shotGap: opts.shotGap || 16, boardGap: opts.boardGap || 64,
      rowGap: opts.rowGap || 72, groupGap: opts.groupGap || 200, captionH: opts.captionH || 0,
      emptyW: opts.emptyW || 600, emptyH: opts.emptyH || 120, keep: opts.keep || null, whole: !!opts.whole,
      folded: opts.folded || null, foldH: opts.foldH || 0, foldGap: opts.foldGap || 120
    };
    var widths = [], g, b;
    for (g = 0; g < groups.length; g++) {
      for (b = 0; b < groups[g].boards.length; b++) {
        var bd = groups[g].boards[b], w = 0, n = 0;
        if (o.keep && !o.keep(bd)) continue;
        for (var s = 0; s < bd.shots.length; s++) {
          if (!shown(bd.shots[s].label) && bd.shots.length > 1) continue;
          w += frameOf(bd.shots[s], o.height).w + (n++ ? o.shotGap : 0);
        }
        if (n) widths.push(w);
      }
    }
    if (!widths.length) return layoutAt(groups, shown, o, o.emptyW);
    widths.sort(function (p, q) { return p - q; });
    var typical = widths[Math.floor(widths.length / 2)] + o.boardGap, widest = widths[widths.length - 1];
    return layoutAt(groups, shown, o, Math.max(widest, LINE_BOARDS * typical - o.boardGap + 1));
  }

  // The first view: the first group fills the window's width, but never so
  // small that a board is a speck. On a narrow window (a phone) its first
  // board fills the width instead. `top` screen pixels are left for the
  // group's title, above the 72 surface pixels of its panel's edge.
  function firstView(layout, vw, vh, pad, top) {
    var g = layout.groups[0];
    if (!g) return { x: pad, y: top, z: 1 };
    var avail = Math.max(1, vw - pad * 2);
    var z = avail / Math.max(1, g.w);
    var first = g.boards[0];
    if (first) z = Math.max(z, vw < 600 ? avail / first.w : Math.min(0.35, avail / first.w));
    z = clampZoom(z, MIN_ZOOM, 1);
    return { x: pad - g.x * z, y: top + (72 - g.y) * z, z: z };
  }

  // Which thumbnail to draw a frame `frameW` wide at zoom z on a screen of
  // pixel ratio dpr: 1 (drawn size) while it is enough, else 2 (twice).
  function thumbTier(z, dpr) {
    var need = z * (dpr || 1);
    return need <= 1.05 ? 1 : need <= 2.05 ? 2 : 3;
  }

  // Whether the surface box (bx, by, bw, bh) is on screen, or within `margin`
  // of a window's size of it, at the view.
  function inView(view, bx, by, bw, bh, vw, vh, margin) {
    var sx = view.x + bx * view.z, sy = view.y + by * view.z;
    var sw = bw * view.z, sh = bh * view.z, mx = vw * margin, my = vh * margin;
    return sx < vw + mx && sx + sw > -mx && sy < vh + my && sy + sh > -my;
  }

  return {
    MIN_ZOOM: MIN_ZOOM, MAX_ZOOM: MAX_ZOOM, clampZoom: clampZoom, zoomAt: zoomAt, pinchView: pinchView,
    wheelAction: wheelAction, isDrag: isDrag, fitView: fitView, pointInBox: pointInBox, pinOnScreen: pinOnScreen,
    frameOf: frameOf, layoutCanvas: layoutCanvas, spacing: spacing, firstView: firstView, thumbTier: thumbTier, inView: inView
  };
})();
if (typeof module !== 'undefined') module.exports = CanvasMath;
