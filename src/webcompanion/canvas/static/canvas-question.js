// A group that asks one question (canvas.py: `question`, `options`, each board's
// `option` and `row`) draws as a compare grid: canvas-math.js lays its options out
// as columns and its rows as lines; this draws, inside the group's panel, the
// question, each option's name and why at the top of its column and, on a canvas
// that takes comments, a Pick button and a note.
//
// A pick is an ordinary comment (canvas-comments.js, through hooks.comments) on
// the column's first board, so Send, the batch and the attached Claude session
// treat it as any comment. One pick a question: picking another option deletes
// the earlier pick while it is not sent, or resolves it once it is; picking the
// same option again takes the pick back.
//
// This fragment runs inside the page's closure (canvas-page.js) and uses its
// DATA, groupEls, hooks, el, esc and boardKey.
(function () {
  var asks = [];
  DATA.groups.forEach(function (g, gi) {
    if (!g.options) return;
    var ge = groupEls[gi], wrap = ge.bg.appendChild(el('div', 'q'));
    wrap.title = g.question;
    var first = {};
    g.boards.forEach(function (b) { if (!(b.option in first)) first[b.option] = b; });
    wrap.appendChild(el('div', 'q-ask', esc(g.question)));
    var cols = g.options.map(function (op) {
      var col = ge.bg.insertBefore(el('div', 'q-col' + (op.now ? ' q-now' : '')), wrap);
      var card = wrap.appendChild(el('div', 'q-opt' + (op.now ? ' q-now' : ''),
        '<div class="q-name">' + (op.now ? '<span class="q-tag">Now</span> ' : '') + esc(op.name) + '</div>' +
        (op.why ? '<div class="q-why">' + esc(op.why) + '</div>' : '')));
      card.setAttribute('data-option', op.id);
      return { op: op, col: col, card: card, board: first[op.id] };
    });
    asks.push({ g: g, gi: gi, ge: ge, wrap: wrap, cols: cols });
  });
  if (!asks.length) return;

  // Where each column goes: the layout's grid, in the panel's own pixels.
  hooks.grid = function (layout) {
    asks.forEach(function (a) {
      var lg = layout.groups.filter(function (x) { return x.i === a.gi; })[0];
      a.wrap.style.display = lg && lg.grid ? '' : 'none';
      a.cols.forEach(function (c) { c.col.style.display = a.wrap.style.display; });
      if (!lg || !lg.grid) return;
      var gr = lg.grid, ox = PAD, oy = PAD + 24, u = gr.u;
      a.wrap.style.cssText = 'left:' + ox + 'px;top:' + oy + 'px;width:' + lg.w + 'px;height:' + gr.head + 'px';
      a.ge.bg.style.setProperty('--u', u + 'px');
      gr.cols.forEach(function (gc, ci) {
        var c = a.cols[ci];
        c.card.style.cssText = 'left:' + gc.x + 'px;width:' + gc.w + 'px';
        c.col.style.cssText = 'left:' + (ox + gc.x - u * 1.2) + 'px;top:' + (oy + u * 8) + 'px;width:' + (gc.w + u * 2.4) + 'px;height:' +
          (lg.h - u * 8 + u * 1.2) + 'px;border-radius:' + (u * 1.6) + 'px';
      });
    });
  };
  if (layout) hooks.grid(layout);

  var C = hooks.comments;
  if (!C) return;
  function pickText(a, c, note) { return 'Picked “' + c.op.name + '” for: ' + a.g.question + (note ? '\n' + note : ''); }
  function noteOf(text) { var i = text.indexOf('\n'); return i < 0 ? '' : text.slice(i + 1); }
  // The question's pick: its open comment that starts so, on one of its columns' first boards.
  function pickOf(a) {
    var list = C.list();
    for (var i = list.length - 1; i >= 0; i--) {
      var cm = list[i];
      if (cm.status !== 'open' || cm.text.indexOf('Picked “') !== 0) continue;
      for (var k = 0; k < a.cols.length; k++) {
        var b = a.cols[k].board;
        if (b && String(boardKey(b)) === String(cm.board)) return { comment: cm, col: a.cols[k] };
      }
    }
    return null;
  }
  function drop(cm) {
    if (cm.sentAt) C.send({ kind: 'update', id: cm.id, status: 'resolved' }, cm.board);
    else C.send({ kind: 'delete', id: cm.id }, cm.board);
  }
  function pick(a, c) {
    var was = pickOf(a);
    if (was) drop(was.comment);
    if (was && was.col === c) return;
    var b = c.board;
    C.send({ kind: 'create', comment: { id: C.uid('c'), app: C.app, board: boardKey(b), boardTitle: b.title, chapter: a.g.name,
      shot: b.shots[0].key, fx: 0.5, fy: 0.02, text: pickText(a, c, ''), scope: 'app' } }, boardKey(b));
  }

  asks.forEach(function (a) {
    a.cols.forEach(function (c) {
      if (c.op.now || !c.board) return;
      var row = c.card.appendChild(el('div', 'q-act'));
      c.btn = row.appendChild(el('button', 'q-pick', 'Pick'));
      c.btn.type = 'button';
      c.note = row.appendChild(el('input', 'q-note'));
      c.note.placeholder = 'Add a note (optional)';
      c.note.setAttribute('aria-label', 'Note on this pick');
      c.save = row.appendChild(el('button', 'q-save', 'Save'));
      c.save.type = 'button';
      c.btn.addEventListener('click', function () { pick(a, c); });
      function saveNote() {
        var p = pickOf(a);
        if (!p || p.col !== c) return;
        var text = pickText(a, c, c.note.value.trim());
        if (text !== p.comment.text) C.send({ kind: 'update', id: p.comment.id, text: text }, p.comment.board);
        c.note.blur();
      }
      c.save.addEventListener('click', saveNote);
      c.note.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); saveNote(); } });
    });
  });

  function paint() {
    asks.forEach(function (a) {
      var p = pickOf(a);
      a.wrap.classList.toggle('q-has-pick', !!p);
      a.cols.forEach(function (c) {
        var on = !!p && p.col === c;
        c.card.classList.toggle('q-picked', on);
        c.col.classList.toggle('q-picked', on);
        if (!c.btn) return;
        c.btn.textContent = on ? 'Picked ✓' : 'Pick';
        c.btn.setAttribute('aria-pressed', String(on));
        c.btn.title = on ? (p.comment.sentAt ? 'Sent to Claude. Press to take the pick back.' : 'Not sent yet: Send in the toolbar sends it. Press to take it back.')
          : 'Pick ' + c.op.name;
        if (on && document.activeElement !== c.note) c.note.value = noteOf(p.comment.text);
      });
    });
  }
  C.changed = paint;
  paint();
  window.canvasQuestion = { pick: function (gi, optionId) {
    var a = asks.filter(function (x) { return x.gi === gi; })[0], c = a && a.cols.filter(function (x) { return x.op.id === optionId; })[0];
    if (c) pick(a, c);
  } };
})();
