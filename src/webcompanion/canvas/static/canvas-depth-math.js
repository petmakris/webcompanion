// The depth mode's maths: the outline laid out as frames inside frames, the camera that flies between them, which
// frames show at which tier, and the zoom range. Pure functions, run by the page (canvas-depth.js) and by the tests
// under node (skills/canvas/tests/test_canvas_depth_math.py). No DOM.
//
// Layout is in LOCAL units: every frame is FRAME_W wide in its own units, and a child sits inside its parent at
// a scale k (child unit = k parent units). Each node also gets its ABSOLUTE place in root units: S (the product
// of the k's down from the root), ox and oy. Absolute numbers are float64 and stay in JS: what is written to CSS is
// only ever a screen pixel position and a scale of a few units, so zooming 60 000 times in never overflows a style.
//
// A camera is { cx, cy, w }: the root-unit point at the centre of the usable area and the width of root units the
// window shows (w = W / Z). A view, as the page keeps it, is { x, y, z } with z = Z, the pixels per root unit.
var DepthMath = (function () {
  var K = {
    FRAME_W: 1000, FRAME_W_PORTRAIT: 520, FRAME_W_WIDE: 1600, // a frame is as wide as the window's shape asks: 1000 for a squarish window, up to 1600 for a wide one
    TEXT_MAX: 1040, HEAD_MAX: 1180, // the longest line of prose, and of a title or summary, in a frame's own units (the eye tires on more)
    TITLE_FS: 52, SUMMARY_FS: 28, BODY_FS: 28, CODE_FS: 20, SMALL_FS: 22, KICKER_FS: 30,
    PAD: 44, GAP: 28, CELL_GAP: 30, BAR_W: 14,
    MIN_K: 0.2, KID_S: 0.2, // a frame's children sit at least this big on screen when it is framed (the layout prefers it)
    // The tone-bar, glyph and title are readable (12 px) from this on-screen scale; the summary a little later.
    TIER0: 12 / 52, TIER1: 12 / 28, HYST: 1.06,
    // A frame that is not yet open is a CARD: its kicker, title and summary are drawn larger than their natural size (a boost
    // the page writes as --bt and --bs) so a card reads at CARD_T and CARD_S pixels however small it is; its children are
    // not drawn, a pip each stands in for them. A card opens (its children draw as cards in turn) once those would read.
    FADE_START: 1.5, FADE_END: 2.6, // an open group's header and overview band fade between these screen scales (its title is then about 80 to 135 px)
    CARD_T: 14.5, CARD_S: 12, BMAX: 2.4, BMAX_S: 2.8, CARD_MIN_S: 0.15, CARD_MIN_PX: 96,
    MIN_PX: 8,            // narrower than this on screen: not drawn, nor its subtree
    MAX_DRAWN: 72,
    MAX_CSS_SCALE: 8,     // a frame wider than 6 windows (a CSS scale of about 8 to 10) draws no face of its own; its children still draw
    ASPECT: 0.6, ASPECT_PORTRAIT: 1.7,
    READ_FS: 12,          // the smallest text, in screen pixels, at the scale a frame is opened
    FIT: 0.9, RHO: 1.414, ZOOM_OUT: 0.5, MAX_NATURAL: 4,
    // Format 2 (scenes): every frame is SCENE_W x SCENE_H in its own units and a child of width w su holds its scene at w / SCENE_W.
    SCENE_W: 1600, SCENE_H: 1000,
    FACE: { dot: 28, token: 110, label: 180, glance: 520, opening: 900 }, // px of a card's width where each face starts: dot, token, label, glance, opening, scene
    OPEN_FADE: [520, 760], MAX_ANIM: 40,
    SHAPE_F: { hero: 1.3, tile: 1.75, medallion: 2.4, step: 2.4, bead: 3 } // a narrow shape reaches each face at a narrower width
  };

  // ── Text height estimators: conservative, so a frame is never shorter than what it holds. ──
  function wrapLines(text, fs, width, cw) {
    var per = Math.max(1, Math.floor(width / (fs * (cw || 0.54))));
    var words = String(text).split(/\s+/), n = 1, cur = 0;
    for (var i = 0; i < words.length; i++) {
      var len = words[i].length;
      if (len > per) { if (cur) n++; n += Math.ceil(len / per) - 1; cur = len % per || per; continue; }
      if (cur === 0) cur = len; else if (cur + 1 + len <= per) cur += 1 + len; else { n++; cur = len; }
    }
    return n;
  }
  function textH(text, fs, width, lh, cw) { return wrapLines(text, fs, width, cw) * fs * (lh || 1.4); }

  // The rows a code line takes when it wraps as the page wraps it (pre-wrap: at spaces, else anywhere): the indent is
  // padding, then the rest breaks greedily. One character is held back as a margin of safety.
  function codeRows(text, cpl) {
    var indent = /^ */.exec(text)[0].length, per = Math.max(8, cpl - indent - 1), words = text.slice(indent).split(/(?<= )/), rows = 1, cur = 0;
    for (var i = 0; i < words.length; i++) {
      var w = words[i].length;
      if (w > per) { if (cur) rows++; rows += Math.ceil(w / per) - 1; cur = w % per || per; continue; }
      if (cur + w <= per || cur === 0) cur += w; else { rows++; cur = w; }
    }
    return rows;
  }

  var BLOCK_GAP = 26;
  // The height of one block at text width tw, and the smallest font in it (which decides when it reads).
  function blockSize(b, tw) {
    var F = K, h = 0, fs = F.BODY_FS, i, r, c;
    switch (b.kind) {
      case 'text': h = textH(b.text, F.BODY_FS, Math.min(tw, F.TEXT_MAX), 1.45); break;
      case 'bullets':
        for (i = 0; i < b.items.length; i++) h += textH(b.items[i], F.BODY_FS, Math.min(tw, F.TEXT_MAX) - 40, 1.4) + 12;
        break;
      case 'code':
        // Header 52, lines of 20 px at 1.6, a gutter of 3.2 em and a mark column: what is left of the width is text.
        var cpl = Math.max(20, Math.floor((tw + 48 - 90) / (F.CODE_FS * 0.62)));
        h = 52 + 22;
        for (i = 0; i < b.lines.length; i++) {
          var ln = b.lines[i], t = ln && (ln.t || ln), txt = '';
          if (ln && ln.gap) { h += F.CODE_FS * 1.6; continue; }
          if (Array.isArray(t)) for (c = 0; c < t.length; c++) txt += String(t[c][0]);
          h += codeRows(txt, cpl) * F.CODE_FS * 1.6;
        }
        if (b.note) h += 20 + textH(b.note, F.SMALL_FS, tw - 40, 1.4);
        fs = F.CODE_FS; break;
      case 'chips': {
        var rowW = 0, rows = 1;
        for (i = 0; i < b.items.length; i++) {
          var w = (b.items[i].label.length + (b.items[i].sub ? b.items[i].sub.length + 2 : 0)) * 13 + 84;
          if (rowW && rowW + w + 14 > tw) { rows++; rowW = 0; }
          rowW += w + 14;
        }
        h = rows * 60 + (rows - 1) * 14; fs = F.SMALL_FS; break;
      }
      case 'status':
        for (i = 0; i < b.rows.length; i++) {
          r = b.rows[i];
          h += textH(r.label, 26, tw - 80, 1.35) + (r.note ? textH(r.note, F.SMALL_FS, tw - 80, 1.35) : 0) + 24;
        }
        fs = F.SMALL_FS; break;
      case 'table': {
        var n = b.cols.length, cw = tw / n;
        h = 56;
        for (i = 0; i < b.rows.length; i++) {
          var rowH = 1;
          for (c = 0; c < n; c++) { var cell = b.rows[i][c]; rowH = Math.max(rowH, wrapLines(typeof cell === 'string' ? cell : cell.t, 24, cw - 36, 0.55)); }
          h += rowH * 24 * 1.4 + 24;
        }
        fs = 20; break; // the header row's size
      }
      case 'figure':
        h = 104 + (b.line ? textH(b.line, 26, tw, 1.35) + 6 : 0); fs = F.SMALL_FS; break;
      case 'quote':
        h = 20 + textH(b.text, 32, tw - 56, 1.4) + 14 + 36; fs = F.SMALL_FS; break;
      case 'svg':
        h = Math.min(520, tw * 0.6); fs = F.SMALL_FS; break;
      default: h = 0;
    }
    if (b.src) { h += 12 + textH('Source: ' + b.src, F.SMALL_FS, tw, 1.4); fs = Math.min(fs, F.SMALL_FS); }
    return { h: h, fs: fs };
  }
  function bodySize(body, tw) {
    var h = 0, fs = Infinity;
    for (var i = 0; i < (body || []).length; i++) {
      var s = blockSize(body[i], tw);
      h += s.h + (i ? BLOCK_GAP : 0);
      fs = Math.min(fs, s.fs);
    }
    return { h: h, fs: isFinite(fs) ? fs : K.BODY_FS };
  }
  // The "Depends on" row of chips (refs): one label, then a chip per target, packed into rows.
  function refsSize(node, byTitle, tw) {
    var refs = node.refs || [];
    if (!refs.length) return 0;
    var rowW = 190, rows = 1;
    for (var i = 0; i < refs.length; i++) {
      var w = Math.min(36, (byTitle[refs[i]] || '').length) * 13 + 84;
      if (rowW + w + 14 > tw) { rows++; rowW = 0; }
      rowW += w + 14;
    }
    return rows * 60 + (rows - 1) * 12 + 26;
  }
  // The header: kicker line (glyph, tone word, count), the title and the summary.
  function headerH(node, W) {
    var tw = Math.min(W - 2 * K.PAD - K.BAR_W, K.HEAD_MAX);
    return K.PAD * 0.8 + 44 + 14 + textH(node.title, K.TITLE_FS, tw, 1.16, 0.55) + 16 + textH(node.summary, K.SUMMARY_FS, tw, 1.4, 0.5) + K.PAD * 0.7;
  }

  // ── The layout. ──
  function build(node, parent, depth, byId, order) {
    var n = { id: node.id, node: node, parent: parent, depth: depth, leaf: !(node.children && node.children.length), children: [], index: order.length };
    order.push(n);
    byId[n.id] = n;
    (node.children || []).forEach(function (c) { n.children.push(build(c, n, depth + 1, byId, order)); });
    return n;
  }

  // The nodes' own frame heights, children first. Fills n.H (natural height at k = 1 unit), n.headH, n.bandH, n.cols,
  // n.k (the scale of its children) and the children's local places (lx, ly) and effective heights.
  function size(n, W, portrait, titles, ctx) {
    var node = n.node, tw = W - 2 * K.PAD - K.BAR_W;
    n.headH = headerH(node, W);
    var body = bodySize(node.body, tw), rh = refsSize(node, titles, tw);
    if (rh) { body.h += (body.h ? BLOCK_GAP : 0) + rh; body.fs = Math.min(body.fs, K.SMALL_FS); }
    n.fs = body.fs;
    if (n.leaf) {
      n.bodyH = body.h;
      n.H = n.headH + (body.h ? body.h + K.PAD * 0.4 : 0) + K.PAD * 0.9;
      n.openS = K.READ_FS / (node.body && node.body.length ? body.fs : K.SUMMARY_FS);
      n.openS = Math.max(n.openS, K.TIER1 * 1.12);
      n.k = 1; n.cols = 0; n.readS = n.openS;
      return;
    }
    n.bandH = body.h ? body.h + K.GAP : 0;
    n.bodyH = body.h;
    var kids = n.children, inner = W - 2 * K.PAD, top = n.headH + n.bandH, best = null, maxCols = portrait ? 2 : 4;
    var target = ctx.target;
    for (var cols = 1; cols <= Math.min(maxCols, kids.length); cols++) {
      var cell = (inner - (cols - 1) * K.CELL_GAP) / cols, k = cell / W;
      if (k < K.MIN_K && cols > 1) continue;
      var rows = [], y = 0;
      for (var i = 0; i < kids.length; i += cols) {
        var row = kids.slice(i, i + cols), rh = 0;
        row.forEach(function (c) { rh = Math.max(rh, c.H * k); });
        rows.push({ kids: row, h: rh });
        y += rh + (i ? K.CELL_GAP : 0);
      }
      // A last row shorter than the others is centred, so 3 + 1 does not hang to the left.
      var H = top + y + K.PAD;
      // Frames take the window's shape (target is the window's height over its width; too tall costs double what too short does, since
      // a short frame leaves air and a tall one cannot be seen whole), and the children, once the frame is
      // fitted, are not left smaller than KID_S on screen.
      var kidS = Math.min(ctx.vw * K.FIT / W, ctx.vh * K.FIT / H) * k;
      var score = Math.max(0, H / W - target) + Math.max(0, target - H / W) * 0.5 + (kids.length % cols && kids.length > cols ? 0.04 : 0) + Math.max(0, K.KID_S - kidS) * 3;
      if (!best || score < best.score) best = { score: score, cols: cols, k: k, cell: cell, rows: rows, H: H };
    }
    n.cols = best.cols; n.k = best.k; n.H = best.H;
    var yy = top;
    best.rows.forEach(function (row, ri) {
      var used = row.kids.length * best.cell + (row.kids.length - 1) * K.CELL_GAP, x0 = K.PAD + (inner - used) / 2;
      row.kids.forEach(function (c, ci) {
        c.lx = x0 + ci * (best.cell + K.CELL_GAP);
        c.ly = yy;
        c.cellH = row.h / best.k;      // the frame is stretched to its row, so a row is even
      });
      yy += row.h + K.CELL_GAP;
    });
    // A container's own region (its overview band) opens when the band's text reads; to read the container the camera
    // goes further, to where its children's titles (k times 60) read too.
    // It stays a card (title, summary, a pip per child) until its children would read as cards themselves.
    n.openS = Math.max(body.h ? K.READ_FS / body.fs : 0, K.TIER1 * 1.12, K.CARD_MIN_S / best.k);
    n.readS = n.openS;
  }

  // The frame width for a window of this shape (width over usable height): a wide window gets a wide frame, so the same
  // type is smaller against it and the frame is as wide as the window. Rounded to 100, so a small resize keeps the layout.
  function frameWidth(aspect) { return Math.round(Math.max(K.FRAME_W, Math.min(K.FRAME_W_WIDE, K.FRAME_W * aspect * 0.92)) / 100) * 100; }
  // layoutOutline(root, { portrait, vw, vh }) -> the whole layout, deterministic: the same input gives the same numbers.
  // Format 2: no size(), no reflow. A node's scale in its parent is lay.w / SCENE_W; its frame is SCENE_W x SCENE_H in its own units.
  function layoutV2(root, opts) {
    var byId = {}, order = [], top = build(root, null, 0, byId, order), maxDepth = 0, minS = 1;
    top.S = 1; top.ox = 0; top.oy = 0; top.kin = 1; top.k = 1; top.H = K.SCENE_H; top.cardH = K.SCENE_H; top.lx = 0; top.ly = 0;
    order.forEach(function (n) {
      var d = n.node, l = d.lay;
      if (n.parent) {
        var p = n.parent;
        n.kin = l.w / K.SCENE_W;
        n.S = p.S * n.kin;
        n.ox = p.ox + p.S * l.x;
        n.oy = p.oy + p.S * l.y;
        n.H = K.SCENE_H;
        n.cardH = l.h / n.kin;     // the card's height in the node's own units
        n.lx = l.x; n.ly = l.y;
      }
      n.k = n.kin; n.shape = (d.lay && d.lay.shape) || 'card';
      // A card in a narrow column carries the same words as a full one, so it reaches each face at the same scale.
      n.f = K.SHAPE_F[n.shape] || (n.parent && l && l.w < 320 ? 320 / l.w : 1);
      n.nlinks = d.scene && d.scene.lay ? d.scene.lay.links.length : 0;
      n.face = 'x'; n.fi = -1; n.tier = -2; n.openS = 0; n.readS = 0;
      maxDepth = Math.max(maxDepth, n.depth);
      minS = Math.min(minS, n.S);
    });
    // A part's frame is taller than its card, so a part near the bottom of its scene has a frame that runs past the scene's own:
    // Hr is the height, in a node's own units, that reaches the lowest frame of any part below it.
    order.forEach(function (n) { n.rY = n.oy + n.H * n.S; });
    for (var oi = order.length - 1; oi >= 0; oi--) { var on = order[oi]; if (on.parent && on.rY > on.parent.rY) on.parent.rY = on.rY; }
    order.forEach(function (n) { n.Hr = (n.rY - n.oy) / n.S; });
    return { nodes: order, byId: byId, root: top, W: K.SCENE_W, rootW: K.SCENE_W, rootH: K.SCENE_H, portrait: false, v2: true, target: 0.625, maxDepth: maxDepth, minS: minS };
  }
  var FACES = ['dot', 'token', 'label', 'glance', 'opening', 'scene'];
  function smoothstep(a, b, x) { var t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); }
  // The face of a v2 frame whose card is wpx wide on screen, with the page's 6 % hysteresis on the way down.
  // g shrinks the two big thresholds on a window narrower than 866 px, so a part that fills a phone still opens into its scene.
  function gOf(W) { return Math.min(1, Math.max(0.3, W / 866)); }
  function faceOfV2(n, wpx, prevFi, g) {
    var w = wpx * (n.f || 1), F = K.FACE; g = g || 1;
    function idx(w) { return w < F.dot ? 0 : w < F.token ? 1 : w < F.label ? 2 : w < F.glance * g ? 3 : w < F.opening * g ? 4 : 5; }
    var i = idx(w);
    if (typeof prevFi === 'number' && prevFi > i && prevFi >= 0) { if (idx(w * K.HYST) >= prevFi) i = prevFi; }
    return { fi: i, face: FACES[i], open: i >= 4 ? smoothstep(K.OPEN_FADE[0] * g, K.OPEN_FADE[1] * g, w) : 0 };
  }
  function cullV2(layout, view, W, H, centreY, opts) {
    var out = [], q = [layout.root], budget = (opts && opts.max) || K.MAX_DRAWN, big = 6 * Math.max(W, H) / layout.W;
    var c = camOf(view, W, centreY), Z = view.z, top = (opts && opts.top) || 0, claimed = {}, rects = {}, g = gOf(W), waiting = [];
    // Which sibling opens: the frames of neighbouring parts overlap (a frame is taller than its card), so the one under the
    // centre of the view is not always one. The one that was open a moment ago keeps it, so a view deep inside a scene stays
    // in it though a neighbour's card lies under the centre (a flight sets it along the path to its target); then a part whose
    // card holds the centre; then the first.
    var winners = {};
    layout.lastOpen = layout.lastOpen || {};
    function winner(parent) {
      if (parent.id in winners) return winners[parent.id];
      var best = null, bestRank = 9;
      for (var j = 0; j < parent.children.length; j++) {
        var m = parent.children[j], mw = layout.W * m.S * Z;
        if (mw * (m.f || 1) < 8 || faceOfV2(m, mw, m.fi, g).fi < 4) continue;
        var mx = (m.ox - c.cx) * Z + W / 2, my = (m.oy - c.cy) * Z + centreY, cx0 = W / 2, cy0 = centreY;
        if (cx0 < mx || cx0 > mx + mw || cy0 < my || cy0 > my + m.Hr * m.S * Z) continue;
        var rank = layout.lastOpen[parent.id] === m.id ? 0 : cy0 <= my + m.cardH * m.S * Z ? 1 : 2;
        if (rank < bestRank) { best = m.id; bestRank = rank; }
      }
      winners[parent.id] = best;
      if (best) layout.lastOpen[parent.id] = best;
      return best;
    }
    for (var qi = 0; qi < q.length && out.length < budget; qi++) {
      var n = q[qi], s = n.S * Z, wpx = layout.W * s;
      var x = (n.ox - c.cx) * Z + W / 2, y = (n.oy - c.cy) * Z + centreY;
      if (wpx * (n.f || 1) < 8) continue;
      var f = faceOfV2(n, wpx, n.fi, g), opened = f.fi >= 4;
      if (!n.parent) { f = { fi: 5, face: 'scene', open: 1 }; opened = true; }
      var hpx = (opened || !n.parent ? n.H : n.cardH) * s;
      // A part as big as the window is a scene, and its frame (1600 x 1000) is taller than its card, so it would lie over its
      // neighbours: only the one under the centre of the view opens, and the others give way.
      if (opened && n.parent) {
        if (winner(n.parent) !== n.id) {
          // A big part beside the open one would crowd its frame, so it waits; when no part of its scene is open (the view is
          // between two of them, as in the middle of a flight) it is drawn after all, as its card, so the view is never empty.
          if (wpx * (n.f || 1) >= K.FACE.opening * g * 0.55) { n.fi = 3; n.face = 'glance'; waiting.push({ n: n, s: s, x: x, y: y, wpx: wpx }); continue; }
          f = { fi: 3, face: 'glance', open: 0 }; opened = false; hpx = n.cardH * s;
        } else { claimed[n.parent.id] = n.id; rects[n.parent.id] = { x: x, y: y, w: wpx, h: hpx }; }
      }
      if (x > W || y > H || x + wpx < 0 || y + (opened ? n.Hr * s : hpx) < top) continue;
      var face = s <= big;
      n.fi = f.fi; n.face = f.face; n.tier = f.fi;
      out.push({ n: n, s: s, x: x, y: y, wpx: wpx, tier: f.fi, face: face, fa: f.face, open: f.open, opened: opened, anim: false,
        fade: opened ? 1 - smoothstep(2.2 * W, 3.4 * W, wpx) : 1 });
      if (opened || !face) for (var i = 0; i < n.children.length; i++) q.push(n.children[i]);
    }
    waiting.forEach(function (w) {
      if (out.length >= budget) return;
      var hp = w.n.cardH * w.s, r = rects[w.n.parent.id];
      // beside an open part its big neighbours stay as cards where they do not lie under its frame: the reader keeps where he is
      if (claimed[w.n.parent.id] && (!r || (w.x < r.x + r.w + 10 && r.x < w.x + w.wpx + 10 && w.y < r.y + r.h + 10 && r.y < w.y + hp + 10))) return;
      if (w.x > W || w.y > H || w.x + w.wpx < 0 || w.y + hp < top) return;
      w.n.tier = 3;
      out.push({ n: w.n, s: w.s, x: w.x, y: w.y, wpx: w.wpx, tier: 3, face: true, fa: 'glance', open: 0, opened: false, anim: false, fade: 1, aside: !!claimed[w.n.parent.id] });
    });
    // A scene gives up its furniture only to a part that has opened inside it; with none open it keeps its ribbons and headers.
    out.forEach(function (it) { if (it.opened && !claimed[it.n.id]) it.fade = 1; });
    // Only the frames nearest the centre animate their dots, and no more than MAX_ANIM paths in all.
    var cand = out.filter(function (it) { return it.opened && it.n.nlinks; });
    cand.sort(function (a, b) {
      var da = Math.abs(a.x + a.wpx / 2 - W / 2) + Math.abs(a.y + a.wpx * 0.3125 - centreY), db = Math.abs(b.x + b.wpx / 2 - W / 2) + Math.abs(b.y + b.wpx * 0.3125 - centreY);
      return da - db || (a.n.index - b.n.index);
    });
    var left = K.MAX_ANIM;
    cand.forEach(function (it) { if (it.n.nlinks <= left) { it.anim = true; left -= it.n.nlinks; } });
    return out;
  }
  function layoutOutline(root, opts) {
    if (root && root.lay === undefined && root.scene) return layoutV2(root, opts);
    var portrait = !!(opts && opts.portrait), o = opts || {};
    var vw = o.vw || 1440, vh = o.vh || 825, aspect = vw / vh;
    var W = portrait ? K.FRAME_W_PORTRAIT : frameWidth(aspect);
    var ctx = { target: portrait ? K.ASPECT_PORTRAIT : Math.max(0.42, Math.min(1.1, 1 / aspect)), vw: vw, vh: vh };
    var byId = {}, order = [], top = build(root, null, 0, byId, order);
    // Heights first, deepest first (preorder reversed puts children before parents).
    var titles = {};
    order.forEach(function (n) { titles[n.id] = n.node.title; });
    for (var i = order.length - 1; i >= 0; i--) size(order[i], W, portrait, titles, ctx);
    // The tree is laid out at the same width in every frame; a child's own frame is W wide in its own units.
    top.S = 1; top.ox = 0; top.oy = 0; top.k = top.k || 1; top.lx = 0; top.ly = 0; top.cellH = top.H;
    var maxDepth = 0, minS = 1;
    order.forEach(function (n) {
      if (n.parent) {
        var p = n.parent;
        n.S = p.S * p.k;
        n.ox = p.ox + p.S * n.lx;
        n.oy = p.oy + p.S * n.ly;
      }
      n.H = n.parent ? n.cellH : n.H;
      maxDepth = Math.max(maxDepth, n.depth);
      minS = Math.min(minS, n.S);
      n.tier = -2;
    });
    // k of a frame = its own children's scale; `kin` is the scale it has inside its parent.
    order.forEach(function (n) { n.kin = n.parent ? n.parent.k : 1; });
    return { nodes: order, byId: byId, root: top, W: W, rootW: W, rootH: top.H, portrait: portrait, target: ctx.target, maxDepth: maxDepth, minS: minS };
  }

  // ── The camera. ──
  function cosh(x) { return (Math.exp(x) + Math.exp(-x)) / 2; }
  function sinh(x) { return (Math.exp(x) - Math.exp(-x)) / 2; }
  function tanh(x) { if (x > 20) return 1; if (x < -20) return -1; var a = Math.exp(2 * x); return (a - 1) / (a + 1); }
  // van Wijk and Nuij: the flight from camera a to b along which the picture moves at one steady speed on screen.
  // `w` is the width of root units in the window. It zooms out toward the common ancestor and back in on its own.
  function flight(a, b, W, rho) {
    rho = rho || K.RHO;
    var dx = b.cx - a.cx, dy = b.cy - a.cy, u1 = Math.sqrt(dx * dx + dy * dy), S, at;
    if (u1 < 1e-9 * Math.max(a.w, b.w)) {
      S = Math.log(b.w / a.w) / rho;
      at = function (k) {
        if (k <= 0) return { cx: a.cx, cy: a.cy, w: a.w };
        if (k >= 1 || S === 0) return { cx: b.cx, cy: b.cy, w: b.w };
        return { cx: a.cx, cy: a.cy, w: a.w * Math.exp(rho * S * k) };
      };
      var dur0 = Math.max(450, Math.min(1800, Math.round(Math.abs(S) * 600)));
      return { duration: dur0, length: Math.abs(S), at: at };
    }
    var r2 = rho * rho, r4 = r2 * r2;
    var b0 = (b.w * b.w - a.w * a.w + r4 * u1 * u1) / (2 * a.w * r2 * u1);
    var b1 = (b.w * b.w - a.w * a.w - r4 * u1 * u1) / (2 * b.w * r2 * u1);
    // -asinh(b) is log(sqrt(b²+1) - b), which loses every digit for a large b: a flight into a deep zoom was NaN
    var q0 = -Math.asinh(b0), q1 = -Math.asinh(b1);
    S = (q1 - q0) / rho;
    at = function (k) {
      if (k <= 0) return { cx: a.cx, cy: a.cy, w: a.w };
      if (k >= 1) return { cx: b.cx, cy: b.cy, w: b.w };
      var s = k * S;
      var u = (a.w / r2) * cosh(q0) * tanh(rho * s + q0) - (a.w / r2) * sinh(q0);
      var w = a.w * cosh(q0) / cosh(rho * s + q0);
      return { cx: a.cx + dx / u1 * u, cy: a.cy + dy / u1 * u, w: w };
    };
    return { duration: Math.max(450, Math.min(1800, Math.round(Math.abs(S) * 600))), length: Math.abs(S), at: at };
  }

  // Camera from / to a page view. centreY is the screen y of the usable area's centre.
  function camOf(view, W, centreY) { return { cx: (W / 2 - view.x) / view.z, cy: (centreY - view.y) / view.z, w: W / view.z }; }
  function viewOfCam(c, W, centreY) { var z = W / c.w; return { x: W / 2 - c.cx * z, y: centreY - c.cy * z, z: z }; }
  // Absolute (root units) to screen and back, by differences so the big numbers cancel before they are multiplied.
  function toScreen(view, W, centreY, ax, ay) {
    var c = camOf(view, W, centreY);
    return { x: (ax - c.cx) * view.z + W / 2, y: (ay - c.cy) * view.z + centreY };
  }
  function toAbs(view, W, centreY, sx, sy) {
    var c = camOf(view, W, centreY);
    return { x: (sx - W / 2) / view.z + c.cx, y: (sy - centreY) / view.z + c.cy };
  }

  // ── Tiers ──
  // A frame's tier: 'sil' a silhouette; 0 kicker and title; 1 and the summary; 2 open. (n.tier holds -1 for a silhouette.)
  // What a frame that is not open shows at screen scale s: a card. Returns { tier, bt, bs }: tier 'sil' (a tinted block),
  // 0 (kicker and title) or 1 (and the summary); bt and bs are the boosts of the title and of the summary, which make them
  // read at CARD_T and CARD_S pixels (never smaller than natural). A card shows only what fits in it, so a small one gives up
  // its summary first and then its title.
  function cardOf(n, s, layoutW) {
    var d = n.node, tw = layoutW - 102, wpx = layoutW * s;
    if (wpx < K.CARD_MIN_PX || s < K.TIER0 * 0.7) return { tier: 'sil', bt: 1, bs: 1 };
    var bt = Math.min(K.BMAX, Math.max(1, K.CARD_T / (K.TITLE_FS * s))), bs = Math.min(K.BMAX_S, Math.max(1, K.CARD_S / (K.SUMMARY_FS * s)));
    var pips = n.leaf ? 0 : 34 * bt + 18;
    function titleH(b) { return wrapLines(d.title, K.TITLE_FS * b, tw, 0.53) * K.TITLE_FS * b * 1.16; }
    var tH = titleH(bt), head = 35 + (44 + 14) * bt;
    // The title at its boost, else at its natural size, else nothing.
    if (head + tH + pips + 24 > n.H) {
      bt = 1; tH = titleH(1); head = 35 + 58;
      if (K.TITLE_FS * s < 11 || head + tH + pips + 24 > n.H) return { tier: 'sil', bt: 1, bs: 1 };
    }
    // With the summary the kicker (glyph and tone word) is boosted with it.
    var bk = Math.max(bt, bs), headS = 35 + (44 + 14) * bk;
    var sH = 16 * bs + wrapLines(d.summary, K.SUMMARY_FS * bs, tw, 0.5) * K.SUMMARY_FS * bs * 1.4;
    if (headS + tH + sH + pips + 30 > n.H) return { tier: 0, bt: bt, bs: 1 };
    // Room left under the summary for the children's titles, one line each: then they stand in place of the pips.
    var line = 48 * bs, rows = n.leaf ? 0 : n.children.length, room = n.H - (headS + tH + sH + 24 + 20 * bs);
    var ol = rows > 0 && rows <= 6 && rows * line <= room;
    return { tier: 1, bt: bt, bs: bs, bk: bk, ol: ol };
  }
  function faceOf(n, s, prev, layoutW) {
    var open = s >= n.openS || (prev === 2 && s * K.HYST >= n.openS);
    if (open) return { tier: 2, bt: 1, bs: 1, bk: 1 };
    var f = cardOf(n, s, layoutW);
    // Held by 6 % on the way down, so a frame at a boundary does not flicker.
    if (typeof prev === 'number' && prev >= 0 && prev < 2 && (f.tier === 'sil' ? -1 : f.tier) < prev) {
      var g = cardOf(n, s * K.HYST, layoutW);
      if (g.tier !== 'sil' && g.tier >= prev) return { tier: prev, bt: g.bt, bs: g.bs, bk: g.bk, ol: g.ol };
    }
    return f;
  }

  // The frames to draw for a view: breadth first, so the larger frames come first and a budget cuts the smallest.
  // Returns [{ n, s, x, y, wpx, tier, bt, bs, face }] (x, y, wpx on screen; face false when the frame needs a CSS scale
  // too large to draw and so leaves its drawing to its children). A frame's children are drawn only once it is open.
  function cull(layout, view, W, H, centreY, opts) {
    if (layout.v2) return cullV2(layout, view, W, H, centreY, opts);
    var out = [], q = [layout.root], budget = (opts && opts.max) || K.MAX_DRAWN, big = 6 * Math.max(W, H) / layout.W;
    var c = camOf(view, W, centreY), Z = view.z, top = (opts && opts.top) || 0;
    for (var qi = 0; qi < q.length && out.length < budget; qi++) {
      var n = q[qi], s = n.S * Z, wpx = layout.W * s, hpx = n.H * s;
      var x = (n.ox - c.cx) * Z + W / 2, y = (n.oy - c.cy) * Z + centreY;
      if (wpx < K.MIN_PX) continue;
      if (x > W || y > H || x + wpx < 0 || y + hpx < top) continue;
      var f = faceOf(n, s, n.tier, layout.W), tier = f.tier;
      var face = s <= big;
      if (!face) { tier = 2; f = { tier: 2, bt: 1, bs: 1 }; }
      n.tier = typeof tier === 'number' ? tier : -1;
      out.push({ n: n, s: s, x: x, y: y, wpx: wpx, tier: tier, bt: f.bt, bs: f.bs, bk: f.bk || f.bt, ol: !!f.ol, face: face });
      if (tier === 2) for (var i = 0; i < n.children.length; i++) q.push(n.children[i]);
    }
    return out;
  }

  // ── Framing and range ──
  // The view that frames the frames `ids` (a union box) in the usable area: vp = { W, H, top, pad }.
  function viewFor(layout, ids, mode, vp) {
    var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, openS = 0, S = 1, one = ids.length === 1, i;
    for (i = 0; i < ids.length; i++) {
      var n = layout.byId[ids[i]];
      x0 = Math.min(x0, n.ox); y0 = Math.min(y0, n.oy);
      x1 = Math.max(x1, n.ox + layout.W * n.S); y1 = Math.max(y1, n.oy + n.H * n.S);
      openS = Math.max(openS, n.readS); S = n.S;
    }
    var availW = Math.max(1, vp.W - 2 * vp.pad), availH = Math.max(1, vp.H - vp.top - 2 * vp.pad);
    var bw = x1 - x0, bh = y1 - y0;
    var fit = Math.min(availW / bw, availH / bh) * (K.FIT / 0.9 > 1 ? 1 : 1);
    // 90 % of the free area, so the frame has air round it.
    var zf = Math.min(vp.W * K.FIT / bw, (vp.H - vp.top) * K.FIT / bh);
    var z = zf;
    if (mode !== 'fit' && one && n !== layout.root) z = Math.max(zf, 1.1 * openS / S);
    // 'start' reads even the root, for a window too small to read it whole.
    if (mode === 'start' && one) z = Math.max(zf, 1.1 * openS / S);
    if (mode === 'fit' || !one || (n === layout.root && mode !== 'start')) z = zf;
    // Format 2: a frame fits itself; a leaf whose plate is small (a ref, a figure or a quote) is shown at half the window's width, its scene round it.
    if (layout.v2 && one && smallPlate(n) && vp.W >= 700) z = Math.min(zf, vp.W * 0.5 / (layout.W * n.S));
    // An axis that fits the window is centred, even when it leaves less than the padding; one that does not is anchored
    // at its start, a padding in.
    // Format 2 on a phone: a leaf is read at 1.5 windows wide (its type is then 12 px or more), centred.
    var phoneLeaf = layout.v2 && one && n.leaf && n !== layout.root && vp.W < 700;
    if (phoneLeaf) z = 1.5 * vp.W / (layout.W * n.S);
    var vx = bw * z > vp.W && !phoneLeaf ? vp.pad - x0 * z : vp.W / 2 - (x0 + bw / 2) * z;
    var vy = bh * z > vp.H - vp.top ? vp.top + vp.pad - y0 * z : vp.top + (vp.H - vp.top) / 2 - (y0 + bh / 2) * z;
    return { x: vx, y: vy, z: z };
  }
  function smallPlate(n) {
    var p = n.node.plate;
    return !!(n.leaf && p && p.blocks && p.blocks.every(function (b) { return b.kind === 'ref' || b.kind === 'figure' || b.kind === 'quote'; }));
  }
  // The zoom the whole outline needs to fit, and the one at which the deepest frame is 4 times its natural size.
  function range(layout, vp) {
    // The root fitted at 90 %, and half of that: room to pull back and see the whole with air round it.
    var fit = Math.min(vp.W * K.FIT / layout.W, (vp.H - vp.top) * K.FIT / layout.rootH);
    return { min: fit * K.ZOOM_OUT, max: Math.max(K.MAX_NATURAL / layout.minS, fit * 4) };
  }
  // The deepest frame under the window's centre that reads (s >= 0.4); null if none.
  function readingAt(layout, view, W, H, centreY) {
    var c = camOf(view, W, centreY), best = null, n = layout.root;
    while (n) {
      var s = n.S * view.z;
      if (layout.v2) {
        // a node is read once it has opened into its own scene; its box is the card until then
        var gg = gOf(W);
        if (layout.W * s * (n.f || 1) < K.FACE.glance * gg * 0.9 && n !== layout.root) break;
        var hh = n.parent && layout.W * s * (n.f || 1) < K.FACE.glance * gg ? n.cardH : n.Hr;
        if (c.cx < n.ox || c.cx > n.ox + layout.W * n.S || c.cy < n.oy || c.cy > n.oy + hh * n.S) break;
        best = n;
        var nx = null, lo = layout.lastOpen && layout.lastOpen[n.id], order = n.children.slice();
        // the part that is open keeps the reading when a neighbour's card lies under the centre (as in the page's cull)
        if (lo) order.sort(function (a, b) { return (b.id === lo) - (a.id === lo); });
        for (var j = 0; j < order.length; j++) {
          var cj = order[j], cw = layout.W * cj.S, chh = cw * view.z * (cj.f || 1) >= K.FACE.glance * gg * 0.9 ? cj.Hr : cj.cardH;
          if (c.cx >= cj.ox && c.cx <= cj.ox + cw && c.cy >= cj.oy && c.cy <= cj.oy + chh * cj.S) { nx = cj; break; }
        }
        n = nx;
        continue;
      }
      if (s < K.TIER1) break;
      if (c.cx < n.ox || c.cx > n.ox + layout.W * n.S || c.cy < n.oy || c.cy > n.oy + n.H * n.S) break;
      best = n;
      var next = null;
      for (var i = 0; i < n.children.length; i++) {
        var ch = n.children[i];
        if (c.cx >= ch.ox && c.cx <= ch.ox + layout.W * ch.S && c.cy >= ch.oy && c.cy <= ch.oy + ch.H * ch.S) { next = ch; break; }
      }
      n = next;
    }
    return best;
  }

  var api = { K: K, wrapLines: wrapLines, textH: textH, blockSize: blockSize, bodySize: bodySize, layoutOutline: layoutOutline,
    smoothstep: smoothstep, faceOfV2: faceOfV2, smallPlate: smallPlate, gOf: gOf, flight: flight, camOf: camOf, viewOfCam: viewOfCam, toScreen: toScreen, toAbs: toAbs, cull: cull, faceOf: faceOf, cardOf: cardOf, frameWidth: frameWidth, viewFor: viewFor, range: range, readingAt: readingAt };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  return api;
})();
