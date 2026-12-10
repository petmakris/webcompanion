// Semantic zoom: a canvas of nodes whose detail shows by zoom (canvas.py, "nodes"). The same
// pan and zoom as the screenshots; the world holds cards instead of boards. A card has three
// faces, one per level, and the zoom picks one for every card at once:
//   level 0  the glance: its picture, name and state, counter-scaled (canvas-nodes.css) so they
//            stay readable as the view zooms out to the whole picture
//   level 1  the card: link chips, the trigger, a figure, the owner (and `facts` rows)
//   level 2  the depth: the same, small, beside code panels, secret tokens and status rows
// Faces cross-fade as the zoom passes a level. A frame is a panel, a heading or a funnel behind
// the cards; an edge joins two nodes as a line or a ribbon, and may carry moving dots (`flow`).
// A link on a card opens (https in a new tab; #id zooms to that node). A click on a card zooms
// to it. Variants (today and the target) are shown together or one at a time.
// Runs last in the page's closure: it adds to `hooks` and starts the view itself.
var NODES = DATA.nodes;
if (NODES) (function () {
  var LEVELS = NODES.levels || [0.6, 1.3];
  var VARIANTS = NODES.variants || [];
  var VAR_KEY = 'canvas-variant:' + (DATA.id || location.pathname);
  var variant = 'both';
  var saved = load(VAR_KEY);
  if (saved === 'both' || VARIANTS.some(function (v) { return v.id === saved; })) variant = saved || 'both';
  var byId = {};
  var NS = 'http://www.w3.org/2000/svg';

  function headHtml(it) {
    return '<header class="n-head">' + iconHtml(it) + '<div class="n-head-text">' +
      (it.kicker ? '<span class="n-kicker">' + esc(it.kicker) + (it.badge ? '<b class="n-kbadge">' + esc(it.badge) + '</b>' : '') + '</span>' : '') +
      (it.title ? '<h3 class="n-title">' + link(it.href, esc(it.title), 'n-link n-title-link') + '</h3>' : '') +
      (it.summary ? '<p class="n-summary">' + esc(it.summary) + '</p>' : '') + '</div>' + stateHtml(it.state) + '</header>';
  }

  // Frames first (behind), then the edges, then the nodes.
  var frames = (NODES.frames || []).map(function (f) {
    var d = { f: f, kind: 'frame', id: f.id, x: f.x, y: f.y, w: f.w, h: f.h, variant: f.variant || null, el: null };
    if (f.shape !== 'funnel') {
      var legend = (f.legend || []).length ? '<ul class="n-legend">' + f.legend.map(function (l) {
        return '<li class="st-' + esc(l.tone || 'idle') + '"><i></i><b>' + esc(l.label) + '</b>' + (l.note ? '<span>' + esc(l.note) + '</span>' : '') + '</li>';
      }).join('') + '</ul>' : '';
      d.el = world.appendChild(el('div', 'n-frame' + (f.shape === 'heading' ? ' heading' : ''),
        '<h2 class="n-frame-title">' + esc(f.title || '') + '</h2>' + (f.subtitle ? '<p class="n-frame-sub">' + esc(f.subtitle) + '</p>' : '') + legend));
      d.el.style.cssText = 'left:' + f.x + 'px;top:' + f.y + 'px;width:' + f.w + 'px;height:' + f.h + 'px';
    }
    byId[f.id] = d;
    return d;
  });
  var svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('class', 'n-svg');
  svg.setAttribute('aria-hidden', 'true');
  world.appendChild(svg);
  var items = (NODES.items || []).map(function (it) {
    var tone = it.tone || 'neutral', pill = it.shape === 'pill';
    var e, inner;
    if (pill) {
      inner = '<span class="n-pill-in">' + glyph(it.glyph || 'dispatch') + '<code>' + esc(it.title || it.id) + '</code></span>';
    } else {
      var glance = (it.glance || []).map(function (g) { return '<p>' + esc(g) + '</p>'; }).join('');
      var tiles = tilesOf(it);
      var facts = (it.facts || []).length ? '<dl class="n-facts">' + it.facts.map(rowHtml).join('') + '</dl>' : '';
      var details = (it.details || []).length ? '<dl class="n-details">' + it.details.map(rowHtml).join('') + '</dl>' : '';
      var code = (it.code || []).map(codeHtml).join('');
      var f0 = '<div class="n-face n-f0">' + iconHtml(it) + '<div class="n-f0-text">' +
        (it.title ? '<h3 class="n-title">' + esc(it.title) + '</h3>' : '') + stateHtml(it.state && { tone: it.state.tone, label: it.state.short || it.state.label }) +
        (glance ? '<div class="n-glance">' + glance + '</div>' : '') + '</div></div>';
      var f1 = '<div class="n-face n-f1">' + headHtml(it) + chipsHtml(it) +
        (tiles.length ? '<div class="n-tiles">' + tiles.map(tileHtml).join('') + '</div>' : '') +
        (it.callout ? '<p class="n-callout st-' + esc((it.state && it.state.tone) || 'idle') + '">' + esc(it.callout) + '</p>' : '') +
        (tokensHtml(it) || statusHtml(it) ? '<div class="n-more">' + tokensHtml(it) + statusHtml(it) + '</div>' : '') +
        (facts ? '<div class="n-body">' + facts + '</div>' : '') + '</div>';
      var infoA = chipsHtml(it) + (tiles.length ? '<div class="n-kv">' + tiles.map(tileHtml).join('') + '</div>' : '');
      var infoB = tokensHtml(it) + statusHtml(it) + (facts || details ? '<div class="n-body">' + facts + details + '</div>' : '');
      var f2 = '<div class="n-face n-f2">' + headHtml(it) + '<div class="n-deep' + (code ? '' : ' no-code') + '">' +
        '<div class="n-info' + (infoA && infoB ? ' two' : '') + '">' + (infoA ? '<div class="n-info-a">' + infoA + '</div>' : '') + (infoB ? '<div class="n-info-b">' + infoB + '</div>' : '') + '</div>' +
        (code ? '<div class="n-codes">' + code + '</div>' : '') + '</div></div>';
      inner = '<span class="n-strip"></span>' + f0 + f1 + f2;
    }
    e = el('section', 'node tone-' + tone + ' lv-0' + (pill ? ' pill' : '') + (it.h > it.w * 0.55 ? ' tall' : '') + (it.w >= 600 ? ' wide' : '') +
      (it.state ? ' has-state state-' + (it.state.tone || 'idle') : '') + (it.cols ? ' cols-' + it.cols : ''), inner);
    e.id = 'node-' + it.id;
    e.tabIndex = 0;
    e.setAttribute('role', 'group');
    e.setAttribute('aria-label', (it.kicker ? it.kicker + ': ' : '') + (it.title || it.id) + (it.state ? ', ' + it.state.label : ''));
    e.setAttribute('data-node', it.id);
    e.style.cssText = 'left:' + it.x + 'px;top:' + it.y + 'px;width:' + it.w + 'px;height:' + it.h + 'px' + (it.scale ? ';--scale:' + Number(it.scale) : '');
    world.appendChild(e);
    // A card with no code and no detail rows has nothing more to show at level 2: it keeps its level 1.
    var deep = pill || (it.code || []).length || (it.details || []).length;
    var d = { f: it, kind: 'node', id: it.id, x: it.x, y: it.y, w: it.w, h: it.h, variant: it.variant || null, el: e, lv: 0, pill: pill, max: deep ? 2 : 1 };
    byId[it.id] = d;
    return d;
  });

  // The funnel polygons and the edges. A ribbon (`w`) is a filled band that narrows from w[0] to w[1]; its colour
  // runs from the edge's tone into the accent, so many bands read as one stream. `flow` adds dots that move along it.
  var defs = document.createElementNS(NS, 'defs');
  svg.appendChild(defs);
  var gradients = {};
  function gradient(tone, to) {
    var id = 'n-grad-' + tone + '-' + to;
    if (!gradients[id]) {
      var g = document.createElementNS(NS, 'linearGradient');
      g.setAttribute('id', id);
      g.innerHTML = '<stop offset="0" class="gs tone-' + tone + '"/><stop offset="1" class="gs tone-' + to + '"/>';
      defs.appendChild(g);
      gradients[id] = g;
    }
    return 'url(#' + id + ')';
  }
  var edges = (NODES.edges || []).map(function (e) {
    var tone = e.tone || 'neutral', g = document.createElementNS(NS, 'g'), p = document.createElementNS(NS, 'path'), flow = null;
    g.setAttribute('class', 'n-edge-g tone-' + tone + (e.dashed ? ' dashed' : ''));
    p.setAttribute('class', (e.w ? 'n-ribbon' : 'n-edge') + ' tone-' + tone);
    if (e.w) p.setAttribute('fill', gradient(tone, e.tone_to || tone));
    g.appendChild(p);
    if (e.flow) {
      flow = document.createElementNS(NS, 'path');
      flow.setAttribute('class', 'n-flow tone-' + tone + (e.flow === 'slow' ? ' slow' : ''));
      g.appendChild(flow);
    }
    svg.appendChild(g);
    return { e: e, el: g, path: p, flow: flow, variant: e.variant || null };
  });
  frames.forEach(function (d) {
    if (d.f.shape !== 'funnel') return;
    var f = d.f, n = f.narrow || f.h / 4, cy = f.y + f.h / 2;
    var poly = document.createElementNS(NS, 'polygon');
    poly.setAttribute('class', 'n-funnel');
    poly.setAttribute('points', [f.x, f.y, f.x, f.y + f.h, f.x + f.w, cy + n / 2, f.x + f.w, cy - n / 2].join(' '));
    svg.insertBefore(poly, defs.nextSibling);
    d.el = poly;
  });
  function endpoint(ref, from, y) {
    if (typeof ref === 'object') return { x: ref.x, y: ref.y };
    var t = byId[ref];
    if (t.kind === 'frame') return { x: t.x, y: from.y };
    return { x: t.x, y: y != null ? y : t.y + t.h / 2 };
  }
  function curve(p1, p2) {
    var mx = (p1.x + p2.x) / 2;
    return 'C' + mx + ' ' + p1.y + ' ' + mx + ' ' + p2.y + ' ' + p2.x + ' ' + p2.y;
  }
  edges.forEach(function (ed) {
    var e = ed.e, a = byId[e.from], p1 = { x: a.x + a.w, y: e.from_y != null ? e.from_y : a.y + a.h / 2 }, p2 = endpoint(e.to, p1, e.to_y);
    var centre = 'M' + p1.x + ' ' + p1.y + (p1.y === p2.y ? 'L' + p2.x + ' ' + p2.y : curve(p1, p2));
    if (e.w) {
      var h0 = e.w[0] / 2, h1 = e.w[1] / 2;
      var t1 = { x: p1.x, y: p1.y - h0 }, t2 = { x: p2.x, y: p2.y - h1 }, b1 = { x: p1.x, y: p1.y + h0 }, b2 = { x: p2.x, y: p2.y + h1 };
      ed.path.setAttribute('d', 'M' + t1.x + ' ' + t1.y + curve(t1, t2) + 'L' + b2.x + ' ' + b2.y + curve(b2, b1) + 'Z');
    } else ed.path.setAttribute('d', centre);
    if (ed.flow) ed.flow.setAttribute('d', centre);
  });

  function visible(d) { return !d.variant || variant === 'both' || d.variant === variant; }
  function bounds() {
    var x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    frames.concat(items).forEach(function (d) {
      if (!visible(d)) return;
      x0 = Math.min(x0, d.x); y0 = Math.min(y0, d.y); x1 = Math.max(x1, d.x + d.w); y1 = Math.max(y1, d.y + d.h);
    });
    return isFinite(x0) ? { x: x0, y: y0, w: x1 - x0, h: y1 - y0 } : { x: 0, y: 0, w: 1, h: 1 };
  }
  function applyVariant() {
    frames.concat(items).forEach(function (d) { if (d.el) d.el.style.display = visible(d) ? '' : 'none'; });
    edges.forEach(function (ed) { ed.el.style.display = !ed.variant || variant === 'both' || ed.variant === variant ? '' : 'none'; });
    document.querySelectorAll('[data-variant]').forEach(function (b) { b.setAttribute('aria-pressed', String(b.getAttribute('data-variant') === variant)); });
    root.setAttribute('data-variant', variant);
  }
  var ext = { w: 0, h: 0 };
  frames.concat(items).forEach(function (d) { ext.w = Math.max(ext.w, d.x + d.w); ext.h = Math.max(ext.h, d.y + d.h); });
  svg.setAttribute('width', ext.w);
  svg.setAttribute('height', ext.h);
  hooks.extent = function () { return { w: ext.w, h: ext.h }; };
  hooks.bounds = bounds;
  // On a narrow screen the whole picture is a speck: start at the top left of what is shown, `start_narrow` wide and high.
  function startView() {
    var sn = NODES.start_narrow;
    if (!sn || box.w >= 600) return fitAll();
    var b = bounds();
    var v = fitFree(b.x, b.y, sn.w, sn.h, 12);
    return { x: v.x, y: topRoom() + 12 - b.y * v.z, z: v.z };
  }
  hooks.first = startView;
  hooks.showsNodes = function (v) {
    var b = bounds();
    return M.inView(v, b.x, b.y, b.w, b.h, box.w, box.h, 0);
  };

  // The level of detail: by the zoom, the same for every node. The zoom is the page's; this only sets a class.
  // A level holds until the zoom has left it by 6 %, so a view resting on a threshold does not flicker.
  var level = 0;
  function levelOf(z) { return z >= LEVELS[1] ? 2 : z >= LEVELS[0] ? 1 : 0; }
  function levelAt(z) {
    var lv = levelOf(z);
    if (lv < level && levelOf(z * 1.06) >= level) return level;
    return lv;
  }
  function setLevel(d, lv) {
    lv = Math.min(lv, d.max);
    if (lv === d.lv) return;
    d.el.classList.remove('lv-' + d.lv);
    d.el.classList.add('lv-' + lv);
    d.lv = lv;
  }
  hooks.lod = function (x, y, z, W, H) {
    var lv = levelAt(z);
    if (lv !== level) { level = lv; root.setAttribute('data-level', String(lv)); }
    for (var i = 0; i < items.length; i++) if (visible(items[i])) setLevel(items[i], lv);
  };

  // Zooming to a node: it fills the window, and never shows less than its level 1.
  function viewOf(d, z) {
    var pad = box.w < 600 ? 12 : 24, t = topRoom();
    // Fills the window (the page's fitView stops at 100 %, which would never reach level 2), never below level 1.
    var fit = Math.min(M.MAX_ZOOM, (box.w - 2 * pad) / d.w, (box.h - t - 2 * pad) / d.h);
    z = z || Math.max(fit, LEVELS[0] * 1.08);
    // A card wider than the window starts at its left edge, where it begins to read.
    var x = d.w * z > box.w - 2 * pad ? pad - d.x * z : (box.w - d.w * z) / 2 - d.x * z;
    var y = d.h * z > box.h - t - 2 * pad ? t + pad - d.y * z : t + (box.h - t - d.h * z) / 2 - d.y * z;
    return { x: x, y: y, z: z };
  }
  // A longer, softer move than the page's 200 ms, by how far the zoom travels.
  function glideTo(v) {
    if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return setView(v);
    var far = Math.abs(Math.log(v.z / view.z));
    animateTo(v, Math.round(Math.min(620, 260 + far * 170)));
  }
  var opened = null;
  function openNode(id, instant) {
    var d = byId[id];
    if (!d || d.kind !== 'node') return false;
    if (!visible(d)) { setVariant('both', true); }
    try { history.replaceState(null, '', '#node-' + id); } catch (e) {}
    if (opened) opened.el.classList.remove('hit');
    opened = d;
    d.el.classList.add('hit');
    var v = viewOf(d);
    if (instant) setView(v); else glideTo(v);
    return true;
  }
  hooks.go = function (hash, instant) {
    var m = /^#(?:node-)?([A-Za-z0-9][A-Za-z0-9_.-]*)$/.exec(hash);
    return !!m && openNode(m[1], instant);
  };
  function setVariant(v, quiet) {
    variant = v;
    save(VAR_KEY, v);
    applyVariant();
    if (!quiet) glideTo(startView());
  }
  document.querySelectorAll('[data-variant]').forEach(function (b) {
    b.addEventListener('click', function () { setVariant(b.getAttribute('data-variant')); });
  });
  // Links: #id opens that node; a click on a node opens it, and a click on the open one goes to its depth.
  // A drag never reaches here (the page's click guard).
  world.addEventListener('click', function (e) {
    var a = e.target.closest('a[data-node-link]');
    if (a) { e.preventDefault(); openNode(a.getAttribute('data-node-link')); return; }
    if (e.target.closest('a')) return;
    var n = e.target.closest('.node');
    if (!n || window.getSelection().toString()) return;
    var d = byId[n.getAttribute('data-node')];
    if (d !== opened || levelOf(view.z) < 1) openNode(d.id);
    else if (levelOf(view.z) < 2) glideTo(M.zoomAt(view, e.clientX - box.left, e.clientY - box.top, Math.min(M.MAX_ZOOM, LEVELS[1] * 1.12)));
  });
  world.addEventListener('keydown', function (e) {
    var n = e.target.closest && e.target.closest('.node');
    if (n && e.target === n && (e.key === 'Enter')) { e.preventDefault(); openNode(n.getAttribute('data-node')); }
  });

  // Start: the saved view when it still shows the picture, else all of what the variant shows.
  applyVariant();
  relayout();
  if (!go(location.hash, true)) {
    var sv = null;
    try { sv = JSON.parse(load(VIEW_KEY) || 'null'); } catch (e) {}
    if (sv && isFinite(sv.x) && isFinite(sv.y) && sv.z > 0 && hooks.showsNodes(sv)) setView(sv); else setView(startView());
  }

  // For the checks: what level each node shows and where it is.
  window.canvasNodes = {
    variant: function () { return variant; },
    levels: function () { return LEVELS.slice(); },
    level: function () { return level; },
    nodes: function () { return items.filter(visible).map(function (d) { return { id: d.id, level: d.lv, w: d.w, h: d.h, pill: d.pill }; }); },
    open: function (id) { return openNode(id, true); },
    // The view with node `id` centred at zoom z (for the checks); `corner` puts its top left in view instead.
    at: function (id, z, corner) {
      var d = byId[id], t = topRoom();
      level = levelOf(z);
      setView(corner ? { x: 24 - d.x * z, y: t + 24 - d.y * z, z: z } : { x: (box.w - d.w * z) / 2 - d.x * z, y: t + (box.h - t - d.h * z) / 2 - d.y * z, z: z });
    },
    setVariant: function (v) { setVariant(v, true); setView(startView()); }
  };
})();
