"""Dropped footage outside the watched folders: watch its folder, or import a
copy (specs/16-drop-and-import.md).

Imported copies go to the imports folder: the one chosen in Settings
([imports] path in distaph.toml), else "Distaph Imports" inside the first
watched folder. Copies are sorted into a folder per day of import and keep
their file names. Nothing is ever moved or deleted from where it came from,
except files the app itself staged in the imports folder's ".incoming".
"""

import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from common import VIDEO_EXTS, resolve_path, source_for, sources
from engine.scan import PACKAGE_SUFFIXES

DEFAULT_NAME = "Distaph Imports"
INCOMING = ".incoming"  # hidden, so a scan never picks up a half-copied file
# Where apps put the copies they write out for a drag (Photos and others).
# A folder there is gone soon after the drop, so it can't be watched.
# DISTAPH_TEMP_ROOTS (":"-separated) replaces the list, for tests, whose own
# folders live there too.
TEMP_ROOTS = ("/private/var/folders/", "/var/folders/", "/private/tmp/", "/tmp/")

IMPORTS_BLOCK_RE = re.compile(r"(?ms)^(?:#[^\n]*\n)*\[imports\]\n.*?(?=^\[|^#|\Z)")


# ------------------------------------------------------------------ the folder

def folder(cfg) -> dict:
    """Where imports go, whether it can be used right now, and why not."""
    chosen = cfg.get("imports", {}).get("path")
    if chosen:
        p = resolve_path(cfg, chosen)
        base = p if p.is_dir() else p.parent
        out = {"path": str(p), "chosen": True, "available": base.is_dir()}
        if not out["available"]:
            out["problem"] = f"The imports folder isn't reachable: {p}. Is its drive connected?"
    else:
        srcs = sources(cfg)
        if not srcs:
            return {"path": None, "chosen": False, "available": False,
                    "problem": "There's no watched folder to import into. Add one, or "
                               "choose an imports folder in Settings."}
        first = srcs[0]
        p = Path(first["path"]) / DEFAULT_NAME
        out = {"path": str(p), "chosen": False, "available": first["available"]}
        if not first["available"]:
            out["problem"] = (f"Imports go into {first['name']}, which isn't connected. "
                              "Connect it, or choose another imports folder in Settings.")
    src = source_for(cfg, out["path"] + "/x")
    out["inside_source"] = src["name"] if src else None
    return out


def set_folder(cfg, path: str | None) -> None:
    """Rewrite the [imports] table (None: back to the default). Everything
    else in distaph.toml is kept."""
    cfg_path = Path(cfg["_path"])
    text = IMPORTS_BLOCK_RE.sub("", cfg_path.read_text(encoding="utf-8")).rstrip("\n") + "\n"
    if path is not None:
        p = Path(path).expanduser().resolve()
        if not p.is_dir():
            raise ValueError(f"not a folder: {p}")
        block = ("\n# Where copies of dropped footage go (Settings). Without it:\n"
                 f"# \"{DEFAULT_NAME}\" inside the first watched folder.\n"
                 f"[imports]\npath = {json.dumps(str(p))}\n")
        # Ahead of [[sources]], which stays last in the file.
        m = re.search(r"(?m)^\[\[sources\]\]", text)
        if m:
            text = text[:m.start()].rstrip("\n") + "\n" + block + "\n" + text[m.start():]
        else:
            text += block
    cfg_path.write_text(text, encoding="utf-8")


def incoming_dir(cfg) -> Path:
    """A fresh folder for the app to write files it receives from a drag
    (Photos hands over copies, not file locations)."""
    f = folder(cfg)
    if not f["available"]:
        raise ValueError(f["problem"])
    d = Path(f["path"]) / INCOMING / uuid.uuid4().hex[:12]
    d.mkdir(parents=True)
    return d


def discard_incoming(cfg, paths: list[str]) -> None:
    """Throw away staged files the user decided not to import."""
    root = Path(folder(cfg)["path"]) / INCOMING
    for raw in paths:
        p = Path(raw).resolve()
        if root.resolve() not in p.parents:
            raise ValueError(f"not a staged file: {p}")
        p.unlink(missing_ok=True)
        try:
            p.parent.rmdir()
        except OSError:
            pass


# ------------------------------------------------------------------ the plan

def _videos(p: Path) -> list[Path]:
    if p.is_file():
        return [p] if p.suffix.lower() in VIDEO_EXTS and not p.name.startswith(".") else []
    out = []
    for root, dirs, files in os.walk(p):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".")
                         and Path(d).suffix.lower() not in PACKAGE_SUFFIXES)
        out += [Path(root) / f for f in sorted(files)
                if not f.startswith(".") and Path(f).suffix.lower() in VIDEO_EXTS]
    return out


def can_watch(p: Path) -> bool:
    roots = os.environ.get("DISTAPH_TEMP_ROOTS")
    roots = tuple(r.rstrip("/") + "/" for r in roots.split(":")) if roots else TEMP_ROOTS
    return not (str(p).rstrip("/") + "/").startswith(roots)


def plan_drop(cfg, paths: list[str]) -> dict:
    """What a drop means. Nothing changes here.

    scan:    paths already inside a watched folder
    outside: per folder outside every watched folder, what was dropped from
             it, how many videos and bytes, and whether it can be watched
    skipped: dropped files that aren't video
    imports: where an import would go (folder())
    """
    scan, outside, skipped = [], {}, []
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if source_for(cfg, str(p) + "/x"):  # inside a watched folder, or one itself
            scan.append(str(p))
            continue
        vids = _videos(p)
        if not vids:
            skipped.append(str(p))
            continue
        home = p if p.is_dir() else p.parent
        g = outside.setdefault(str(home), {"folder": str(home), "dropped": [],
                                           "videos": 0, "bytes": 0,
                                           "can_watch": can_watch(home)})
        g["dropped"].append(str(p))
        g["videos"] += len(vids)
        g["bytes"] += sum(v.stat().st_size for v in vids)
    return {"scan": scan, "outside": list(outside.values()), "skipped": skipped,
            "imports": folder(cfg)}


# ------------------------------------------------------------------ copying

def _free_name(dest: Path) -> Path:
    if not dest.exists():
        return dest
    n = 2
    while True:
        cand = dest.with_name(f"{dest.stem} {n}{dest.suffix}")
        if not cand.exists():
            return cand
        n += 1


def import_files(cfg, paths: list[str], progress=None) -> dict:
    """Copy videos (files, or every video in a dropped folder) into today's
    folder in the imports folder. Files the app staged in .incoming are moved
    instead, since they are already copies. A dropped folder keeps its name
    and inside layout."""
    f = folder(cfg)
    if not f["available"]:
        raise ValueError(f["problem"])
    root = Path(f["path"])
    day = root / time.strftime("%Y-%m-%d")
    incoming = (root / INCOMING).resolve()

    work: list[tuple[Path, Path]] = []  # (from, to before de-duplicating)
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if p.is_dir():
            for v in _videos(p):
                work.append((v, day / p.name / v.relative_to(p)))
        elif p.is_file():
            work.append((p, day / p.name))
        else:
            raise ValueError(f"not found: {p}")

    imported, errors = [], []
    for i, (src, dest) in enumerate(work):
        if progress:
            progress(i, len(work), src.name)
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest = _free_name(dest)
            partial = dest.with_name(f".{dest.name}.partial")
            if incoming in src.parents:
                shutil.move(str(src), partial)
                try:
                    src.parent.rmdir()
                except OSError:
                    pass
            else:
                shutil.copy2(src, partial)  # keeps the file's dates
            partial.rename(dest)
            imported.append({"from": str(src), "to": str(dest)})
        except OSError as e:
            errors.append({"file": str(src), "error": e.strerror or str(e)})
    if progress:
        progress(len(work), len(work), "")
    return {"folder": str(root), "imported": imported, "errors": errors}
