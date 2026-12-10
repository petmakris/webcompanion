// Depth mode: a topic with layers, read by zooming (canvas.py, "depth"; skills/canvas/references/depth-contract.md).
// An outline of nodes is laid out as frames inside frames (canvas-depth-math.js). The same pan and zoom as the
// screenshots moves one camera; every frame in view is one flat element drawn at its own screen position and scale,
// so a zoom of tens of thousands never puts a large number into CSS. What a frame shows follows the scale it has
// on screen: a silhouette, its title, its summary, then its proof (code, a quote, a table, a figure ...).
// A parent page (the talk stage) steers the camera with messages; see the end of this file.
// Runs before canvas-nodes.js in the page's closure; it adds to `hooks` and starts the view itself.
var DEPTH = DATA.depth;
if (DEPTH) (function () {
  var DM = DepthMath, K = DM.K;
  var embedded = window.parent !== window;
  persist = !embedded;
  var reduced = !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
  var VKEY = VIEW_KEY;
  world.style.display = 'none';
  var host = el('div', 'depth');
  host.id = 'depth';
  canvas.insertBefore(host, layer);

  var lay = null, byEl = {}, drawn = [], stamp = 0, curView = { x: 0, y: 0, z: 1 }, readingId = null;
  var TONE_WORD = { real: 'Real', withdrawn: 'Withdrawn', ok: 'OK', ready: 'Ready', open: 'Open', neutral: '' };
  var TONE_ST = { real: 'bad', withdrawn: 'idle', ok: 'ok', ready: 'ready', open: 'warn', neutral: 'none' };
  var TONE_GLYPH_OF = { real: 'block', withdrawn: 'dot', ok: 'check', ready: 'dot', open: 'open', neutral: 'dot' };

  function isPortrait() { return box.w < 600 || box.w / Math.max(1, box.h) < 0.8; }
  // The layout class: portrait, or the frame width the window's shape asks for. A resize that keeps it keeps the layout.
  function layoutKey() { if (DEPTH.format === 2) return 'v2'; return isPortrait() ? 'p' : String(DM.frameWidth(box.w / Math.max(1, box.h - topRoom()))); }
  function centreY() { var t = topRoom(); return t + (box.h - t) / 2; }
  function vp() { return { W: box.w, H: box.h, top: topRoom(), pad: box.w < 600 ? 12 : 24 }; }
  function titleOf(n) { return n.node.name || n.node.title; }
  function toneOf(n) { var d = n.node; if (lay && lay.v2) { var st = d.state || (d.rollup && d.rollup.state); return { ok: 'ok', ready: 'ready', warn: 'open', bad: 'real', idle: 'withdrawn' }[st] || 'neutral'; } return n.leaf ? (d.tone || 'neutral') : (d.rollup ? d.rollup.tone : 'neutral'); }

  // ── One element per frame, made when it first comes into view ──
  function refsHtml(d) {
    if (!(d.refs || []).length) return '';
    return '<div class="dn-refs"><span class="dn-refs-k">Depends on</span>' + d.refs.map(function (r) {
      var t = lay.byId[r];
      return t ? '<a class="n-chip dn-ref" href="#' + esc(r) + '" data-go="' + esc(r) + '">' + glyph('link', 'c-g') + '<span class="c-label">' + esc(t.node.title) + '</span></a>' : '';
    }).join('') + '</div>';
  }
  function blockHtml(b) {
    var h = '';
    switch (b.kind) {
      case 'text': h = '<p class="b-text">' + esc(b.text) + '</p>'; break;
      case 'bullets': h = '<ul class="b-bul">' + b.items.map(function (i) { return '<li>' + esc(i) + '</li>'; }).join('') + '</ul>'; break;
      case 'code': h = '<div class="b-code">' + codeHtml(b) + '</div>'; break;
      case 'chips': h = '<div class="n-chips b-chips">' + b.items.map(chipHtml).join('') + '</div>'; break;
      case 'status': h = '<div class="b-status">' + statusHtml({ status: b.rows, status_title: 'Status' }) + '</div>'; break;
      case 'table':
        h = '<table class="b-table"><thead><tr>' + b.cols.map(function (c) { return '<th>' + esc(c) + '</th>'; }).join('') + '</tr></thead><tbody>' +
          b.rows.map(function (r) {
            return '<tr>' + r.map(function (c) {
              if (typeof c === 'string') return '<td>' + esc(c) + '</td>';
              return '<td>' + (c.to ? '<a class="b-go" href="#' + esc(c.to) + '" data-go="' + esc(c.to) + '">' + esc(c.t) + '</a>' : esc(c.t)) + '</td>';
            }).join('') + '</tr>';
          }).join('') + '</tbody></table>';
        break;
      case 'figure':
        h = '<div class="b-fig"><span class="b-fig-v' + (/^\d/.test(b.value) ? '' : ' words') + '">' + esc(b.value) + '</span>' +
          (b.unit ? '<span class="b-fig-u">' + esc(b.unit) + '</span>' : '') + (b.line ? '<p class="b-fig-l">' + esc(b.line) + '</p>' : '') + '</div>';
        break;
      case 'quote':
        h = '<blockquote class="b-quote"><p>' + esc(b.text) + '</p><footer><b>' + esc(b.who) + '</b><span>' + esc(b.date) + '</span>' +
          link(b.href, glyph('ext', 'c-ext') + 'Source', 'b-src-link') + '</footer></blockquote>';
        break;
      case 'svg': h = '<div class="b-svg" role="img" aria-label="' + esc(b.alt) + '">' + b.svg + '</div>'; break;
    }
    return '<div class="blk">' + h + (b.src ? '<p class="b-src"><span>Source</span> ' + esc(b.src) + '</p>' : '') + '</div>';
  }
  function regionHtml(n) { return (n.node.body || []).map(blockHtml).join('') + refsHtml(n.node); }

  function ensure(n) {
    var e = byEl[n.id];
    if (e) return e;
    if (lay.v2) {
      var sn = SCENE.make(n);
      sn.id = 'node-' + n.id;
      sn.tabIndex = 0;
      sn.setAttribute('role', 'group');
      sn.setAttribute('data-id', n.id);
      if (n.parent) sn.setAttribute('data-parent', n.parent.id);
      if (n.node.opens) sn.setAttribute('data-opens', n.node.opens);
      sn.style.zIndex = String(n.depth + 1);
      host.appendChild(sn);
      e = byEl[n.id] = { n: n, el: sn, region: null, tier: 'sil', built: false, x: NaN, y: NaN, s: NaN, shown: false, stamp: 0 };
      sizeEl(e);
      return e;
    }
    var d = n.node, tone = toneOf(n), st = TONE_ST[tone];
    var count = n.leaf ? (d.body || []).length : n.children.length;
    var pips = n.leaf ? '' : '<div class="dn-pips" aria-hidden="true">' + n.children.map(function (c) { var t = toneOf(c); return '<i class="t-' + t + (TONE_ST[t] !== 'none' ? ' st-' + TONE_ST[t] : '') + '"></i>'; }).join('') + '</div>';
    var outline = n.leaf ? '' : '<ul class="dn-outline" aria-hidden="true">' + n.children.map(function (c) {
      var t = toneOf(c); return '<li class="t-' + t + (TONE_ST[t] !== 'none' ? ' st-' + TONE_ST[t] : '') + '"><i></i><span>' + esc(c.node.title) + '</span></li>';
    }).join('') + '</ul>';
    var kick = glyph(d.glyph || (n.leaf ? TONE_GLYPH_OF[tone] : 'dot'), 'dn-g') ;
    var openN = d.rollup ? d.rollup.open : 0;
    var word = n.leaf ? TONE_WORD[tone] : (openN ? openN + ' open' : TONE_WORD[tone]);
    var node = el('section', 'dn ' + (n.leaf ? 'leaf' : 'group') + ' d' + (n.depth % 2) + ' t-' + tone + (st !== 'none' ? ' st-' + st : ''),
      '<i class="dn-bar"></i><header class="dn-head"><div class="dn-kick"><span class="dn-gl">' + kick + '</span>' +
      (word ? '<span class="dn-tone">' + esc(word) + '</span>' : '') +
      (count ? '<span class="dn-badge" title="' + (n.leaf ? count + (count === 1 ? ' block of proof' : ' blocks of proof') : count + ' parts inside') + '">' + count + ' <i aria-hidden="true">▸</i></span>' : '') +
      '</div><h3 class="dn-title">' + esc(d.title) + '</h3><p class="dn-sum">' + esc(d.summary) + '</p>' + outline + '</header>' +
      '<div class="dn-region ' + (n.leaf ? 'dn-body' : 'dn-band') + '"></div>' + pips);
    node.id = 'node-' + n.id;
    node.tabIndex = 0;
    node.setAttribute('role', 'group');
    node.setAttribute('aria-label', d.title + (word ? ', ' + word : ''));
    node.setAttribute('data-id', n.id);
    node.setAttribute('data-tier', 'sil');
    node.style.zIndex = String(n.depth + 1);
    host.appendChild(node);
    e = byEl[n.id] = { n: n, el: node, region: node.querySelector('.dn-region'), bt: 1, bs: 1, bk: 1, ol: 0, fade: 1, tier: 'sil', built: false, x: NaN, y: NaN, s: NaN, shown: false, stamp: 0 };
    sizeEl(e);
    return e;
  }
  function sizeEl(e) {
    e.el.style.width = lay.W + 'px';
    e.el.style.height = e.n.H + 'px';
    if (e.region && !e.n.leaf) e.region.style.top = e.n.headH + 'px';
    e.x = e.y = e.s = NaN;
  }

  // ── The draw, once per frame: where each frame is and what it shows ──
  var restTimer = 0, lastLabel = '', lastCrumb = '';
  function draw(x, y, z, W, H) {
    if (!lay) return;
    curView = { x: x, y: y, z: z };
    var list = DM.cull(lay, curView, W, H, centreY(), { top: 0 });
    stamp++;
    var i, e, it;
    for (i = 0; i < list.length; i++) {
      it = list[i];
      e = ensure(it.n);
      e.stamp = stamp;
      if (lay.v2) {
        SCENE.apply(e, it);
        if (!it.face) { if (e.shown) { e.el.classList.remove('on', 'anim'); e.shown = false; e.anim = false; } continue; }
        if (!e.shown) { e.el.classList.add('on'); e.shown = true; }
        if (!(Math.abs(it.x - e.x) <= 0.01 && Math.abs(it.y - e.y) <= 0.01 && Math.abs(it.s - e.s) <= e.s * 1e-6)) {
          e.el.style.transform = 'translate3d(' + it.x.toFixed(2) + 'px,' + it.y.toFixed(2) + 'px,0) scale(' + it.s.toPrecision(7) + ')';
          e.x = it.x; e.y = it.y; e.s = it.s;
        }
        e.tier = it.fa;
        continue;
      }
      var tier = it.face ? it.tier : 2;
      if (tier !== e.tier) { e.el.setAttribute('data-tier', String(tier)); e.tier = tier; }
      // A card's type boost (kept to steps of 2 %, so a slow zoom does not rewrite it every frame).
      var bt = Math.round(it.bt * 50) / 50, bs = Math.round(it.bs * 50) / 50;
      if (bt !== e.bt) { e.el.style.setProperty('--bt', bt); e.bt = bt; }
      if (bs !== e.bs) { e.el.style.setProperty('--bs', bs); e.bs = bs; }
      var ol = it.ol ? 1 : 0;
      if (ol !== e.ol) { if (ol) e.el.setAttribute('data-ol', ''); else e.el.removeAttribute('data-ol'); e.ol = ol; }
      // An open frame that has grown past the window gives way: its own words fade as its children fill the view.
      var fade = it.face && tier === 2 && !e.n.leaf ? Math.round(Math.max(0, Math.min(1, (K.FADE_END - it.s) / (K.FADE_END - K.FADE_START))) * 20) / 20 : 1;
      if (fade !== e.fade) { e.el.style.setProperty('--fade', fade); e.fade = fade; }
      var bk = Math.round((it.bk || 1) * 50) / 50;
      if (bk !== e.bk) { e.el.style.setProperty('--bk', bk); e.bk = bk; }
      if (it.face && tier === 2 && !e.built) { e.region.innerHTML = regionHtml(it.n); e.built = true; }
      if (!it.face) { if (e.shown) { e.el.classList.remove('on'); e.shown = false; } continue; }
      if (!e.shown) { e.el.classList.add('on'); e.shown = true; }
      if (!(Math.abs(it.x - e.x) <= 0.01 && Math.abs(it.y - e.y) <= 0.01 && Math.abs(it.s - e.s) <= e.s * 1e-6)) {
        e.el.style.transform = 'translate3d(' + it.x.toFixed(2) + 'px,' + it.y.toFixed(2) + 'px,0) scale(' + it.s.toPrecision(7) + ')';
        e.x = it.x; e.y = it.y; e.s = it.s;
      }
    }
    for (i = 0; i < drawn.length; i++) {
      e = drawn[i];
      // A frame that leaves the view stops its dots with it: nothing off screen keeps an animation.
      if (e.stamp !== stamp && e.shown) { e.el.classList.remove('on', 'anim'); e.shown = false; e.anim = false; e.n.tier = -2; }
    }
    drawn = list.map(function (it) { return byEl[it.n.id]; });
    if (!host.classList.contains('moving')) host.classList.add('moving');
    clearTimeout(restTimer);
    restTimer = setTimeout(function () { host.classList.remove('moving'); }, 180);
    var r = DM.readingAt(lay, curView, W, H, centreY());
    var rid = r ? r.id : null;
    if (rid !== readingId) { readingId = rid; crumbs(r); }
    var label = r ? 'Layer ' + (r.depth + 1) + ' of ' + (lay.maxDepth + 1) : 'Overview';
    if (lay.v2) label = label.replace('Layer', 'Level');
    if (label !== lastLabel) { lastLabel = label; }
    zoomLabel.textContent = label;
  }
  hooks.lod = draw;

  // ── The breadcrumb: the path from the root to what is being read ──
  var crumbEl = document.getElementById('crumbs');
  function crumbs(r) {
    if (!crumbEl) return;
    var path = [];
    for (var n = r || lay.root; n; n = n.parent) path.unshift(n);
    var html = path.map(function (n, i) {
      var last = i === path.length - 1;
      return (i ? '<span class="crumb-sep" aria-hidden="true">›</span>' : '') +
        '<button type="button" class="crumb' + (last ? ' here' : '') + '" data-go="' + esc(n.id) + '"' + (last ? ' aria-current="true"' : '') + ' title="' + esc(titleOf(n)) + '">' + (lay.v2 && n.node.icon && DEPTH.icons && DEPTH.icons[n.node.icon] ? '<img class="crumb-ico" alt="" src="' + esc(DEPTH.icons[n.node.icon]) + '">' : '') + esc(titleOf(n)) + '</button>';
    }).join('');
    if (html !== lastCrumb) { crumbEl.innerHTML = html; lastCrumb = html; crumbEl.scrollLeft = crumbEl.scrollWidth; }
  }

  // ── The camera ──
  function range() { return DM.range(lay, vp()); }
  hooks.range = function () { return lay ? range() : { min: M.MIN_ZOOM, max: M.MAX_ZOOM }; };
  hooks.extent = function () { return { w: lay ? lay.W : 1, h: lay ? lay.rootH : 1 }; };
  hooks.bounds = function () { return { x: 0, y: 0, w: lay.W, h: lay.rootH }; };
  hooks.showsNodes = function (v) { return M.inView(v, 0, 0, lay.W, lay.rootH, box.w, box.h, 0); };
  hooks.path = function (from, to) {
    var W = box.w, cy = centreY();
    var f = DM.flight(DM.camOf(from, W, cy), DM.camOf(to, W, cy), W);
    return { duration: reduced ? 0 : f.duration, at: function (k) { return DM.viewOfCam(f.at(k), W, cy); } };
  };
  function startView() {
    var s = DEPTH.start;
    if (s && lay.byId[s] && s !== lay.root.id) return clampView(DM.viewFor(lay, [s], 'read', vp()));
    // The whole outline when it reads; when it would be a speck (a phone, a long outline) the root's top, readable.
    var fit = DM.viewFor(lay, [lay.root.id], 'fit', vp());
    return clampView(lay.root.S * fit.z >= K.TIER1 * 1.12 ? fit : DM.viewFor(lay, [lay.root.id], 'start', vp()));
  }
  hooks.first = startView;
  function clampView(v) {
    var r = range(), z = Math.min(r.max, Math.max(r.min, v.z));
    if (z === v.z) return v;
    var cx = (box.w / 2 - v.x) / v.z, cy = (centreY() - v.y) / v.z;
    return { x: box.w / 2 - cx * z, y: centreY() - cy * z, z: z };
  }

  var programmed = false, seq = 0, listeners = { arrived: [], user: [], ready: [] };
  function emit(ev, arg) { listeners[ev].forEach(function (fn) { try { fn(arg); } catch (e) {} }); }
  function resolveIds(target) {
    var ids = target === 'out' ? ['out'] : Array.isArray(target) ? target : [target];
    return ids.map(function (id) {
      if (id === 'all') return lay.root.id;
      var a = lay.byId[id];
      return a && a.node.opens && lay.byId[a.node.opens] ? a.node.opens : id;   // an alias takes you to the part it stands for
    });
  }
  // go(target, { framing, animate }) -> Promise: true on arrival, false for an id the page does not have; rejects when
  // a hand (or another go) takes the camera before it lands.
  function go(target, opts) {
    opts = opts || {};
    var ids = resolveIds(target), framing = opts.framing;
    if (ids[0] === 'out') {
      var r = lay.byId[readingId];
      ids = [r && r.parent ? r.parent.id : lay.root.id];
      framing = framing || 'read';
    }
    var missing = ids.filter(function (id) { return !lay.byId[id]; });
    if (missing.length || !ids.length) { post({ type: 'depth:missing', seq: opts.seq, id: missing[0] }); return Promise.resolve(false); }
    var v = clampView(DM.viewFor(lay, ids, framing || (ids.length > 1 ? 'fit' : 'read'), vp()));
    programmed = true;
    // The part on the way to the target keeps its frame open, though a neighbour's card may lie under the view's centre there.
    if (ids.length === 1) { lay.lastOpen = lay.lastOpen || {}; for (var an = lay.byId[ids[0]]; an && an.parent; an = an.parent) lay.lastOpen[an.parent.id] = an.id; }
    if (!embedded && ids.length === 1) { try { history.replaceState(null, '', '#node-' + ids[0]); } catch (e) {} }
    return new Promise(function (resolve, reject) {
      function arrive(ok) {
        if (!ok) { reject(new Error('cancelled')); return; }
        mark(ids);
        emit('arrived', { nodes: ids });
        resolve(true);
      }
      if (opts.animate === false) { stopAnim(false); setView(v); arrive(true); }
      else animateTo(v, opts.ms, arrive);
    });
  }
  var markTimer = 0;
  function mark(ids) {
    host.querySelectorAll('.dn.hit').forEach(function (e) { e.classList.remove('hit'); });
    clearTimeout(markTimer);
    var e = byEl[ids[0]];
    if (ids.length === 1 && e) { e.el.classList.add('hit'); markTimer = setTimeout(function () { e.el.classList.remove('hit'); }, 1600); }
  }
  function readLayer() { return go(readingId || lay.root.id, { framing: 'read' }).catch(function () {}); }

  hooks.go = function (hash, instant) {
    var m = /^#(?:node-)?([A-Za-z0-9][A-Za-z0-9_.-]*)$/.exec(hash);
    if (!m || !lay || !lay.byId[m[1]]) return false;
    go(m[1], { animate: !instant }).catch(function () {});
    return true;
  };

  // ── What a hand does ──
  function userInput() {
    if (!programmed) return;
    programmed = false;
    post({ type: 'depth:user' });
    emit('user');
  }
  hooks.user = userInput;
  host.addEventListener('click', function (e) {
    var a = e.target.closest('a[data-go], a[data-node-link], .sc-port[data-go]');
    if (a) { e.preventDefault(); userInput(); go(a.getAttribute('data-go') || a.getAttribute('data-node-link')).catch(function () {}); return; }
    if (e.target.closest('a') || window.getSelection().toString()) return;
    var n = e.target.closest('.dn');
    if (!n) return;
    userInput();
    go(n.getAttribute('data-opens') || n.getAttribute('data-id')).catch(function () {});
  });
  host.addEventListener('keydown', function (e) {
    var n = e.target.closest && e.target.closest('.dn');
    if (n && e.target === n && e.key === 'Enter') { e.preventDefault(); userInput(); go(n.getAttribute('data-id')).catch(function () {}); }
  });
  host.addEventListener('mouseover', function (e) { if (lay && lay.v2) { var p = e.target.closest && e.target.closest('.dn.v2'); SCENE.hot(host, p ? p.getAttribute('data-id') : null, !!p); } });
  host.addEventListener('mouseleave', function () { if (lay && lay.v2) SCENE.hot(host, null, false); });
  host.addEventListener('focusin', function () { canvas.scrollLeft = 0; canvas.scrollTop = 0; });
  document.addEventListener('click', function (e) {
    var c = e.target.closest && e.target.closest('.crumb');
    if (c) { userInput(); go(c.getAttribute('data-go')).catch(function () {}); return; }
    if (e.target.closest && e.target.closest('[data-depth="out"]')) { e.stopPropagation(); userInput(); go('out').catch(function () {}); return; }
    if (e.target.closest && e.target.closest('[data-zoom="actual"]')) { e.stopPropagation(); userInput(); readLayer(); return; }
    if (e.target.closest && e.target.closest('[data-zoom]')) userInput();
  }, true);
  document.addEventListener('keydown', function (e) {
    var t = e.target;
    if (t && (t.tagName === 'TEXTAREA' || t.tagName === 'INPUT' || t.isContentEditable)) return;
    if (e.key === 'Shift' || e.key === 'Control' || e.key === 'Meta' || e.key === 'Alt') return;
    userInput();
    if (e.shiftKey && e.code === 'Digit0') { e.stopPropagation(); e.preventDefault(); readLayer(); }
    else if ((e.key === 'u' || e.key === 'U') && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); go('out').catch(function () {}); }
  }, true);

  // ── The parent page (the talk stage) ──
  function post(msg) {
    if (!embedded) return;
    try { window.parent.postMessage(msg, location.origin); } catch (e) {}
  }
  function index() {
    return lay.nodes.filter(function (n) { return !(lay.v2 && n.node.opens); }).map(function (n) { return { id: n.id, parent: n.parent ? n.parent.id : null, title: titleOf(n) }; });
  }
  if (embedded) {
    var newest = 0;
    window.addEventListener('message', function (e) {
      if (e.source !== window.parent || e.origin !== location.origin) return;
      var m = e.data;
      if (!m || m.type !== 'depth:camera' || !Array.isArray(m.nodes) || !m.nodes.length) return;
      var my = newest = m.seq == null ? newest + 1 : m.seq;
      go(m.nodes, { framing: m.framing, animate: m.animate !== false, seq: my }).then(function (ok) {
        if (ok && my === newest) post({ type: 'depth:arrived', seq: my, nodes: m.nodes });
      }).catch(function () {});
    });
  }

  // ── Start ──
  var laidAs = '';
  function build() {
    lay = DM.layoutOutline(DEPTH.root, { portrait: isPortrait(), vw: box.w, vh: box.h - topRoom() });
    if (lay.v2) SCENE.init({ host: host, icons: DEPTH.icons || {}, states: DEPTH.states || {}, blockHtml: blockHtml });
    laidAs = layoutKey();
    VIEW_KEY = VKEY + ':' + laidAs;
  }
  build();
  relayout();
  if (!embedded && !hooks.go(location.hash, true)) {
    var sv = null;
    try { sv = JSON.parse(load(VIEW_KEY) || 'null'); } catch (e) {}
    if (sv && isFinite(sv.x) && isFinite(sv.y) && sv.z > 0 && hooks.showsNodes(sv) && sv.z <= range().max) setView(sv); else setView(startView());
  } else if (embedded) {
    setView(startView());
    if (location.hash) hooks.go(location.hash, true);
  }
  post({ type: 'depth:ready', nodes: index() });

  // A turned phone, or a window made narrow, may change the layout class: the outline is laid out again and the camera
  // goes back to what it was reading.
  window.addEventListener('resize', function () {
    if (layoutKey() === laidAs) return;
    var keep = readingId;
    Object.keys(byEl).forEach(function (id) { byEl[id].built = false; byEl[id].region.innerHTML = ''; });
    build();
    relayout();
    Object.keys(byEl).forEach(function (id) { var e = byEl[id]; if (lay.byId[id]) { e.n = lay.byId[id]; sizeEl(e); } });
    readingId = null;
    setView(keep && lay.byId[keep] ? clampView(DM.viewFor(lay, [keep], keep === lay.root.id ? 'fit' : 'read', vp())) : startView());
    post({ type: 'depth:ready', nodes: index() });
  });

  // For the page's own checks and for the stage: what is where, read-only.
  window.canvasDepth = {
    view: function () { var c = DM.camOf(curView, box.w, centreY()); return { cx: c.cx, cy: c.cy, Z: curView.z, x: curView.x, y: curView.y, z: curView.z }; },
    nodes: function () {
      return lay.nodes.map(function (n) { return { id: n.id, parent: n.parent ? n.parent.id : null, title: titleOf(n), depth: n.depth, tone: toneOf(n), leaf: n.leaf, alias: !!n.node.opens }; });
    },
    reading: function () { return readingId; },
    focus: function () { var p = [], r = lay.byId[readingId]; for (; r; r = r.parent) p.unshift(r.id); return p; },
    go: go,
    out: function () { return go('out'); },
    on: function (ev, fn) { if (listeners[ev]) listeners[ev].push(fn); },
    // The frames drawn now: id, tier and screen box (for the browser check).
    drawn: function () {
      return drawn.filter(function (e) { return e.shown; }).map(function (e) {
        return { id: e.n.id, tier: e.tier, s: e.s, x: e.x, y: e.y, w: lay.W * e.s, h: e.n.H * e.s, face: e.fa };
      });
    },
    layout: function () { return { W: lay.W, rootH: lay.rootH, portrait: lay.portrait, maxDepth: lay.maxDepth, minS: lay.minS, range: range(), v2: !!lay.v2 }; },
    // Format 2: a container's scene as the page holds it, for the browser check.
    scene: function (id) {
      var n = lay.byId[id], sc = n && n.node.scene;
      if (!sc) return null;
      return { kind: sc.kind, parts: n.children.map(function (c) { return { id: c.id, shape: c.shape, leaf: c.leaf, alias: !!c.node.opens }; }),
        links: (sc.links || []).map(function (l) { return { from: l.from, to: l.to, kind: l.kind || 'ribbon' }; }), rail: ((sc.rail && sc.rail.members) || []).slice(),
        railLinks: (sc.lay.links || []).filter(function (l) { return l.kind === 'rail'; }).length };
    },
    node: function (id) { var n = lay.byId[id]; return n && { id: n.id, S: n.S, ox: n.ox, oy: n.oy, H: n.H, openS: n.openS, k: n.k, cols: n.cols }; }
  };
})();
