// Depth mode, format 2: what one frame of a SCENE looks like. A frame is a card (a picture, a name, a pill, one line)
// that opens into its own scene (columns, ribbons, beads, a rail) or, for a leaf, into its plate. Nothing is laid out
// here: scene_layout.py baked every box and every curve (`node.lay`, `scene.lay`); this file only draws them, in the
// frame's own 1600 x 1000 units, so the page's translate and scale carry it. Runs before canvas-depth.js in the closure
// (canvas.py CLOSURE); canvas-depth.js hands it the host, the icons and the block builder with init().
var SCENE = (function () {
  var ctx = null;
  var WORD = { ok: 'Live', ready: 'Built, not run', warn: 'Blocked', bad: 'Missing', idle: 'Not live' };
  var LOW = { ok: 'live', ready: 'built', warn: 'blocked', bad: 'missing', idle: 'not live' };
  var KIND_WORD = { ribbon: 'carries something', call: 'asks or reads', trigger: 'starts something', rail: 'stands on' };

  function init(c) { ctx = c; }
  function words() { return ctx.states || {}; }
  function wordOf(s) { return (words()[s] && words()[s].word) || WORD[s] || s; }
  function stateOf(n) { var d = n.node; return d.state || (d.rollup && d.rollup.state) || 'none'; }
  function pillOf(n) {
    var d = n.node;
    if (d.pill) return d.pill;
    if (d.state) return wordOf(d.state);
    var r = d.rollup;
    var w = r && r.state && words()[r.state] && words()[r.state].word;
    return r && r.state && r.n ? r.n + ' ' + (w ? w.toLowerCase() : LOW[r.state] || r.state) : '';
  }
  function img(key, cls) {
    var src = key && ctx.icons[key];
    return src ? '<img class="' + (cls || 'ico') + '" src="' + esc(src) + '" alt="" draggable="false">' : '';
  }

  // ── The card: the face a part has in its parent's scene ──
  function peekHtml(n) {
    var d = n.node, pk = d.peek || [];
    if (!pk.length) return '';
    if (n.shape === 'hero') {
      return '<div class="peekgrid" aria-hidden="true">' + pk.slice(0, 10).map(function (p) {
        return '<span class="pk">' + img(p.icon, 'pi') + '<i class="st-' + (p.state || 'none') + '"></i></span>';
      }).join('') + '</div>';
    }
    // A standing card shows the first pictures of what is inside it, beside its own; a lying card and a medallion show the stack edge only (CSS).
    if (!n.poster) return '';
    return '<span class="peek" aria-hidden="true">' + pk.slice(0, 4).map(function (p) { return img(p.icon, 'pi'); }).join('') + '</span>';
  }
  // An identifier may break after its own joints (_ - /), never in the middle of a word while one of those is left; a dot is no joint (".db" alone on a line reads as nothing).
  function nameHtml(name) { return esc(name).replace(/([_\/-])(?=[^\s])/g, '$1<wbr>'); }
  function cardHtml(n) {
    var d = n.node, s = stateOf(n), shape = n.shape;
    var pill = shape === 'tile' && !d.pill ? '' : pillOf(n);      // a tile says its state by its colour; it carries a pill only when one is written on it
    var ico = img(d.icon) || (d.n != null ? '<span class="ord">' + esc(d.n) + '</span>' : '');
    var hero = shape === 'hero' && (d.peek || []).length;
    var h = '<i class="v2-strip"></i>';
    h += '<span class="disc">' + (hero ? '' : ico) + '</span>';
    if (hero) h += peekHtml(n);
    h += '<span class="tx"><b class="dn-name">' + nameHtml(d.name) + '</b>' +
      (pill ? '<span class="dn-pill' + (d.state || (d.rollup && d.rollup.n) ? '' : ' fact') + '">' + esc(pill) + '</span>' : '') +
      (d.line ? '<span class="dn-line">' + esc(d.line) + '</span>' : '') + '</span>';
    if (d.badge) h += '<span class="badge">' + esc(d.badge) + '</span>';
    if (!hero) h += peekHtml(n);
    if (d.opens) h += '<span class="alias" title="opens ' + esc(d.opens) + '">' + glyph('ext', 'al') + '</span>';
    h += '<i class="dotface"></i>';
    return '<div class="v2-card">' + h + '</div>';
  }

  // ── The frame: the scene (or the plate) the card opens into ──
  function nums(path) { return (path.match(/-?\d+(?:\.\d+)?/g) || []).map(Number); }
  function linkSvg(n, L, uid) {
    var defs = '', body = '', i;
    for (i = 0; i < L.links.length; i++) {
      var l = L.links[i], k = l.kind;
      if (k === 'ribbon') {
        var v = nums(l.c), x0 = v[0], y0 = v[1], x1 = v[v.length - 2], y1 = v[v.length - 1];
        defs += '<linearGradient id="g' + uid + '-' + i + '" gradientUnits="userSpaceOnUse" x1="' + x0 + '" y1="' + y0 + '" x2="' + x1 + '" y2="' + y1 + '">' +
          '<stop offset="0" class="gs st-' + (l.s0 || 'none') + '"/><stop offset="1" class="gs st-' + (l.s1 || l.s0 || 'none') + '"/></linearGradient>';
        body += '<g class="sc-l" data-from="' + esc(l.from) + '" data-to="' + esc(l.to) + '"><path class="sc-ribbon" d="' + l.d + '" fill="url(#g' + uid + '-' + i + ')"/>' +
          '<path class="sc-dots st-' + (l.s0 || 'none') + (l.dur ? '' : ' still') + '" d="' + l.c + '" style="--dur:' + (l.dur || 0) + 's"/></g>';
      } else if (k === 'rail') {
        body += '<g class="sc-l" data-from="' + esc(l.from) + '" data-to="rail"><path class="sc-rail" d="' + l.c + '"/></g>';
      } else {
        body += '<g class="sc-l" data-from="' + esc(l.from) + '" data-to="' + esc(l.to) + '"><path class="sc-' + k + ' st-' + (l.s0 || 'none') + '" d="' + l.c + '" marker-end="url(#ah' + uid + ')"/>' +
          (k === 'trigger' ? '<path class="sc-dots st-' + (l.s0 || 'none') + (l.dur ? '' : ' still') + ' pulse" d="' + l.c + '" style="--dur:' + (l.dur ? l.dur * 1.7 : 0) + 's"/>' : '') + '</g>';
      }
    }
    defs += '<marker id="ah' + uid + '" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto"><path d="M1 1 L9 5 L1 9 Z" class="sc-arrow"/></marker>';
    return '<svg class="sc-links" viewBox="0 0 1600 1000" width="1600" height="1000" aria-hidden="true"><defs>' + defs + '</defs>' + body + '</svg>';
  }
  function rollDots(roll) {
    var h = '', sum = 0, k;
    for (k in roll || {}) sum += roll[k];
    if (sum < 4) return '';      // a column of one or two parts shows their states on the parts themselves
    ['bad', 'warn', 'ready', 'ok', 'idle'].forEach(function (s) { if (roll && roll[s]) h += '<span class="rd"><i class="st-' + s + '"></i>' + roll[s] + '</span>'; });
    return h ? '<span class="roll">' + h + '</span>' : '';
  }
  function underHtml(L) {
    var h = '';
    (L.lanes || []).forEach(function (a) {
      h += '<div class="sc-lane" style="left:' + a.x + 'px;top:' + a.y + 'px;width:' + a.w + 'px;height:' + a.h + 'px"><span class="lab">' + img(a.icon, 'li') + '<b>' + esc(a.title) + '</b></span></div>';
    });
    (L.bands || []).forEach(function (a) {
      h += '<div class="sc-band" style="left:' + a.x + 'px;top:' + a.y + 'px;width:' + a.w + 'px;height:' + a.h + 'px"><span class="lab">' + img(a.icon, 'li') + '<b>' + esc(a.title) + '</b><em>' + a.count + '</em></span></div>';
    });
    (L.clusters || []).forEach(function (a) {
      h += '<div class="sc-cluster" style="left:' + a.x + 'px;top:' + a.y + 'px;width:' + a.w + 'px;height:' + a.h + 'px"><span class="sc-head"><b>' + a.count + '</b> ' + esc(a.title) + '</span></div>';
    });
    if (L.rail) {
      var r = L.rail;
      h += '<div class="sc-railband" style="left:' + r.x + 'px;top:' + r.y + 'px;width:' + r.w + 'px;height:' + r.h + 'px"><span class="lab">' + img(r.icon, 'li') + '<b>' + esc(r.title) + '</b><em>' + r.count + '</em></span></div>';
    }
    if (L.track) h += '<div class="sc-track" style="left:' + (L.track.cx - L.track.rx) + 'px;top:' + (L.track.cy - L.track.ry) + 'px;width:' + 2 * L.track.rx + 'px;height:' + 2 * L.track.ry + 'px"></div>';
    if (L.axis) h += '<i class="sc-axis" style="left:' + L.axis.x0 + 'px;top:' + (L.axis.y - 2) + 'px;width:' + (L.axis.x1 - L.axis.x0) + 'px"></i>';
    (L.ticks || []).forEach(function (t) {
      h += '<span class="sc-tick' + (t.above ? ' up' : '') + '" style="left:' + t.x + 'px;top:' + t.y + 'px"><i></i>' + (t.text ? '<b>' + esc(t.text) + '</b>' : '') + '</span>';
    });
    return h;
  }
  function overHtml(L) {
    var h = '';
    (L.heads || []).forEach(function (a) {
      h += '<div class="sc-head" style="left:' + a.x + 'px;top:' + a.y + 'px;width:' + a.w + 'px">' + (a.count != null ? '<b>' + a.count + '</b> ' : '') + '<span>' + esc(a.text) + '</span>' + rollDots(a.roll) + '</div>';
    });
    (L.links || []).forEach(function (l) {
      if (l.bead) h += '<span class="sc-bead st-' + (l.s0 || 'none') + (l.bead.glyph ? ' bolt' : '') + '" style="left:' + l.bead.x + 'px;top:' + l.bead.y + 'px' + (l.bead.mw != null ? ';max-width:' + Math.max(26, l.bead.mw) + 'px' : '') + '">' +
        (l.bead.glyph ? glyph('dispatch', 'bg') : '') + (l.bead.text === 'bolt' ? '' : '<span>' + esc(l.bead.text) + '</span>') + '</span>';
    });
    (L.ports || []).forEach(function (p) {
      var left = p.side === 'left', o = p.other;
      h += '<button type="button" class="sc-port ' + p.side + '" style="top:' + p.y + 'px"' + (o ? ' data-go="' + esc(o.id) + '" title="' + (left ? 'from ' : 'to ') + esc(o.name) + '" aria-label="' + (left ? 'from ' : 'to ') + esc(o.name) + '"' : '') + '>' +
        (o ? (img(o.icon, 'pi') || '<span>' + esc(o.name.slice(0, 2)) + '</span>') : '<span>+' + p.more + '</span>') + '</button><i class="sc-portline ' + p.side + '" style="top:' + p.y + 'px;width:' + Math.max(0, left ? p.px - 8 : 1592 - p.px) + 'px"></i>';
    });
    if (L.legend) {
      var g = L.legend, rows = '';
      g.rows.forEach(function (r) {
        rows += r.type === 'state' ? '<div class="lg"><i class="st-' + r.key + '"></i><b>' + esc(r.word) + '</b></div>' :
          '<div class="lg"><svg viewBox="0 0 40 10" class="ls ' + r.key + '"><path d="M0 5 H40"/></svg><b>' + esc(KIND_WORD[r.key] || r.key) + '</b></div>';
      });
      h += '<aside class="sc-legend" style="left:' + g.x + 'px;top:' + g.y + 'px;width:' + g.w + 'px"><h4>How to read</h4>' + (g.read ? '<p>' + esc(g.read) + '</p>' : '') + rows + '</aside>';
    }
    return h;
  }
  function headerHtml(n) {
    var d = n.node, pill = n.parent || d.state || d.pill ? pillOf(n) : '';      // the whole document's worst state is no headline
    return '<header class="sc-header">' + img(d.icon, 'hi') + '<div class="hx"><h3 class="dn-name">' + esc(d.name) + '</h3>' +
      (pill ? '<span class="dn-pill' + (d.state || (d.rollup && d.rollup.n) ? '' : ' fact') + '">' + esc(pill) + '</span>' : '') +
      ((d.scene && d.scene.caption) || (d.plate && d.plate.caption) ? '<p class="sc-caption">' + esc((d.scene && d.scene.caption) || d.plate.caption) + '</p>' : '') + '</div></header>';
  }
  function refHtml(b) {
    return '<div class="blk"><div class="b-ref"><code class="ref-path">' + esc(b.file) + ':' + esc(b.line) + '</code><pre class="ref-quote">' + esc(b.quote) + '</pre>' +
      (b.href ? link(b.href, glyph('ext', 'c-ext') + 'Open', 'b-src-link') : '') + '</div></div>';
  }
  function treeHtml(b) {
    return '<div class="blk"><ul class="b-tree">' + b.rows.map(function (r) {
      return '<li style="padding-left:' + (r.depth * 26) + 'px" class="' + (r.dir ? 'dir' : '') + '">' + glyph(r.dir ? 'workflow' : 'file', 'tg') + '<span>' + esc(r.path) + '</span></li>';
    }).join('') + '</ul></div>';
  }
  function plateHtml(n) {
    var blocks = (n.node.plate && n.node.plate.blocks) || [];
    return '<div class="v2-plate">' + blocks.map(function (b) { return b.kind === 'ref' ? refHtml(b) : b.kind === 'tree' ? treeHtml(b) : ctx.blockHtml(b); }).join('') + '</div>';
  }
  var uidN = 0;
  function frameHtml(n) {
    var d = n.node, h = headerHtml(n);
    if (d.scene && d.scene.lay) {
      var L = d.scene.lay, uid = ++uidN;
      h += '<div class="sc-under">' + underHtml(L) + '</div>' + linkSvg(n, L, uid) + '<div class="sc-over">' + overHtml(L) + '</div>';
    } else if (d.plate) h += plateHtml(n);
    return h;
  }

  // ── One element per frame ──
  function make(n) {
    var d = n.node, s = stateOf(n);
    n.poster = !!(d.lay && d.lay.v && d.lay.v.indexOf('poster') === 0);
    var big = n.poster && d.lay.v.indexOf('big') > 0;
    var e = el('section', 'dn v2 ' + n.shape + (n.poster ? ' poster' : '') + (big ? ' big' : '') + (d.lay && d.lay.id ? ' ident' : '') + ' ' + (n.leaf ? 'leaf' : 'group') + (!n.leaf || d.opens ? ' deep' : '') + ' st-' + s + (n.parent ? '' : ' isroot'), n.parent ? cardHtml(n) : '');
    e.setAttribute('data-face', 'dot');
    e.style.setProperty('--u', String(K_SCENE_W / (d.lay ? d.lay.w : K_SCENE_W) * ((d.lay && d.lay.k) || 1)));
    e.style.setProperty('--ch', String(n.cardH));
    if (n.shape === 'tile' && d.lay) {
      // a tile's words are set in the parent's units: the size and the lines its height has room for
      var th = d.lay.h, ident = !!d.lay.id, nl = th >= 112 || (ident && th >= 88) ? 3 : 2;
      e.style.setProperty('--k', String(d.lay.k || 1));
      e.style.setProperty('--th', String(th));
      e.style.setProperty('--nl', String(nl));
      e.style.setProperty('--fs', String(th >= 112 ? (ident ? 14 : 15) : ident ? 12 : 13));
    }
    e.style.setProperty('--open', n.parent ? '0' : '1');
    var pill = pillOf(n);
    e.setAttribute('aria-label', d.name + (pill ? ', ' + pill : '') + (d.line ? '. ' + d.line : ''));
    return e;
  }
  var K_SCENE_W = 1600;
  function frame(e) {
    if (e.frame) return;
    var f = el('div', 'v2-frame', frameHtml(e.n));
    e.el.appendChild(f);
    e.frame = f;
  }
  // Per draw: the face, the opening fade, which frames animate their dots.
  function apply(e, it) {
    if (it.fa !== e.fa) { e.el.setAttribute('data-face', it.fa); e.fa = it.fa; }
    var open = e.n.parent ? Math.round(it.open * 50) / 50 : 1;
    if (open !== e.open) { e.el.style.setProperty('--open', String(open)); e.open = open; }
    if (it.opened && !e.frame) frame(e);
    // A scene that has grown past the window gives way to the one inside it: its furniture fades, so a bead of the parent is never a giant on the child's page.
    var fade = Math.round((it.fade == null ? 1 : it.fade) * 20) / 20;
    if (fade !== e.fade) { e.el.style.setProperty('--fade', String(fade)); e.el.classList.toggle('hush', fade <= 0); e.fade = fade; }
    if (it.opened) { var ps = Math.round(1 / it.s * 20) / 20; if (ps !== e.ps) { e.el.style.setProperty('--ps', String(ps)); e.ps = ps; } }
    if (!!it.aside !== !!e.aside) { e.el.classList.toggle('aside', !!it.aside); e.aside = !!it.aside; }
    if (!!it.anim !== !!e.anim) { e.el.classList.toggle('anim', !!it.anim); e.anim = !!it.anim; }
  }
  // Hover: one part's links at full strength, the rest quiet.
  function hot(host, id, on) {
    host.querySelectorAll('.sc-links.hot').forEach(function (s) { s.classList.remove('hot'); s.querySelectorAll('.on').forEach(function (g) { g.classList.remove('on'); }); });
    if (!on || !id) return;
    var e = host.querySelector('#node-' + id);
    var pid = e && e.getAttribute('data-parent');
    var pe = pid && host.querySelector('#node-' + pid);
    var svg = pe && pe.querySelector('.sc-links');
    if (!svg) return;
    var any = false;
    svg.querySelectorAll('.sc-l').forEach(function (g) { if (g.getAttribute('data-from') === id || g.getAttribute('data-to') === id) { g.classList.add('on'); any = true; } });
    if (any) svg.classList.add('hot');
  }
  return { init: init, make: make, apply: apply, frame: frame, hot: hot, pillOf: pillOf, stateOf: stateOf };
})();
