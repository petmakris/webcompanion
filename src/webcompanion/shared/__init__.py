"""Page files that more than one Claude Code skill loads (fonts, `vz.css`, `wc-boot.js`, ...).

They live in `static/` beside this file. The daemon serves any of them under a session's
`assets/<name>` when the session's own static folder has no such file, so a skill's page keeps
its relative links and carries no copy; a skill that builds a page in Python reads one with
`read_static`. `webcompanion.testing.DOM_SHIM` is the node DOM stand-in the skills' page tests share.
"""
from __future__ import annotations

from pathlib import Path

STATIC = Path(__file__).resolve().parent / "static"


def static_path(name: str) -> Path:
    """The file `name` (a relative path such as `fonts/Inter-Variable.woff2`) in `static/`."""
    if "\0" in name:   # no such file on any system, and resolve() raises ValueError on it
        raise FileNotFoundError(name)
    p = (STATIC / name).resolve()
    if not p.is_relative_to(STATIC) or not p.is_file():
        raise FileNotFoundError(name)
    return p


def read_static(name: str) -> str:
    return static_path(name).read_text(encoding="utf-8")
