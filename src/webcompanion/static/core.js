// webcompanion browser runtime. Owns select -> comment -> submit -> refetch
// and renders nothing: a client marks its own commentable regions with
// data-wc-anchor, and on a delta this hands the anchor + version back for
// the client to re-fetch and redraw. What an anchor's content IS -- prose,
// a slide, a diff hunk, a graph node -- is never this file's business.
(function () {
  const BASE = (() => {
    const p = window.location.pathname;
    return p.endsWith("/") ? p : p + "/";
  })();

  // ── Contract negotiation ────────────────────────────────────────────
  // Sent on every fetch so a stale page is told (426) rather than left to
  // silently misbehave against a daemon that has moved on. EventSource has
  // no way to set a request header, so the stream connection cannot carry
  // it -- the server tolerates a request with the header absent.
  const CONTRACT = 1;
  const CONTRACT_HEADER = "X-WebCompanion-Contract";

  // ── Write capability ──────────────────────────────────────────────────
  // Reads need nothing. Writes need either a loopback connection (which the
  // server recognises on its own) or this token. It arrives in the URL
  // fragment, which browsers never send to the server and never write to
  // logs or Referer headers -- so the owner URL can be pasted into a
  // terminal or a note without the credential leaking through the request
  // path.
  //
  // Held in sessionStorage, not localStorage: a shared or borrowed device
  // forgets it when the tab closes.
  const TOKEN_HEADER = "X-WebCompanion-Token";
  const TOKEN_KEY = "webcompanion.token." + window.location.host;

  let token = "";
  // Again on hashchange: an owner URL pasted into an open tab reloads nothing.
  function takeToken() {
    const m = /(?:^|[#&])k=([^&]+)/.exec(window.location.hash || "");
    if (m) {
      let t = m[1];
      try { t = decodeURIComponent(t); } catch (_) {}   // a stray % is kept as it is
      try { sessionStorage.setItem(TOKEN_KEY, t); } catch (_) {}
      // Strip it from the address bar so a screenshot or a shoulder-surfer
      // does not carry write access away. Same document, no reload.
      try {
        history.replaceState(null, "", window.location.pathname + window.location.search);
      } catch (_) {}
      token = t;
      return true;
    }
    try { token = sessionStorage.getItem(TOKEN_KEY) || token; } catch (_) {}
    return false;
  }
  takeToken();

  function headers(extra) {
    const h = Object.assign({ [CONTRACT_HEADER]: String(CONTRACT) }, extra || {});
    if (token) h[TOKEN_HEADER] = token;
    return h;
  }

  let writable = false;

  const api = {
    BASE,
    get writable() { return writable; },
    async fetchJSON(path, opts) {
      const merged = Object.assign({}, opts || {});
      merged.headers = headers(merged.headers);
      const r = await fetch(BASE + path, merged);
      if (!r.ok) throw new Error(`${path}: ${r.status}`);
      return await r.json();
    },
    async fetchText(path) {
      const r = await fetch(BASE + path, { headers: headers() });
      if (!r.ok) throw new Error(`${path}: ${r.status}`);
      return await r.text();
    },
    async submit(payload) {
      const r = await fetch(BASE + "api/submit", {
        method: "POST", headers: headers({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      });
      if (!r.ok) throw new Error("submit failed: " + r.status);
      return await r.json();
    },
    async finish() {
      const r = await fetch(BASE + "api/finish", { method: "POST", headers: headers() });
      return r.ok;
    },
    async cancel() {
      const r = await fetch(BASE + "api/cancel", { method: "POST", headers: headers() });
      return r.ok;
    },
    async pasteImage(blob) {
      const r = await fetch(BASE + "api/upload", {
        method: "POST",
        headers: headers({ "Content-Type": blob.type || "image/png" }),
        body: blob,
      });
      if (!r.ok) throw new Error("upload failed: " + r.status);
      return await r.json();
    },
  };

  // Ask the server rather than inferring from the hostname: loopback grants
  // write access with no token at all, and only the server knows whether the
  // token we hold is still the configured one. The token is NOT reminted on
  // restart -- it lives in the daemon's config file and survives every
  // upgrade on purpose, because reminting it would invalidate the IDE
  // plugin's saved credential mid-session. What can go stale is a token
  // this tab kept from a machine whose config was replaced.
  //
  // "Could not ask" is not "was refused", which is why this retries. Every
  // open page holds one immortal SSE stream and a browser allows six
  // connections per origin, so the seventh request stalls behind them; a
  // restarting daemon or a waking laptop drops it another way. Answering any
  // of that with "read-only" silently removes every control until a reload,
  // so only an answer from the daemon counts as a verdict.
  const PROBE_TIMEOUT_MS = 4000;
  const PROBE_RETRY_MS = [1000, 2000, 5000, 10000];

  // true or false when the daemon answered, null when it could not be asked.
  // A 2xx carries the verdict; 401/403/404 are the daemon declining or not
  // offering the route at all, which is equally an answer. Everything else
  // (a gateway's 5xx, an abort, a dropped socket) is this client failing to
  // reach it, which is not.
  async function probeWritable() {
    const ctl = typeof AbortController === "function" ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), PROBE_TIMEOUT_MS) : null;
    try {
      const opts = { headers: headers() };
      if (ctl) opts.signal = ctl.signal;
      const r = await fetch("/api/whoami", opts);
      if (r.ok) return !!(await r.json()).writable;
      return (r.status === 401 || r.status === 403 || r.status === 404) ? false : null;
    } catch (_) {
      return null;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function resolveWritable() {
    for (let attempt = 0; !ended; attempt++) {
      const asked = token;
      const verdict = await probeWritable();
      if (asked !== token) continue;   // the answer is about a token no longer held
      if (verdict !== null) {
        writable = verdict;
        document.body.classList.toggle("read-only", !writable);
        return writable;
      }
      const wait = PROBE_RETRY_MS[Math.min(attempt, PROBE_RETRY_MS.length - 1)];
      await new Promise((r) => setTimeout(r, wait));
    }
    return writable;
  }

  // ── Live updates ────────────────────────────────────────────────────
  // The daemon's frame vocabulary is fixed: connected, item-changed
  // {anchor, version}, document-changed {version}, thread-changed
  // {anchor, version}, thread-deleted {anchor}, event-acked {event_id},
  // heartbeat, session-ended.
  // document-changed is defined but not emitted by the daemon today, so it
  // is bound defensively and never depended on.
  //
  // onDelta contract: called as onDelta({kind, anchor, version, initial}).
  // `initial` is true for a delta that only echoes state a client can
  // already see from its own first fetch -- the stream's opening snapshot
  // reports every existing anchor so a client connecting LATE still gets
  // full state, but a client that just loaded the page does not need to
  // re-render on these. A client may safely skip initial deltas; it must
  // NOT skip non-initial ones, and a late-connecting client still needs the
  // initial batch to learn about anchors it has not fetched yet.
  let onDelta = () => {};
  // The last version seen of each anchor, whichever transport reported it.
  const known = { item: {}, thread: {} };
  let es = null;
  let esErrorCount = 0;
  let pollTimer = null;
  let usingPoll = false;
  let reconnectTimer = null;
  let ended = false;
  // True once the first full-state read has completed, from whichever
  // transport gets there first (EventSource's "connected" always precedes
  // its own snapshot burst; a poll fallback that starts before EventSource
  // ever connects gets exactly one initial batch of its own). Once set, no
  // later delta from either transport is ever marked initial again -- a
  // change that arrives while switching transports is a real change.
  let firstSnapshotSeen = false;
  const pollIntervalMs = 1000;
  const POLL_TIMEOUT_MS = 10000;
  // The daemon sends a heartbeat every 30s, so three missed ones mean the
  // stream is dead whatever the browser believes.
  const STREAM_SILENT_MS = 90000;
  let lastFrameAt = 0;
  let frames = 0;
  // Acks this page has already reported, from either transport, so a switch
  // between them never reports one twice. The first poll seeds it silently:
  // an ack that predates the page is history, not news.
  const seenAcks = new Set();

  function frame(ev) {
    lastFrameAt = Date.now();
    frames += 1;
    try { return JSON.parse(ev.data); } catch (_) { return {}; }
  }

  // A snapshot frame on a RE-connect is not always old news: it is the only
  // word the stream gives of a change made while it was down.
  let reconnected = false;
  function streamDelta(kind, d) {
    const news = !d.initial || (reconnected && known[kind][d.anchor] !== d.version);
    known[kind][d.anchor] = d.version;
    onDelta({ kind, anchor: d.anchor, version: d.version, initial: !news });
  }

  function startStream() {
    if (ended || es) return;
    es = new EventSource(BASE + "stream");
    lastFrameAt = Date.now();
    es.addEventListener("connected", (ev) => {
      frame(ev);
      esErrorCount = 0;
      stopPolling();
      reconnected = firstSnapshotSeen;
      firstSnapshotSeen = true;
      // What the snapshot cannot say: what was deleted or acked meanwhile.
      if (reconnected) pollOnce();
    });
    es.addEventListener("heartbeat", (ev) => { frame(ev); esErrorCount = 0; });
    es.addEventListener("item-changed", (ev) => streamDelta("item", frame(ev)));
    es.addEventListener("document-changed", (ev) => {
      const d = frame(ev);
      onDelta({ kind: "document", anchor: null, version: d.version, initial: false });
    });
    es.addEventListener("thread-changed", (ev) => streamDelta("thread", frame(ev)));
    es.addEventListener("thread-deleted", (ev) => {
      const d = frame(ev);
      delete known.thread[d.anchor];
      onDelta({ kind: "thread-deleted", anchor: d.anchor, version: 0, initial: false });
    });
    // The only frame that reports something OTHER than content moving: an
    // event was answered. A renderer that locks its page while a comment is
    // in flight needs this, because "answered, nothing needed changing" moves
    // no version and is otherwise indistinguishable from "still working".
    es.addEventListener("event-acked", (ev) => {
      const d = frame(ev);
      if (!d.event_id || seenAcks.has(d.event_id)) return;
      seenAcks.add(d.event_id);
      onDelta({ kind: "event-acked", anchor: null, version: 0, initial: false,
                event_id: d.event_id });
    });
    es.addEventListener("session-ended", () => {
      ended = true;
      document.body.classList.add("session-finished");
      closeStream();
      stopPolling();
    });
    es.onerror = () => {
      if (ended) return;
      esErrorCount += 1;
      // readyState 2 (CLOSED, as after a proxy's 502): the browser gave up.
      if (esErrorCount >= 2 || es.readyState === 2) dropStream();
    };
  }

  function dropStream() {
    closeStream();
    startPolling();
    scheduleReconnect();
  }

  setInterval(() => {
    if (es && !ended && Date.now() - lastFrameAt > STREAM_SILENT_MS) dropStream();
  }, 15000);

  function closeStream() {
    if (es) { try { es.close(); } catch (_) {} es = null; }
  }

  // A stream does not survive a laptop sleeping, and the browser does not
  // always notice. So: poll, and keep retrying the stream underneath.
  function scheduleReconnect() {
    if (reconnectTimer || ended) return;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      esErrorCount = 0;
      startStream();
    }, 5000);
  }

  // One at a time: a late answer must not undo a newer one.
  let polling = false;
  async function pollOnce() {
    if (polling || ended) return;
    polling = true;
    const ctl = typeof AbortController === "function" ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), POLL_TIMEOUT_MS) : null;
    try {
      let data, at;
      do {   // a frame that came meanwhile may be newer than the answer
        at = frames;
        data = await api.fetchJSON("poll", ctl ? { signal: ctl.signal } : {});
      } while (at !== frames && !ended);
      if (ended) return;
      // BOTH terminal states, not just finished. The SSE path ends on
      // session-ended, which the daemon emits for either one; this is the
      // path a client falls back to when SSE is broken, and it used to
      // ignore `cancelled` entirely -- so a cancelled session polled the
      // daemon once a second forever on exactly the transport a struggling
      // connection is already using.
      if (data.finished || data.cancelled) {
        ended = true;
        document.body.classList.add("session-finished");
        stopPolling();
        closeStream();
        return;
      }
      // Only the very first successful full-state read of the whole page
      // (from whichever transport gets there first) is a snapshot; see the
      // firstSnapshotSeen comment above init(). A poll that starts because
      // EventSource just dropped is reporting real changes, not a snapshot.
      const isInitial = !firstSnapshotSeen;
      firstSnapshotSeen = true;
      for (const kind of ["item", "thread"]) {
        const now = data[kind + "s"] || {}, was = known[kind];
        for (const anchor of Object.keys(was)) {
          if (anchor in now || was[anchor] === 0) continue;
          // the same report the stream makes: an item at version 0, or thread-deleted
          if (kind === "item") was[anchor] = 0; else delete was[anchor];
          onDelta({ kind: kind === "item" ? kind : "thread-deleted", anchor, version: 0, initial: false });
        }
        for (const anchor of Object.keys(now)) {
          if (was[anchor] === now[anchor]) continue;
          was[anchor] = now[anchor];
          onDelta({ kind, anchor, version: now[anchor], initial: isInitial });
        }
      }
      for (const eventId of data.acked || []) {
        if (seenAcks.has(eventId)) continue;
        seenAcks.add(eventId);
        if (!isInitial) {
          onDelta({ kind: "event-acked", anchor: null, version: 0, initial: false,
                    event_id: eventId });
        }
      }
    } catch (e) {
      console.warn("poll failed", e);
    } finally {
      polling = false;
      if (timer) clearTimeout(timer);
    }
  }

  function startPolling() {
    if (usingPoll || ended) return;
    usingPoll = true;
    pollOnce();
    pollTimer = setInterval(pollOnce, pollIntervalMs);
  }

  function stopPolling() {
    usingPoll = false;
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }

  // ── Selection and composer ──────────────────────────────────────────
  // A client marks its commentable regions; the runtime owns what happens
  // when one is clicked. It never decides what the region CONTAINS -- on a
  // delta it hands the anchor back and the client re-fetches and redraws.
  let composerEl = null;
  // What was typed for an anchor and not sent: closing the box keeps it.
  const drafts = {};

  function closeComposer() {
    if (composerEl) { composerEl.remove(); composerEl = null; }
  }

  function openComposer(anchor, anchorEl) {
    closeComposer();

    const panel = document.createElement("div");
    panel.className = "wc-composer";
    panel.setAttribute("data-wc-composer", anchor);

    const textarea = document.createElement("textarea");
    textarea.className = "wc-composer-text";
    textarea.placeholder = "Comment on this...";
    textarea.setAttribute("aria-label", "Comment on this");
    const draft = drafts[anchor] || (drafts[anchor] = { text: "", images: [] });
    textarea.value = draft.text;
    textarea.addEventListener("input", () => { draft.text = textarea.value; });
    panel.appendChild(textarea);

    const problem = document.createElement("p");
    problem.className = "wc-composer-problem";
    problem.setAttribute("role", "alert");
    const images = draft.images;
    const uploads = [];
    textarea.addEventListener("paste", (ev) => {
      const clip = ev.clipboardData ? Array.from(ev.clipboardData.items) : [];
      for (const it of clip) {
        if (it.type && it.type.indexOf("image/") === 0) {
          ev.preventDefault();
          const blob = it.getAsFile();
          uploads.push(api.pasteImage(blob).then((ref) => images.push(ref)).catch((e) => {
            console.warn("paste image failed", e);
            problem.textContent = "The image was not added. Paste it again.";
          }));
        }
      }
    });

    const actions = document.createElement("div");
    actions.className = "wc-composer-actions";

    const submitBtn = document.createElement("button");
    submitBtn.type = "button";
    submitBtn.textContent = "Comment";
    submitBtn.addEventListener("click", async () => {
      const text = textarea.value.trim();
      if (!text) return;
      submitBtn.disabled = true;
      problem.textContent = "";
      try {
        await Promise.all(uploads);
        await api.submit({ anchor, text, images });
        if (drafts[anchor] === draft) delete drafts[anchor];
        if (composerEl === panel) closeComposer();
      } catch (e) {
        console.warn("submit failed", e);
        problem.textContent = "The comment was not sent. Try again.";
        submitBtn.disabled = false;
      }
    });

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.textContent = "Cancel";
    cancelBtn.addEventListener("click", () => { delete drafts[anchor]; closeComposer(); });

    actions.appendChild(submitBtn);
    actions.appendChild(cancelBtn);
    panel.appendChild(actions);
    panel.appendChild(problem);

    (anchorEl.parentNode || document.body).insertBefore(panel, anchorEl.nextSibling);
    composerEl = panel;
    textarea.focus();
  }

  // Event delegation on a root, not a listener per element -- a client may
  // add regions after load, and this must still catch them.
  function bindSelection(root) {
    (root || document).addEventListener("click", (ev) => {
      if (composerEl && composerEl.contains(ev.target)) return;
      const el = ev.target.closest("[data-wc-anchor]");
      if (!el || !writable) return;
      openComposer(el.getAttribute("data-wc-anchor"), el);
    });
  }

  window.WebCompanion = {
    api,
    get writable() { return writable; },
    resolveWritable,
    init({ onDelta: handler, root } = {}) {
      onDelta = handler || (() => {});
      bindSelection(root);
      window.addEventListener("hashchange", () => { if (takeToken()) resolveWritable(); });
      // Deliberately not awaited, and it no longer settles in one attempt:
      // it keeps asking until the daemon answers. Live updates must not
      // wait behind that -- reading is what a shared link is for -- and the
      // stream is started first on purpose, because `writable` gates only
      // the controls and starts out false.
      resolveWritable();
      startStream();
    },
  };
})();
