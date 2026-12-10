"""Paste-image upload handler. Extracted from annotate/server.py:613-653.

The endpoint is unchanged: POST <session>/api/upload with a raw image body
(Content-Type one of png/jpeg/gif/webp). Saves under dirs["state_dir"]/images/.
"""
from __future__ import annotations

import json
import socket
import uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler


UPLOAD_EXT = {
    "image/png": "png",
    "image/jpeg": "jpg",
    "image/gif": "gif",
    "image/webp": "webp",
}
UPLOAD_MAX_BYTES = 10 * 1024 * 1024

# How long the whole body may take to arrive. A client is free to declare
# 10 MB in Content-Length and then send one byte; `rfile.read(length)` blocks
# until it gets all of it, so with no timeout that client parks a daemon
# thread forever -- and every connected tab and IDE client already holds one
# for the life of its stream. Generous enough for a real paste over
# loopback, finite either way.
UPLOAD_TIMEOUT_SECONDS = 30

# How much of a refused body is read and thrown away before the refusal is
# sent. Closing a connection that still has unread bytes resets it, and the
# browser then shows a network error instead of the reason.
REFUSED_BODY_MAX_BYTES = 64 * 1024 * 1024


def handle(handler: BaseHTTPRequestHandler, dirs: dict) -> None:
    ctype = (handler.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
    ext = UPLOAD_EXT.get(ctype)
    if ext is None:
        _refuse(handler, 415, "unsupported media type")
        return
    length_hdr = handler.headers.get("Content-Length")
    if not length_hdr:
        _refuse(handler, 411, "length required")
        return
    try:
        length = int(length_hdr)
    except ValueError:
        _refuse(handler, 400, "invalid content-length")
        return
    if length <= 0 or length > UPLOAD_MAX_BYTES:
        _refuse(handler, 413, "payload too large")
        return
    body = _read_body(handler, length)
    if body is None:
        _send_text(handler, 408, "request body timed out", close=True)
        return
    if len(body) < length:
        # The connection was lost half way: never keep half a picture.
        _send_text(handler, 400, "the upload ended early", close=True)
        return
    images_dir = Path(dirs["state_dir"]) / "images"
    path = images_dir / f"{uuid.uuid4().hex}.{ext}"
    try:
        images_dir.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
    except OSError as e:
        try:
            path.unlink()
        except OSError:
            pass
        _send_text(handler, 507, f"the image could not be saved ({e.strerror or e.__class__.__name__})")
        return
    body_json = json.dumps({"path": str(path), "size": len(body)})
    data = body_json.encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def _refuse(handler: BaseHTTPRequestHandler, status: int, text: str) -> None:
    """Answer an upload whose body is not wanted, and close the connection.

    The body is still on the wire. Left there on a connection that stays
    open, the browser's next request on it is read out of the image's bytes.
    """
    try:
        left = min(int(handler.headers.get("Content-Length") or 0), REFUSED_BODY_MAX_BYTES)
    except ValueError:
        left = 0
    while left > 0:
        chunk = _read_body(handler, min(left, 64 * 1024))
        if not chunk:
            break
        left -= len(chunk)
    _send_text(handler, status, text, close=True)


def _read_body(handler: BaseHTTPRequestHandler, length: int) -> bytes | None:
    """The declared number of bytes, or None if the client stopped sending.

    The timeout goes on the SOCKET, not on a wrapper around the read: the
    read is what blocks, and only the socket can interrupt it. It is
    restored afterwards so the connection is left exactly as it was found
    for whatever handles it next.
    """
    sock = getattr(handler, "connection", None)
    previous = None
    if sock is not None:
        try:
            previous = sock.gettimeout()
            sock.settimeout(UPLOAD_TIMEOUT_SECONDS)
        except OSError:
            sock = None
    try:
        return handler.rfile.read(length)
    except (socket.timeout, TimeoutError, OSError):
        return None
    finally:
        if sock is not None:
            try:
                sock.settimeout(previous)
            except OSError:
                pass


def images_ok(images, state_dir) -> bool:
    """Every submitted image must point at a file under <state_dir>/images/.

    Paths are minted server-side by handle() above (uuid filename under that
    dir) and echoed back by the client. Validating containment stops a hostile
    or buggy client from naming an arbitrary path (e.g. /etc/passwd) that
    Claude would then be told to read as a 'pasted image'. Empty list is fine.
    """
    if not isinstance(images, list):
        return False
    images_root = (Path(state_dir) / "images").resolve()
    for img in images:
        if not isinstance(img, dict):
            return False
        p = img.get("path")
        if not isinstance(p, str) or not p:
            return False
        try:
            resolved = Path(p).resolve()
            if not resolved.is_relative_to(images_root) or not resolved.is_file():
                return False
        except (OSError, ValueError, RuntimeError):  # RuntimeError: a symlink loop, before 3.13
            return False
    return True


def _send_text(handler: BaseHTTPRequestHandler, status: int, body: str, *, close: bool = False) -> None:
    data = body.encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "text/plain; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    if close:  # send_header also marks the handler to drop the connection
        handler.send_header("Connection", "close")
    handler.end_headers()
    handler.wfile.write(data)
