"""Settings: sources, models and how Claude is connected. Edits keep the
comments in distaph.toml."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from common import resolve_path, sources

MODEL_ROLES = [
    ("whisper", "Transcription", "Turns speech into text (Whisper, run on this Mac)."),
    ("vlm", "Frames and projects",
     "Describes what's on screen and suggests projects (Qwen2.5-VL, run on this Mac)."),
    ("embedder", "Search", "Makes what's said and seen searchable (run on this Mac)."),
]


def hf_cache_dir(repo: str) -> Path:
    hub = Path(os.environ.get("HF_HOME", "~/.cache/huggingface")).expanduser() / "hub"
    return hub / ("models--" + repo.replace("/", "--"))


def dir_size(p: Path) -> int:
    total = 0
    for root, _, files in os.walk(p):
        for f in files:
            fp = Path(root) / f
            if not fp.is_symlink():
                try:
                    total += fp.stat().st_size
                except OSError:
                    pass
    return total


def models(cfg) -> list[dict]:
    out = []
    for key, label, about in MODEL_ROLES:
        repo = cfg.get("models", {}).get(key)
        d = hf_cache_dir(repo) if repo else None
        installed = bool(d and (d / "snapshots").is_dir()
                         and any((d / "snapshots").iterdir()))
        partial = bool(d and d.is_dir() and not installed)
        out.append({"role": key, "label": label, "about": about, "repo": repo,
                    "installed": installed, "partial": partial,
                    "size_bytes": dir_size(d) if d and d.is_dir() else 0})
    return out


def claude_status() -> dict:
    exe = shutil.which("claude") or next(
        (p for p in (Path.home() / ".local/bin/claude", Path("/opt/homebrew/bin/claude"),
                     Path("/usr/local/bin/claude")) if p.exists()), None)
    if not exe:
        return {"installed": False, "signed_in": False, "path": None}
    try:
        r = subprocess.run([str(exe), "auth", "status"], capture_output=True, text=True,
                           timeout=15)
        info = json.loads(r.stdout)
        return {"installed": True, "path": str(exe), "signed_in": bool(info.get("loggedIn")),
                "method": info.get("authMethod")}
    except (subprocess.TimeoutExpired, ValueError, OSError) as e:
        return {"installed": True, "path": str(exe), "signed_in": False,
                "problem": f"couldn't check: {e}"}


# ------------------------------------------------------------------ toml edits

SOURCE_BLOCK_RE = re.compile(r"(?ms)^\[\[sources\]\]\n.*?(?=^\[|\Z)")


def _toml_str(s: str) -> str:
    return json.dumps(s)


def write_sources(cfg, entries: list[dict]) -> None:
    """Rewrite the [[sources]] tables; everything else in the file is kept."""
    path = Path(cfg["_path"])
    text = path.read_text(encoding="utf-8")
    text = SOURCE_BLOCK_RE.sub("", text).rstrip("\n") + "\n"
    blocks = []
    for e in entries:
        b = f"\n[[sources]]\npath = {_toml_str(e['path'])}\n"
        if e.get("name"):
            b += f"name = {_toml_str(e['name'])}\n"
        blocks.append(b)
    text += "".join(blocks)
    path.write_text(text, encoding="utf-8")


def _raw_sources(cfg) -> list[dict]:
    return [{"path": s["path"], **({"name": s["name"]} if s.get("name") else {})}
            for s in cfg.get("sources", [])]


def add_source(cfg, path: str, name: str | None = None) -> dict:
    p = Path(path).expanduser().resolve()
    if not p.is_dir():
        raise ValueError(f"not a folder: {p}")
    for s in sources(cfg):
        sp = Path(s["path"])
        if sp == p:
            raise ValueError("that folder is already a source")
        if sp in p.parents:
            raise ValueError(f"that folder is already inside the source {s['name']}")
    entries = [e for e in _raw_sources(cfg)
               if p not in resolve_path(cfg, e["path"]).parents]  # absorb nested ones
    entries.append({"path": str(p), **({"name": name} if name else {})})
    write_sources(cfg, entries)
    return {"path": str(p), "name": name or p.name}


def remove_source(cfg, path: str) -> None:
    """Stop watching a folder. Its clips stay in the library (offline)."""
    entries = [e for e in _raw_sources(cfg) if str(resolve_path(cfg, e["path"])) != path]
    if len(entries) == len(cfg.get("sources", [])):
        raise ValueError(f"not a source: {path}")
    write_sources(cfg, entries)


def rename_source(cfg, path: str, name: str) -> None:
    entries = _raw_sources(cfg)
    for e in entries:
        if str(resolve_path(cfg, e["path"])) == path:
            e["name"] = name
            break
    else:
        raise ValueError(f"not a source: {path}")
    write_sources(cfg, entries)


def source_for_drop(cfg, paths: list[str]) -> dict:
    """What a drag and drop means: paths already inside a source are scanned
    there; a dropped folder outside every source becomes a new source; loose
    files outside every source make their folder a source."""
    inside, new_sources = [], []
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        src = next((s for s in sources(cfg)
                    if Path(s["path"]) == p or Path(s["path"]) in p.parents), None)
        if src:
            inside.append(str(p))
        else:
            folder = p if p.is_dir() else p.parent
            if str(folder) not in new_sources:
                new_sources.append(str(folder))
    return {"scan": inside, "new_sources": new_sources}
