"""Which names this computer answers to.

A website can point its own name at 127.0.0.1 (DNS rebinding). Its page then
reaches the daemon from loopback, with an Origin that agrees with the Host, and
would pass for the owner. The browser cannot hide the name it used, so a
request is taken only under a name known to be this computer's.
"""
from __future__ import annotations

import ipaddress
import os
import shutil
import socket
import threading
import time
from urllib.parse import urlsplit

from webcompanion import devdomains

# How soon an empty answer from devdomains is asked for again.
RETRY_SECONDS = 10.0

# A service's PATH is /usr/bin:/bin, which holds neither `@devdomains` nor the
# node it runs. These are where they install.
_TOOL_FOLDERS = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin")


def _name(host: str) -> str:
    """The bare name in a Host header or a URL, or "" when there is none."""
    try:
        name = urlsplit(host if "://" in host else f"//{host}").hostname or ""
    except ValueError:  # unbalanced brackets
        return ""
    return name[:-1] if name.endswith(".") else name


def _is_address(name: str) -> bool:
    try:
        ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        return False
    return True


def _own_names() -> set[str]:
    full = socket.gethostname().lower()
    short = full.split(".", 1)[0]
    return {full, short, f"{short}.local"} if short else set()


def devdomains_lookup() -> str:
    """The daemon's `@devdomains` address, or ""."""
    folders = [os.path.expanduser(f) for f in _TOOL_FOLDERS]
    path = os.pathsep.join([os.environ.get("PATH", os.defpath), *folders])
    tool = shutil.which("@devdomains", path=path)
    return devdomains.webcompanion_url(tool, env={**os.environ, "PATH": path}) if tool else ""


class KnownHosts:
    """The names a request may come in under.

    The devdomains name is asked for only when a name is not known otherwise:
    the answer is kept, and an empty one is asked for again after a while."""

    def __init__(self, allowed=(), lookup=devdomains_lookup, clock=time.monotonic):
        self._allowed = {_name(h.strip()) for h in allowed} - {""}
        self._lookup = lookup
        self._clock = clock
        self._lock = threading.Lock()
        self._devdomains = ""
        self._asked_at: float | None = None

    def _devdomains_name(self) -> str:
        with self._lock:
            if not self._devdomains and (self._asked_at is None
                                         or self._clock() - self._asked_at >= RETRY_SECONDS):
                self._devdomains = _name(self._lookup())
                self._asked_at = self._clock()
            return self._devdomains

    def admits(self, host: str) -> bool:
        """Whether `host`, a Host header, is this computer. No Host at all is:
        a browser always sends one."""
        if not host:
            return True
        name = _name(host)
        if not name:
            return False
        return (name == "localhost" or name.endswith(".localhost") or _is_address(name)
                or name in _own_names() or name in self._allowed
                or name == self._devdomains_name())
