# webcompanion

## The service runs a frozen copy

The CLI is an editable install (`uv tool install -e`), so it runs this checkout's code as soon as a file is saved. The launchd service runs `~/.local/share/webcompanion/webcompanion.pyz`, a zipapp that only `webcompanion install-service` rebuilds. Between the two, routes added in the source answer 404 from the daemon, and `webcompanion status` prints `build: daemon X / cli Y` with two different ids.

`githooks/refresh-service` compares those ids and runs `install-service` in the background when they differ (log: `~/.claude/webcompanion/refresh-service.log`). The post-commit, post-merge, post-rewrite and post-checkout hooks call it. In a fresh clone, link them with `githooks/install`. Edits that are saved but not committed do not trigger it: run `githooks/refresh-service` by hand to test them against the daemon.

## What the skills load from the package

Several Claude Code skills (the plugins of the author's Claude Code marketplace) import code from here rather than reaching into each other's folders: `webcompanion.visuals` (the drawing code), `webcompanion.canvas` (the canvas engine and its page files, and `canvas.answer`: how a Claude session attaches to any canvas and answers what its person sends), `webcompanion.spotlight` (a spotlight spec's checks), `webcompanion.shared` (page files such as `vz.css`, the fonts, `wc-boot.js`) and `webcompanion.testing` (the node DOM stand-in). The daemon serves any file of `shared/static/` under a session's `assets/<name>` when the session's own static folder has no such file (`_get_shared_asset` in `server.py`). A change to any of these is a release: bump `version` in `pyproject.toml`, add it to `CHANGELOG.md`, tag `vX.Y.Z`; the skills then raise their `webcompanion>=` floor.

New package data needs a line in `[tool.setuptools.package-data]` of `pyproject.toml` and in `MANIFEST.in`, or the wheel leaves it out.
