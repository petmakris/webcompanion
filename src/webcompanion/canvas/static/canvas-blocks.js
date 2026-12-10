// The blocks every canvas mode draws a card or a leaf from: the glyph family, link, rows, state pills, chips,
// tiles, secret tokens, status rows and the painted code panel. Moved unchanged from canvas-nodes.js so the depth
// mode (canvas-depth.js) draws the same things; both read them from the shared closure (canvas.py CLOSURE).
// Pure string builders: no DOM, no state.
// ── Glyphs: one small family, drawn on a 24 grid with a round 1.8 stroke (the GitHub mark is its own 16 grid). ──
var GLYPHS = {
  github: ['0 0 16 16', '<path fill="currentColor" stroke="none" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/>'],
  file: ['0 0 24 24', '<path d="M14 3H7.5A1.5 1.5 0 0 0 6 4.5v15A1.5 1.5 0 0 0 7.5 21h9a1.5 1.5 0 0 0 1.5-1.5V7z"/><path d="M14 3v4h4"/><path d="M9.5 12.5h5M9.5 16h5"/>'],
  workflow: ['0 0 24 24', '<rect x="3" y="4" width="7" height="6" rx="1.5"/><rect x="14" y="14" width="7" height="6" rx="1.5"/><path d="M10 7h3.5A2.5 2.5 0 0 1 16 9.5V14"/><path d="m13.5 11.5 2.5 2.5 2.5-2.5"/>'],
  pr: ['0 0 24 24', '<circle cx="6" cy="6" r="2.4"/><circle cx="6" cy="18" r="2.4"/><circle cx="18" cy="18" r="2.4"/><path d="M6 8.4v7.2M18 15.6V10a4 4 0 0 0-4-4h-2.5"/><path d="m13.6 3.4-2.6 2.6 2.6 2.6"/>'],
  run: ['0 0 24 24', '<circle cx="12" cy="12" r="9"/><path d="m10 8.5 5.5 3.5-5.5 3.5z"/>'],
  release: ['0 0 24 24', '<path d="M3.5 11.6V5a1.5 1.5 0 0 1 1.5-1.5h6.6a1.5 1.5 0 0 1 1 .4l7.5 7.5a1.5 1.5 0 0 1 0 2.1l-6.6 6.6a1.5 1.5 0 0 1-2.1 0l-7.5-7.5a1.5 1.5 0 0 1-.4-1z"/><circle cx="8" cy="8" r="1.4"/>'],
  link: ['0 0 24 24', '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>'],
  ext: ['0 0 24 24', '<path d="M14 5h5v5M19 5l-8.5 8.5"/><path d="M11 7H6.5A1.5 1.5 0 0 0 5 8.5v9A1.5 1.5 0 0 0 6.5 19h9a1.5 1.5 0 0 0 1.5-1.5V13"/>'],
  push: ['0 0 24 24', '<circle cx="12" cy="12" r="3.2"/><path d="M3 12h5.8M15.2 12H21"/>'],
  dispatch: ['0 0 24 24', '<path d="M13 2.5 4 13.5h7l-1 8 9-11h-7z"/>'],
  schedule: ['0 0 24 24', '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/>'],
  webhook: ['0 0 24 24', '<circle cx="12" cy="12" r="2"/><path d="M8 16a5.7 5.7 0 0 1 0-8M16 8a5.7 5.7 0 0 1 0 8M5.2 18.8a9.6 9.6 0 0 1 0-13.6M18.8 5.2a9.6 9.6 0 0 1 0 13.6"/>'],
  manual: ['0 0 24 24', '<path d="M9 11V5.5a1.5 1.5 0 0 1 3 0V10m0 0V4.5a1.5 1.5 0 0 1 3 0V10m0 0V6.5a1.5 1.5 0 0 1 3 0V14a7 7 0 0 1-7 7 6 6 0 0 1-5-2.6L3.8 14a1.5 1.5 0 0 1 2.4-1.8L9 15"/>'],
  artifact: ['0 0 24 24', '<path d="m12 3 8.5 4.8v8.4L12 21l-8.5-4.8V7.8z"/><path d="m3.5 7.8 8.5 4.8 8.5-4.8M12 12.6V21"/>'],
  session: ['0 0 24 24', '<rect x="3" y="4.5" width="18" height="15" rx="2.2"/><path d="m7.5 9.5 3 2.5-3 2.5M13 15h3.5"/>'],
  key: ['0 0 24 24', '<circle cx="8" cy="15.5" r="4.5"/><path d="m11.2 12.3 8.3-8.3M16 7.5l3 3M18.5 5l2 2"/>'],
  timer: ['0 0 24 24', '<circle cx="12" cy="13.5" r="7.5"/><path d="M12 13.5V9.5M9.5 2.5h5M12 2.5V6"/>'],
  owner: ['0 0 24 24', '<circle cx="9" cy="8" r="3.4"/><path d="M2.8 20a6.2 6.2 0 0 1 12.4 0M16 4.8a3.4 3.4 0 0 1 0 6.4M17.6 14.2a6.2 6.2 0 0 1 3.6 5.8"/>'],
  rebuild: ['0 0 24 24', '<path d="M20 12a8 8 0 0 1-14.3 4.9M4 12a8 8 0 0 1 14.3-4.9"/><path d="M18.8 3v4.3h-4.3M5.2 21v-4.3h4.3"/>'],
  check: ['0 0 24 24', '<path d="m5 12.5 4.5 4.5L19 7.5"/>'],
  block: ['0 0 24 24', '<circle cx="12" cy="12" r="9"/><path d="m5.8 5.8 12.4 12.4"/>'],
  open: ['0 0 24 24', '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5M12 16.2v.3"/>'],
  dot: ['0 0 24 24', '<circle cx="12" cy="12" r="4.5" fill="currentColor" stroke="none"/>'],
  code: ['0 0 24 24', '<path d="m8.5 7-5 5 5 5M15.5 7l5 5-5 5"/>']
};
function glyph(name, cls) {
  var g = GLYPHS[name] || GLYPHS.dot;
  return '<svg class="n-g' + (cls ? ' ' + cls : '') + '" viewBox="' + g[0] + '" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + g[1] + '</svg>';
}
var CHIP_GLYPH = { repo: 'github', file: 'file', workflow: 'workflow', pr: 'pr', run: 'run', release: 'release', link: 'link', code: 'code' };
var TONE_GLYPH = { ok: 'check', ready: 'dot', warn: 'open', bad: 'block', idle: 'dot' };

function link(href, inner, cls) {
  if (!href) return cls ? '<span class="' + cls + '">' + inner + '</span>' : inner;
  var ext = href.charAt(0) !== '#';
  return '<a class="' + (cls || 'n-link') + '" href="' + esc(href) + '"' + (ext ? ' target="_blank" rel="noopener noreferrer"' : ' data-node-link="' + esc(href.slice(1)) + '"') + '>' + inner + '</a>';
}
function rowHtml(r) {
  var v = r.code ? '<code>' + esc(r.v) + '</code>' : esc(r.v);
  return '<div class="n-row">' + (r.k ? '<dt>' + esc(r.k) + '</dt>' : '') + '<dd>' + link(r.href, v) + '</dd></div>';
}
function stateHtml(s) {
  return s ? '<span class="n-state st-' + esc(s.tone || 'idle') + '"><i></i>' + esc(s.label) + '</span>' : '';
}
function iconHtml(it) { return it.icon ? '<img class="n-icon" src="' + esc(it.icon) + '" alt="" draggable="false">' : ''; }
function chipHtml(c) {
  var inner = glyph(CHIP_GLYPH[c.kind] || 'link', 'c-g') + '<span class="c-label">' + esc(c.label) + '</span>' +
    (c.sub ? '<span class="c-sub">' + esc(c.sub) + '</span>' : '') +
    (c.state ? '<span class="c-state st-' + esc(c.tone || 'idle') + '">' + esc(c.state) + '</span>' : '') +
    (c.href && c.href.charAt(0) !== '#' ? glyph('ext', 'c-ext') : '');
  return link(c.href, inner, 'n-chip kind-' + esc(c.kind || 'link'));
}
function chipsHtml(it) { return (it.chips || []).length ? '<div class="n-chips">' + it.chips.map(chipHtml).join('') + '</div>' : ''; }
// The four things a card says about itself, as tiles (level 1) and as rows (level 2).
function tilesOf(it) {
  var t = [];
  if (it.trigger) t.push({ k: it.trigger.k || 'Trigger', g: it.trigger.glyph || 'dispatch', v: it.trigger.label, sub: it.trigger.sub, cls: 't-trigger' });
  if (it.rebuilds) t.push({ k: it.rebuilds.k || 'Rebuilds', g: 'rebuild', v: it.rebuilds.label, sub: it.rebuilds.sub, cls: 't-rebuilds', code: true });
  if (it.figure) t.push({ k: it.figure.k || 'Cost', g: 'timer', v: it.figure.value, unit: it.figure.unit, sub: it.figure.label, cls: 't-figure' });
  if (it.owner) t.push({ k: it.owner.k || 'Owner', g: 'owner', v: it.owner.label, sub: it.owner.sub, href: it.owner.href, cls: 't-owner' });
  return t;
}
function tileHtml(t) {
  var v = t.cls === 't-owner' ? '<span class="n-badge">' + esc(t.v) + '</span>' : (t.code ? '<code>' + esc(t.v) + '</code>' : esc(t.v));
  return '<div class="n-tile ' + t.cls + '"><span class="t-k">' + glyph(t.g) + esc(t.k) + '</span>' +
    '<span class="t-v">' + link(t.href, v) + (t.unit ? '<small>' + esc(t.unit) + '</small>' : '') + '</span>' +
    (t.sub ? '<span class="t-sub">' + esc(t.sub) + '</span>' : '') + '</div>';
}
function tokensHtml(it) {
  if (!(it.tokens || []).length) return '';
  return '<div class="n-sec"><h4>' + glyph('key') + esc(it.tokens_title || 'Secrets') + '</h4><ul class="n-tokens">' + it.tokens.map(function (t) {
    return '<li class="n-token st-' + esc(t.tone || 'idle') + '"><code>' + esc(t.name) + '</code>' + (t.note ? '<span>' + esc(t.note) + '</span>' : '') + (t.sub ? '<em>' + esc(t.sub) + '</em>' : '') + '</li>';
  }).join('') + '</ul></div>';
}
function statusHtml(it) {
  if (!(it.status || []).length) return '';
  return '<div class="n-sec"><h4>' + glyph('open') + esc(it.status_title || 'Open') + '</h4><ul class="n-status">' + it.status.map(function (s) {
    var tone = s.tone || 'idle';
    return '<li class="st-' + esc(tone) + '"><span class="s-mark">' + glyph(TONE_GLYPH[tone] || 'dot') + '</span><span class="s-text">' +
      link(s.href, esc(s.label), s.href ? 's-label n-link' : 's-label') + (s.note ? '<span class="s-note">' + esc(s.note) + '</span>' : '') + '</span></li>';
  }).join('') + '</ul></div>';
}
// A code panel: lines of [text, colour] tokens painted by the generator (canvas.py), a gutter of line numbers,
// and a mark per line for a patch ('+' or '-'). A wrapped line keeps its indentation.
function codeHtml(c) {
  var n = c.start || 1, rows = (c.lines || []).map(function (ln) {
    var toks = ln.t || ln, mark = ln.m || '', gap = ln.gap, indent = 0;
    if (gap) return '<div class="cl gap"><span class="cn"></span><span class="ct">' + esc(typeof gap === 'string' ? gap : '⋯') + '</span></div>';
    var html = '', first = true;
    toks.forEach(function (t) {
      var text = t[0];
      if (first) { var m = /^ +/.exec(text); if (m) { indent = m[0].length; text = text.slice(indent); } if (text) first = false; else if (!m) first = false; }
      if (text) html += '<span style="color:' + esc(/^#[0-9a-f]{3,8}$/i.test(t[1] || '') ? t[1] : '#e6edf3') + '">' + esc(text) + '</span>';
    });
    var no = ln.n != null ? ln.n : (mark === '-' ? '' : n++);
    return '<div class="cl' + (mark === '+' ? ' add' : mark === '-' ? ' del' : '') + (ln.hl ? ' hl' : '') + '"><span class="cn">' + no + '</span><span class="cm">' + esc(mark) + '</span>' +
      '<span class="ct" style="padding-left:' + indent + 'ch">' + (html || ' ') + '</span></div>';
  }).join('');
  var head = '<header class="code-head"><span class="code-dots"><i></i><i></i><i></i></span>' +
    link(c.href, glyph(c.kind === 'patch' ? 'pr' : 'file') + '<span class="code-title">' + esc(c.title || '') + '</span>' + (c.href ? glyph('ext', 'c-ext') : ''), 'code-file') +
    (c.lang ? '<span class="code-lang">' + esc(c.lang) + '</span>' : '') + '</header>';
  return '<figure class="n-code">' + head + '<div class="code-body">' + rows + '</div>' + (c.note ? '<figcaption>' + esc(c.note) + '</figcaption>' : '') + '</figure>';
}
