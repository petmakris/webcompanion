"""Server-derived per-anchor version chains.

An item's version is never something a client writes. It is computed by
hashing the item's canonical JSON body and comparing against a per-anchor
hash chain in a sidecar file; the reported version is the chain's length, a
value that can only grow when content actually changes.

This kills two failure modes at once: a client rewriting unrelated items
bumps their versions for no reason, and byte-churn that changes nothing
visible bumps versions anyway. The daemon cannot filter cosmetic noise the
way annotate's version of this module did — it does not know that a body
contains markdown, or HTML, or a diagram spec — so normalisation belongs in
whichever client understands the format. Canonical JSON is the part that is
genuinely generic: key order is not a content change.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
from pathlib import Path
from typing import Any

from webcompanion.atomic import write_text_atomic


#: Stands in a chain for "the item was deleted here". No body hashes to it.
_GONE = ""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def body_hash(body: dict) -> str:
    h = hashlib.sha1()
    h.update(_canonical_json(body).encode("utf-8"))
    return h.hexdigest()


def _load_chain(path: Path) -> dict[str, list[str]]:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        # Any other OSError (a full file table, a permission) is let through:
        # an empty chain would be written back, and set every item to version 1.
        return {}
    if not isinstance(raw, dict):
        return {}
    return {
        k: list(v) for k, v in raw.items()
        if isinstance(k, str) and isinstance(v, list) and all(isinstance(x, str) for x in v)
    }


@contextlib.contextmanager
def chain_lock(chain_path: Path):
    """Hold the exclusive flock on the chain's sidecar lock file.

    flock is per open file description, so taking it twice in one process
    (even on the same path) deadlocks. A caller that already holds this lock
    must call `derive_versions_locked`, never `derive_versions`.
    """
    lock_path = Path(str(chain_path) + ".lock")
    with open(lock_path, "a") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def derive_versions(chain_path: Path, bodies: dict[str, dict]) -> dict[str, int]:
    """Return {anchor: version} for `bodies`, growing the chain where content
    changed. An anchor no longer present keeps its chain, with an empty hash
    at its end: put again, it gets a version nobody has seen, and a page that
    looks only at versions shows the new body.

    Concurrent calls converge: both read the same tail, both append the same
    hash, and last-writer-wins leaves identical state.
    """
    with chain_lock(Path(chain_path)):
        return derive_versions_locked(chain_path, bodies)


def derive_versions_locked(chain_path: Path, bodies: dict[str, dict]) -> dict[str, int]:
    """derive_versions without taking the lock: the caller holds `chain_lock`."""
    chain_path = Path(chain_path)
    chain = _load_chain(chain_path)
    changed = False

    for anchor, history in chain.items():
        if anchor not in bodies and history and history[-1] != _GONE:
            history.append(_GONE)
            changed = True

    for anchor, body in bodies.items():
        if not isinstance(anchor, str):
            continue
        h = body_hash(body if isinstance(body, dict) else {"_": body})
        history = chain.setdefault(anchor, [])
        if not history or history[-1] != h:
            history.append(h)
            changed = True

    if changed:
        write_text_atomic(chain_path, json.dumps(chain, indent=2))

    return {a: len(chain[a]) for a in bodies if isinstance(a, str)}
