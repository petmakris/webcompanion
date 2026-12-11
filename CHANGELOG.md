# Changelog

## 1.6.1

1.6.0 was tagged but never published: the package still said 1.5.3, and the release's version test stopped it.

## 1.6.0

- A canvas group can ask one question: `question` and `options` (each `id`, `name`, one-line `why`; `now` marks today's
  look), and each of its boards names its `option` and `row`. The page draws it as a compare grid: one column per option
  with its name, why and a Pick button, the boards of one row side by side. A pick is an ordinary comment on the column's
  first board ("Picked “<name>” for: <question>", then the person's note), so Send, `pending` and `reply` carry it
  unchanged; one pick a question, picking again replaces it. Groups without `question` draw as before.
- A board's title wraps onto a second line instead of being cut.
- A collapsed group keeps a short panel with a strip of its first boards.

## 1.5.3

- 1.5.2's toolbar broke on a canvas with no shots (nodes, a depth outline, a brief): the First screen / Whole page switch
  read their boards' shots. It reads none now.

## 1.5.2

- A canvas has a First screen / Whole page switch in its toolbar whenever a shot is taller than its first screen. Whole page
  draws every shot at its full length (a board is as tall as its tallest shot), so every comment's pin shows; First screen is
  the old view. The manifest's `fit` ("screen", the default, or "page") says how a canvas starts; the person's pick is kept
  per canvas. The build makes whole-image thumbnails (`fullThumbs`) for each tall shot.

## 1.5.1

1.5.0 was tagged but never published: one of its tests read this machine's real sessions and failed in the release build.

Any canvas can be answered, not only a journey's:

- `webcompanion-canvas list | attach | watch | pending | event | comment | reply | ack | status` answer any canvas built with a
  `session`, by its slug (`webcompanion.canvas.answer`). A build records the canvas in `~/.local/state/webcompanion/canvases/<slug>/`
  (`WEBCOMPANION_CANVAS_STATE` moves it) and writes `canvas-boards.json` beside the page, so a session finds each comment's images.
- The page's "attach" command comes from the build: the manifest's `session.attach`, else `/journey <slug>` for kind `journey` and
  `/canvas attach <slug>` for any other kind. It was always `/journey <slug>`.
- `webcompanion-journey` attaches, watches, replies and acks through the same code; its commands and files are unchanged.
  `webcompanion.journey.store` moved to `webcompanion.canvas.store` (the old name still imports).

Changes a client may notice:

- A request under a host name that is not this computer's is refused with 403, unless it carries the write token: a website that pointed
  its own name at 127.0.0.1 could act as the owner. `localhost`, IP addresses, the computer's own name and its `@devdomains` name pass;
  `allowed_hosts` in `config.json` adds others.
- A comment sent to a session that has ended is refused with 409 and a reason; it used to answer 202 and nobody read it.
- `retention_days` and `idle_expiry_hours` of zero or less mean off; zero used to delete or finish every session.
- An item deleted and put again gets a version it never had, not 1 again, so a page that polls shows the new text.
- A body that is not valid JSON is always 400. A body that is too large, chunked or never arrives is 413, 411 or 408, and an error inside the
  daemon is 500 with a reason; these dropped the connection, or stored an empty item.
- Documents that drew something broken are now refused by name: a depth document whose root has no scene, a node that opens an alias of an alias,
  an svg with a hidden handler or a `javascript:` link, a bar chart whose unit leaves no room for the bars.

Fixed in the daemon:

- Security: the body of a refused cross-site POST was run as a second request, with the owner's rights.
- An unread body, or the body of an earlier finish on the same connection, no longer corrupts the next request.
- Connections close after `session-ended`, and a silent connection after 300 s; a client that leaves no longer fills the log.
- A write that lands while a stream opens, and an ack just before the end, reach the page.
- Two pages ending a session at once wake Claude once; two mounts registered at once are both kept; `supersede` leaves ended sessions alone.
- A session forgotten, or removed by another process, does not come back; one that lost its meta keeps its kind; one that lost an empty folder stays in the list.
- A registry, config, version chain, thread, item or marker file that is damaged or not UTF-8 no longer stops the daemon or hides the rest.
- A version chain that cannot be read is an error, no longer every item back at version 1.
- A queued question or an ack counts as activity, so its session is not finished minutes later.
- Retention deletes only a session's own folder, and the stray sweep never deletes one that still holds items or comments.
- `bind: "::1"` works, for the daemon and for every command.
- `POST /api/open` reads `key`: a relative file is taken from that session's folder.
- A reply to a damaged thread never replaces it, and a thread started again after a delete never repeats a version.
- An upload cut off half way is not saved as a picture; a full disk is said so.
- Pages and scripts are checked again after an upgrade, and text files say they are UTF-8.
- A speech request no longer hangs on a child of `claude` that keeps the pipe open.
- A page opened by a slug that several kinds share loads; a title cut inside an emoji has a page.

Fixed in the commands:

- A machine with `http_proxy` set no longer sends daemon calls, and the write token, to the proxy.
- Another server on the port, a garbage answer, a mistyped sid or a file that is not UTF-8 gives a message, not a traceback.
- The skills' API reads the daemon's port, address and shared password as the daemon does.
- `install-service`: a home folder with a space works, a failed build leaves the working copy, the zipapp passes the exit code, `--help` only helps.
- `uninstall`, `status` and `doctor` report what is there: a file that stayed, a daemon of another contract, an unreadable config, a missing zipapp.
- `migrate` survives a bad session id or file, and treats a slow daemon as running.
- `watch` survives a session forgotten under it, and prints DROPPED at once.

Fixed in the pages:

- The page goes back to its live stream after the daemon restarts, and reports what changed while it was down.
- A half-written, unsent or uploading comment is never lost, and a failed one says so; this holds on the canvas too, also with two tabs.
- The canvas, the session list, the drawing pad and stepped diagrams work with the keyboard and a screen reader, and survive a malformed link.
- A canvas reply from a machine whose clock is behind is not lost.

Fixed in the drawing code:

- Greek and other letters are measured, not guessed; labels, titles, notes and bands stay on the canvas.
- A malformed flowchart, map, sequence, spotlight, canvas or depth document is refused by name instead of crashing.
- A large flowchart draws in seconds; a damaged layout cache entry is drawn again.
- Pictures on a board never share a thumbnail, keep their proportions, and may have `#` or `?` in the file name.
- Spotlights with Greek titles get their own ids; checking a spec twice no longer moves its boxes twice.

## 1.4.0

- `webcompanion-journey`: the journey canvas tool, moved here from glasshouse's `journey.py`, with its verbs, arguments and exit codes
  (`apps`, `register`, `archive`, `ensure`, `link`, `attach`, `watch`, `pending`, `batches`, `event`, `comment`, `reply`, `progress`, `ack`, `rerun`, `purge`, ...; `--help` lists them).
  A canvas on another machine is reached by running `~/.local/bin/webcompanion-journey` there over ssh (config `remote_journey` overrides; `remote_python` prefixes a python).
  `webcompanion.journey.store` is its comment-store fold.

## 1.3.0

- `webcompanion-canvas`: the canvas engine's command line, moved here from glasshouse's `tools/canvas.py`.
  Subcommands `check MANIFEST [--layout]`, `build MANIFEST --out DIR`, `outline`, `template` and `nodes-check`
  (the real-browser check of a canvas of nodes; it needs `playwright`), with the arguments and exit codes the script had.
  Run it as `uv run --with webcompanion webcompanion-canvas ...`. Pillow is now the package's one dependency; the daemon still imports only the standard library.
- `shared/static/backdrop.min.css` names only the package and version it is (`@petmakris/backdrop` 0.3.0, not yet on npm), no checkout path.

## 1.2.1

- `webcompanion.__version__` now says the release it is in (1.2.0 shipped saying 1.1.0), and a test holds it to `pyproject.toml`.

## 1.2.0

- Shared code that several Claude Code skills used to reach for in each other's folders now ships in the
  package, so a skill imports or loads it and no skill reaches into another's folder:
  - `webcompanion.visuals`: the drawing code (maps, lane sequences, flowcharts, bars, graphs) with ELK and the font metrics.
  - `webcompanion.canvas`: the canvas engine (build, check, the depth documents) and its page files.
  - `webcompanion.spotlight`: a spotlight's spec checks and normal form.
  - `webcompanion.shared`: the page files (`vz.css`, fonts, `wc-boot.js` and the rest). The daemon serves any of them
    under `/s/{sid}/assets/<name>` when the session's own static folder has no such file, so a page keeps its
    relative links. `webcompanion.testing.DOM_SHIM` is the node DOM stand-in the skills' page tests share.
- `webcompanion.atomic.write_text_atomic` takes `mode` (default owner-only) and `encoding`.
- CI: the Python 3.9 job runs on `ubuntu-24.04`, since `ubuntu-latest` no longer carries 3.9, and the one test that reads `pyproject.toml` with `tomllib` skips below 3.11.


## 1.1.0

- `webcompanion.api`: the function-style client Claude Code skills use
  (`request`, `create_or_attach`, `put_items`, `wake_to`, `run_cli`, ...) with
  the `DaemonError` hierarchy, so a skill no longer carries its own copy of the
  client. Run a skill under `uv run --with 'webcompanion>=1.1'` or a PEP 723
  `# /// script` header. Standard library only, like the rest of the package.
- `webcompanion.devdomains.webcompanion_url`: the daemon's public address from
  `@devdomains url webcompanion`.
- Mounts: `POST /s/{sid}/api/mounts` registers a named directory inside the
  session's `cwd`, and `GET /s/{sid}/mounts/<name>/<relpath>` serves it from
  disk with `Cache-Control: no-store`. Additive; the contract stays 1.
- This is the first release since 1.0.0, so it also carries the asset routes,
  the wake-by-message route (`/s/{sid}/api/wake-to`) and the session web app
  manifest that the tree gained meanwhile; `git log v1.0.0..v1.1.0` lists them.

## 1.0.0

First release. `webcompanion` replaces five separate per-skill local HTTP
servers (`annotate`, `deck`, `dataflow`, `walkthrough`,
`interactive_review`) with one standalone, standard-library-only package
and always-on daemon.

- Daemon: one threaded HTTP server on loopback, `kind`-namespaced sessions,
  addressable items with derived versions, comment threads, an event
  queue, and SSE streaming (`item-changed`, `thread-changed`,
  `thread-deleted`, `session-ended`, `heartbeat`) — see
  [`docs/contract.md`](docs/contract.md) for the full route table.
- Contract versioning via `X-WebCompanion-Contract`, answered `426` on a
  mismatch naming which side is old; a missing header is tolerated.
- Ownership model: loopback-by-construction plus a durable write token,
  with `Sec-Fetch-Site`/`Origin` checks against a malicious same-machine
  page.
- Code anchors: an item's `code` references are resolved fresh on every
  read against the client's own working tree, never cached stale.
- CLI: `serve`, `push`, `update`, `end`, `watch`, `install-service`,
  `status`, `doctor`, `migrate`. Every command reports one of three
  diagnoses on failure — not installed, installed but not answering, or a
  contract mismatch — and never starts the daemon itself.
- `install-service` ships the daemon as a zipapp run via
  `/usr/bin/env python3`, specifically so the service never binds to a
  virtualenv interpreter that a later Homebrew/OS upgrade can retire.
- `doctor` reports the interpreter running `doctor` and the interpreter
  the service's minimal `PATH` actually resolves separately, since they
  can (and, on the machine this was built on, do) differ.
- `migrate` moves workspaces out of the five old per-skill roots into the
  new single workspace root: `--dry-run` (default) only prints, `--into
  DIR` rehearses by copying with every source left untouched, `--apply`
  performs the real move. Crash-safe: a kill between moving a workspace's
  files and registering it is recovered on the next run rather than left
  orphaned or silently marked done.
- Zero runtime dependencies (`project.dependencies = []`, enforced by CI).
  Requires Python 3.9+, macOS or Linux only (`threads.py` uses `fcntl`).
