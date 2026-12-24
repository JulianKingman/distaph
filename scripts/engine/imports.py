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
from datetime import datetime
from pathlib import Path

from common import (VIDEO_EXTS, fingerprint, move_to_trash, resolve_path, source_for,
                    sources)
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


def library_match(conn, fp: str) -> dict | None:
    """The clip a fingerprint belongs to: {clip_id, name, deleted}. A clip
    removed as one of a duplicate pair answers with the one that was kept;
    a clip deleted outright answers with itself, deleted=True."""
    row = conn.execute("SELECT id, source_name, removed_at, merged_into FROM clip "
                       "WHERE fingerprint = ?", (fp,)).fetchone()
    seen = set()
    while row is not None and row["removed_at"] and row["merged_into"] \
            and row["id"] not in seen:
        seen.add(row["id"])
        nxt = conn.execute("SELECT id, source_name, removed_at, merged_into FROM clip "
                           "WHERE id = ?", (row["merged_into"],)).fetchone()
        if nxt is None:
            break
        row = nxt
    if row is None:
        return None
    return {"clip_id": row["id"], "name": row["source_name"],
            "deleted": bool(row["removed_at"])}


def plan_drop(cfg, conn, paths: list[str], progress=None,
              received: list[str] = ()) -> dict:
    """What a drop means. Nothing changes here.

    scan:    paths already inside a watched folder
    outside: per folder outside every watched folder, what was dropped from
             it, how many new videos and bytes, whether it can be watched,
             and the videos already in the library (known) or matching a
             clip you deleted (deleted), each {path, clip_id, name}
    skipped: dropped files that aren't video
    received: the same counts for videos an app handed over, which the app
              already wrote into the staging folder (imports.incoming)
    imports: where an import would go (folder())
    """
    scan, outside, skipped = [], {}, []
    found: list[tuple[dict, Path]] = []
    got = {"videos": 0, "bytes": 0, "known": [], "deleted": []}
    staging = (Path(folder(cfg)["path"] or "/nonexistent") / INCOMING).resolve()
    for raw in received:
        p = Path(raw).resolve()
        if staging not in p.parents:
            raise ValueError(f"not a staged file: {p}")
        found.append((got, p))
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
                                           "can_watch": can_watch(home),
                                           "known": [], "deleted": []})
        g["dropped"].append(str(p))
        found += [(g, v) for v in vids]

    # Each video is checked against the library (specs/18): a quick read of
    # about 3 MB per file.
    for i, (g, v) in enumerate(found):
        if progress:
            progress(i, len(found), v.name)
        size = v.stat().st_size
        m = library_match(conn, fingerprint(v, size))
        if m is None:
            g["videos"] += 1
            g["bytes"] += size
        else:
            g["deleted" if m.pop("deleted") else "known"].append({"path": str(v), **m})
    if progress:
        progress(len(found), len(found), "")
    return {"scan": scan, "outside": list(outside.values()), "skipped": skipped,
            "received": got, "imports": folder(cfg)}


# ------------------------------------------------------------------ Photos

CLASH_SUFFIX_RE = re.compile(r" \d+$")  # " 2", added by _free_name
SAME_MOMENT_S = 5


def _stem(name: str) -> str:
    return CLASH_SUFFIX_RE.sub("", Path(name).stem).casefold()


def _when(iso: str | None):
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None  # a date without a zone can't be compared


def match_photos(conn, items: list[dict]) -> dict:
    """Which videos in the Photos library are already clips, judged from
    Photos' own records before any export (specs/19).

    Each item: {key, name, bytes, recorded}. A clip matches when its file
    name is the same (ignoring a " 2" Distaph added), its size is exactly the
    same, and, when both have a recording date, those are within a few
    seconds. Deleted clips don't count. Answers {key: {clip_id, name} | None}.
    """
    out = {}
    for it in items:
        found = set()
        for r in conn.execute(
                "SELECT id, source_name, capture_date, removed_at, merged_into FROM clip "
                "WHERE size_bytes = ?", (int(it["bytes"]),)):
            if not r["source_name"] or _stem(r["source_name"]) != _stem(it["name"]):
                continue
            a, b = _when(r["capture_date"]), _when(it.get("recorded"))
            if a and b and abs((a - b).total_seconds()) > SAME_MOMENT_S:
                continue
            fp = conn.execute("SELECT fingerprint FROM clip WHERE id = ?",
                              (r["id"],)).fetchone()[0]
            m = library_match(conn, fp)  # follows a removed duplicate to the one kept
            if m and not m["deleted"]:
                found.add((m["clip_id"], m["name"]))
        out[it["key"]] = ({"clip_id": next(iter(found))[0], "name": next(iter(found))[1]}
                          if len(found) == 1 else None)
    return out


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


def _same_disk(a: Path, b: Path) -> bool:
    return os.stat(a).st_dev == os.stat(b).st_dev


def _remove_if_empty(d: Path) -> None:
    """Remove a folder, and folders inside it, that hold nothing but Finder's
    own .DS_Store files."""
    for root, dirs, files in os.walk(d, topdown=False):
        r = Path(root)
        if all(f == ".DS_Store" for f in files) and not any((r / x).exists() for x in dirs):
            for f in files:
                (r / f).unlink()
            r.rmdir()


def import_files(cfg, conn, paths: list[str], progress=None,
                 bring_back: list[str] = (), move: list[str] = ()) -> dict:
    """Copy videos (files, or every video in a dropped folder) into today's
    folder in the imports folder. Files the app staged in .incoming are moved
    instead, since they are already copies. A dropped folder keeps its name
    and inside layout.

    Paths also listed in `move` are moved, not copied (specs/20): renamed on
    the same disk; from another disk copied, checked against the original,
    and only then the original goes to the Trash. A dropped folder that's
    left empty is removed.

    A video already in the library is never copied again (specs/18); a
    staged one is thrown away, an original is left alone. One matching a
    deleted clip is copied only when that clip is in bring_back, and the clip
    is then no longer deleted.
    """
    f = folder(cfg)
    if not f["available"]:
        raise ValueError(f["problem"])
    root = Path(f["path"])
    day = root / time.strftime("%Y-%m-%d")
    incoming = (root / INCOMING).resolve()
    moving = {Path(m).expanduser().resolve() for m in move}

    work: list[tuple[Path, Path, bool]] = []  # (from, to before de-duplicating, move it)
    emptied: list[Path] = []  # moved folders, removed if nothing is left in them
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        mv = p in moving
        if p.is_dir():
            for v in _videos(p):
                work.append((v, day / p.name / v.relative_to(p), mv))
            if mv:
                emptied.append(p)
        elif p.is_file():
            work.append((p, day / p.name, mv))
        else:
            raise ValueError(f"not found: {p}")

    imported, already, errors = [], [], []
    for i, (src, dest, mv) in enumerate(work):
        if progress:
            progress(i, len(work), src.name)
        try:
            fp = fingerprint(src)
            m = library_match(conn, fp)
            if m and (not m["deleted"] or m["clip_id"] not in bring_back):
                already.append({"file": str(src), "clip_id": m["clip_id"]})
                if incoming in src.parents:
                    src.unlink()
                    try:
                        src.parent.rmdir()
                    except OSError:
                        pass
                continue
            if mv and not os.access(src.parent, os.W_OK):
                errors.append({"file": str(src), "error":
                               "can't be moved: its folder can't be changed (locked, or a read-only disk)"})
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest = _free_name(dest)
            partial = dest.with_name(f".{dest.name}.partial")
            entry = {"from": str(src), "to": str(dest)}
            if incoming in src.parents:
                shutil.move(str(src), partial)
                try:
                    src.parent.rmdir()
                except OSError:
                    pass
                partial.rename(dest)
            elif mv and _same_disk(src, dest.parent):
                os.rename(src, dest)  # same disk: instant
                entry["moved"] = True
            else:
                shutil.copy2(src, partial)  # keeps the file's dates
                if mv:
                    if partial.stat().st_size != src.stat().st_size or fingerprint(partial) != fp:
                        partial.unlink()
                        errors.append({"file": str(src), "error":
                                       "the copy didn't match the original, so it was left where it was"})
                        continue
                    partial.rename(dest)
                    try:
                        move_to_trash(str(src))
                    except RuntimeError as e:
                        imported.append(entry)
                        errors.append({"file": str(src), "error":
                                       f"copied, but the original is still there: {e}"})
                        continue
                    entry["moved"] = True
                else:
                    partial.rename(dest)
            imported.append(entry)
            if m:  # a deleted clip, brought back: the scan links the copy to it
                conn.execute("UPDATE clip SET removed_at = NULL WHERE id = ?",
                             (m["clip_id"],))
                imported[-1]["brought_back"] = m["clip_id"]
        except OSError as e:
            errors.append({"file": str(src), "error": e.strerror or str(e)})
    for d in emptied:
        _remove_if_empty(d)
    if progress:
        progress(len(work), len(work), "")
    return {"folder": str(root), "imported": imported, "already": already,
            "errors": errors}
