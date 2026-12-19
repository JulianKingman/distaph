"""AI assistants and the library (specs/11-mcp-server.md): the on/off switch,
connecting Distaph's MCP server to the assistants installed on this Mac,
and which servers are running right now.

The switch is per library ([assistants] enabled in distaph.toml) and off
until you turn it on. Connecting writes to each assistant's own MCP
settings, using that assistant's own command where it has one.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from common import APP_ROOT, state_dir

SERVER_NAME = "distaph"
ASSISTANTS_BLOCK_RE = re.compile(r"(?ms)^\[assistants\]\n.*?(?=^\[|\Z)")
HOME = Path.home()
CLAUDE_CODE_CONFIG = HOME / ".claude.json"
CLAUDE_DESKTOP_APP = Path("/Applications/Claude.app")
CLAUDE_DESKTOP_CONFIG = HOME / "Library/Application Support/Claude/claude_desktop_config.json"
# Apps opened from Finder (and the assistants they start) get a minimal PATH.
EXTRA_PATH = [str(HOME / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"]

OFF_MESSAGE = ("Distaph has assistants switched off for this library. Turn it on in "
               "Distaph › Settings › Assistants.")


# ------------------------------------------------------------------ switch

def enabled(cfg) -> bool:
    return bool(cfg.get("assistants", {}).get("enabled", False))


def set_enabled(cfg, on: bool) -> None:
    """Rewrite the [assistants] table; everything else in the file is kept."""
    path = Path(cfg["_path"])
    text = ASSISTANTS_BLOCK_RE.sub("", path.read_text(encoding="utf-8")).rstrip("\n") + "\n"
    block = ("\n# AI assistants (Claude Code, Codex, …) may use this library through\n"
             "# Distaph's MCP server. Settings > Assistants.\n"
             f"[assistants]\nenabled = {'true' if on else 'false'}\n")
    # Keep it ahead of [[sources]] so the sources block stays last in the file.
    m = re.search(r"(?m)^\[\[sources\]\]", text)
    if m:
        text = text[:m.start()].rstrip("\n") + "\n" + block + "\n" + text[m.start():]
    else:
        text += block
    path.write_text(text, encoding="utf-8")


# ----------------------------------------------------------------- command

def server_command() -> list[str]:
    """What an assistant runs to start the server. No library is named: the
    server uses the one the app last opened (~/.config/distaph/library).

    uv by its full path, not `distaph mcp`: an assistant may start it with a
    bare PATH (Claude Desktop does), where `python3` is macOS's old one."""
    uv = _which("uv")
    if not uv:
        raise RuntimeError("Distaph needs uv to run its server for assistants. Install it "
                           "with: curl -LsSf https://astral.sh/uv/install.sh | sh")
    return [uv, "run", "--script", "--quiet", str(APP_ROOT / "scripts" / "mcp")]


def command_line() -> str:
    return " ".join(_shell_quote(p) for p in server_command())


def _shell_quote(s: str) -> str:
    return s if re.fullmatch(r"[\w@%+=:,./-]+", s) else "'" + s.replace("'", "'\\''") + "'"


def _which(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for d in EXTRA_PATH:
        p = Path(d) / name
        if p.exists() and os.access(p, os.X_OK):
            return str(p)
    return None


def _run(args: list[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ, PATH=os.pathsep.join(EXTRA_PATH + [os.environ.get("PATH", "")]))
    return subprocess.run(args, capture_output=True, text=True, timeout=30, env=env)


def _check(r: subprocess.CompletedProcess, what: str) -> None:
    if r.returncode != 0:
        detail = (r.stderr or r.stdout).strip().splitlines()
        raise RuntimeError(f"{what} failed: {detail[-1] if detail else f'exit {r.returncode}'}")


# --------------------------------------------------------------- assistants

def _claude_code_connected() -> bool:
    if not CLAUDE_CODE_CONFIG.exists():
        return False
    try:
        data = json.loads(CLAUDE_CODE_CONFIG.read_text())
    except ValueError:
        return False
    return SERVER_NAME in (data.get("mcpServers") or {})


def _codex_connected(exe: str) -> bool:
    r = _run([exe, "mcp", "list", "--json"])
    _check(r, "codex mcp list")
    return any(s.get("name") == SERVER_NAME for s in json.loads(r.stdout or "[]"))


def _desktop_config() -> dict:
    if not CLAUDE_DESKTOP_CONFIG.exists():
        return {}
    return json.loads(CLAUDE_DESKTOP_CONFIG.read_text() or "{}")


def _write_desktop_config(data: dict) -> None:
    CLAUDE_DESKTOP_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    tmp = CLAUDE_DESKTOP_CONFIG.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(CLAUDE_DESKTOP_CONFIG)


def clients() -> list[dict]:
    """The assistants Distaph knows how to connect, and whether each is
    installed and connected."""
    out = []

    claude = _which("claude")
    out.append({"id": "claude-code", "name": "Claude Code", "installed": bool(claude),
                "connected": bool(claude) and _claude_code_connected(), "note": None})

    codex = _which("codex")
    entry = {"id": "codex", "name": "Codex", "installed": bool(codex),
             "connected": False, "note": None}
    if codex:
        try:
            entry["connected"] = _codex_connected(codex)
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
            entry["note"] = f"Couldn't ask Codex: {e}"
    out.append(entry)

    entry = {"id": "claude-desktop", "name": "Claude Desktop",
             "installed": CLAUDE_DESKTOP_APP.exists(), "connected": False,
             "note": "Quit and reopen Claude Desktop after connecting."}
    if entry["installed"]:
        try:
            entry["connected"] = SERVER_NAME in (_desktop_config().get("mcpServers") or {})
        except ValueError as e:
            entry["note"] = f"Claude Desktop's settings file couldn't be read: {e}"
    out.append(entry)
    return out


def connect(client: str) -> None:
    cmd = server_command()
    if client == "claude-code":
        exe = _which("claude") or _missing("Claude Code")
        _run([exe, "mcp", "remove", "--scope", "user", SERVER_NAME])  # replace a stale one
        _check(_run([exe, "mcp", "add", "--scope", "user", SERVER_NAME, "--", *cmd]),
               "claude mcp add")
    elif client == "codex":
        exe = _which("codex") or _missing("Codex")
        if _codex_connected(exe):
            _check(_run([exe, "mcp", "remove", SERVER_NAME]), "codex mcp remove")
        _check(_run([exe, "mcp", "add", SERVER_NAME, "--", *cmd]), "codex mcp add")
    elif client == "claude-desktop":
        if not CLAUDE_DESKTOP_APP.exists():
            _missing("Claude Desktop")
        data = _desktop_config()
        data.setdefault("mcpServers", {})[SERVER_NAME] = {"command": cmd[0], "args": cmd[1:]}
        _write_desktop_config(data)
    else:
        raise ValueError(f"unknown assistant {client!r}")


def disconnect(client: str) -> None:
    if client == "claude-code":
        exe = _which("claude") or _missing("Claude Code")
        _check(_run([exe, "mcp", "remove", "--scope", "user", SERVER_NAME]),
               "claude mcp remove")
    elif client == "codex":
        exe = _which("codex") or _missing("Codex")
        _check(_run([exe, "mcp", "remove", SERVER_NAME]), "codex mcp remove")
    elif client == "claude-desktop":
        data = _desktop_config()
        if (data.get("mcpServers") or {}).pop(SERVER_NAME, None) is not None:
            _write_desktop_config(data)
    else:
        raise ValueError(f"unknown assistant {client!r}")


def _missing(name: str):
    raise RuntimeError(f"{name} isn't installed on this Mac.")


# ------------------------------------------------------------ in use now

def _sessions_dir(cfg) -> Path:
    d = state_dir(cfg) / "mcp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def register_session(cfg, started: str) -> Path:
    p = _sessions_dir(cfg) / f"{os.getpid()}.json"
    p.write_text(json.dumps({"pid": os.getpid(), "started": started, "client": None}))
    return p


def name_session(path: Path, client: str | None) -> None:
    """Record which assistant this server is talking to, once it says."""
    if not client or not path.exists():
        return
    data = json.loads(path.read_text())
    if data.get("client") != client:
        data["client"] = client
        path.write_text(json.dumps(data))


def sessions(cfg) -> list[dict]:
    """Servers running now for this library. Files left by a server that
    died are cleared away."""
    from engine.jobs import pid_alive
    out = []
    for p in sorted(_sessions_dir(cfg).glob("*.json")):
        try:
            data = json.loads(p.read_text())
        except (ValueError, OSError):
            continue
        if pid_alive(int(data.get("pid", 0))):
            out.append(data)
        else:
            p.unlink(missing_ok=True)
    return out


def status(cfg) -> dict:
    try:
        command, problem = command_line(), None
    except RuntimeError as e:
        command, problem = None, str(e)
    return {"enabled": enabled(cfg), "command": command, "problem": problem,
            "clients": clients(), "sessions": sessions(cfg)}
