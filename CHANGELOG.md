# Changelog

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
