"""Reaching the open app's engine from outside the app (specs/13-one-engine.md).

There is one engine: the one the app starts. It listens on a local socket
while it runs; the MCP server and the command line send it the same commands
the app does, one JSON line each way.
"""

import hashlib
import json
import os
import socket
from pathlib import Path

NOT_OPEN = "Distaph isn't open. Open the Distaph app to let assistants use your library."
NOT_OPEN_CLI = "Distaph isn't open. Open the Distaph app, then try again."
CLOSED = "Distaph was closed before it finished."

# Where a request comes from. Only assistants are checked against the
# Assistants switch.
ASSISTANT = "assistant"
COMMAND_LINE = "command line"
ORIGINS = {ASSISTANT, COMMAND_LINE}

SUN_PATH_MAX = 103  # macOS: 104 bytes including the final NUL


class EngineUnavailable(RuntimeError):
    """No engine is running for this library (the app isn't open)."""


class EngineRefused(RuntimeError):
    """The engine answered with an error: its sentence, as the app shows it."""


def run_dir() -> Path:
    env = os.environ.get("DISTAPH_RUN_DIR")
    return Path(env).expanduser() if env else Path("~/.config/distaph/run").expanduser()


def socket_path(cfg) -> Path:
    """The engine's socket for this library: a short fingerprint of the
    library folder, because socket paths are limited to 104 characters."""
    root = os.path.realpath(cfg["_root"])
    p = run_dir() / (hashlib.sha256(root.encode()).hexdigest()[:16] + ".sock")
    if len(str(p).encode()) > SUN_PATH_MAX:
        raise RuntimeError(f"the folder for Distaph's socket is too deep: {p.parent} "
                           "(set DISTAPH_RUN_DIR to a shorter folder)")
    return p


def exchange(s: socket.socket, msg: dict) -> dict:
    """Send one request on a connected socket and read its answer. If the
    engine stops first (the app quit), say so."""
    try:
        s.sendall(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(1 << 16)
            if not chunk:
                raise EngineUnavailable(CLOSED)
            buf += chunk
    except (BrokenPipeError, ConnectionResetError):
        raise EngineUnavailable(CLOSED)
    return json.loads(buf.split(b"\n", 1)[0])


def call(cfg, cmd: str, args: dict | None = None, *, origin: str,
         not_open: str = NOT_OPEN, timeout: float | None = None):
    """Send one command to the open app's engine and return its result."""
    path = socket_path(cfg)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        try:
            s.connect(str(path))
        except (FileNotFoundError, ConnectionRefusedError):
            raise EngineUnavailable(not_open)
        reply = exchange(s, {"id": 1, "cmd": cmd, "args": args or {}, "from": origin})
    finally:
        s.close()
    if not reply.get("ok"):
        raise EngineRefused(reply.get("error") or "Something went wrong in Distaph.")
    return reply.get("result")
