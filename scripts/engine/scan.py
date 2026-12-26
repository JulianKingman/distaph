"""Catalog footage where it lives (specs/09-native-app.md, "Getting footage in").

For every available source: find video files, recognize each by fingerprint,
and record where it is. New footage becomes a clip; known footage at a new
path is either the same file moved (the clip follows it) or an identical
copy (offered in the Inbox). Files that vanished from an available source
are marked missing. Offline sources are left alone.

Nothing is copied, moved or renamed.
"""

import os
import re
from pathlib import Path

from common import (VIDEO_EXTS, clip_id_for, fingerprint, now_iso, sources,
                    transaction)
from engine import angles
from engine.media import ffprobe, parse_capture_date, probe_facts

TAKE_ANGLE_RE = re.compile(r"^(?P<stem>.+)_(?P<angle>[AB])$", re.IGNORECASE)
TAKE_DURATION_TOL_S = 0.5
# Folders that are really documents (app libraries, project bundles): never
# walked into, so their internal media isn't cataloged as footage.
PACKAGE_SUFFIXES = {".fcpbundle", ".photoslibrary", ".imovielibrary", ".app",
                    ".fcpxmld", ".drp", ".dra", ".tvlibrary", ".musiclibrary"}


def find_videos(root: Path, *, only: list[Path] | None = None):
    """Video files under root (or just `only`, files/folders under root)."""
    starts = only or [root]
    for start in starts:
        if start.is_file():
            if start.suffix.lower() in VIDEO_EXTS and not start.name.startswith("."):
                yield start
            continue
        for dirpath, dirnames, filenames in os.walk(start):
            dirnames[:] = sorted(d for d in dirnames
                                 if not d.startswith(".")
                                 and Path(d).suffix.lower() not in PACKAGE_SUFFIXES)
            for name in sorted(filenames):
                if name.startswith("."):
                    continue
                if Path(name).suffix.lower() in VIDEO_EXTS:
                    yield Path(dirpath) / name


def looks_hidden(conn, root: Path) -> bool:
    """A source that lists as empty when it can't be: macOS hides a drive's
    contents from a program it hasn't allowed in, without any error. Two
    tells: the library has footage recorded there, or the folder still counts
    subfolders it won't list. Either way, don't conclude the footage is gone."""
    prefix = root.as_posix().rstrip("/") + "/"
    if conn.execute("SELECT 1 FROM file WHERE substr(path, 1, ?) = ? LIMIT 1",
                    (len(prefix), prefix)).fetchone():
        return True
    try:
        return os.stat(root).st_nlink > 2 and not os.listdir(root)
    except OSError:
        return True


def pair_take_group(conn, clip_id: str, path: Path, duration_s: float) -> tuple[str | None, int]:
    """DoubleTake-style A/B angles: same stem, other letter, same folder,
    matching length. Returns (take_group, is_canonical_audio) for the new
    clip and updates its sibling."""
    m = TAKE_ANGLE_RE.match(path.stem)
    if not m:
        return None, 1
    stem, angle = m.group("stem"), m.group("angle").upper()
    other = "B" if angle == "A" else "A"
    for r in conn.execute(
            "SELECT c.id, c.duration_s, f.path FROM file f JOIN clip c ON c.id = f.clip_id "
            "WHERE f.status = 'present' AND c.take_fixed = 0 AND c.id != ?", (clip_id,)):
        p = Path(r["path"])
        if (p.parent == path.parent and p.stem.lower() == f"{stem}_{other}".lower()
                and abs((r["duration_s"] or 0) - duration_s) <= TAKE_DURATION_TOL_S):
            group = str(path.parent / stem)
            conn.execute("UPDATE clip SET take_group = ?, is_canonical_audio = ? "
                         "WHERE id = ?", (group, 1 if other == "A" else 0, r["id"]))
            return group, 1 if angle == "A" else 0
    return None, 1  # a lone _B is canonical until its _A shows up


def scan(conn, cfg, *, only: list[str] | None = None, progress=None) -> dict:
    """Catalog every available source (or just the given files/folders).

    `progress(done, total, label)` is called per file when given.
    """
    report = {"new": [], "moved": [], "copies": [], "missing": [], "offline_sources": [],
              "unreadable_sources": [], "unchanged": 0, "errors": []}
    now = now_iso()
    known = {r["path"]: dict(r) for r in conn.execute("SELECT * FROM file")}

    found: list[tuple[Path, dict]] = []
    walked_roots = []
    for src in sources(cfg):
        if not src["available"]:
            report["offline_sources"].append(src["path"])
            continue
        root = Path(src["path"])
        targets = None
        if only:
            targets = [Path(p) for p in only
                       if (Path(p).resolve().as_posix() + "/").startswith(root.as_posix() + "/")
                       or Path(p).resolve() == root]
            if not targets:
                continue
        here = [(p, src) for p in find_videos(root, only=targets)]
        if not here and looks_hidden(conn, root):
            report["unreadable_sources"].append(src["path"])
            continue
        if targets is None:
            walked_roots.append(root)
        found += here

    # Nested sources would list the same file twice.
    seen_paths, unique = set(), []
    for p, src in found:
        if str(p) not in seen_paths:
            seen_paths.add(str(p))
            unique.append((p, src))

    for i, (path, src) in enumerate(unique):
        spath = str(path)
        if progress:
            progress(i, len(unique), path.name)
        try:
            st = path.stat()
        except OSError as e:
            report["errors"].append({"file": spath, "error": str(e)})
            continue
        prev = known.get(spath)
        if (prev and prev["status"] == "present" and prev["size_bytes"] == st.st_size
                and abs(prev["mtime"] - st.st_mtime) < 1e-3):
            conn.execute("UPDATE file SET last_seen = ? WHERE path = ?", (now, spath))
            report["unchanged"] += 1
            continue
        try:
            fp = fingerprint(path, st.st_size)
        except OSError as e:
            report["errors"].append({"file": spath, "error": str(e)})
            continue

        clip = conn.execute("SELECT * FROM clip WHERE fingerprint = ?", (fp,)).fetchone()
        if clip is not None:
            record_known_footage(conn, clip, path, st, now, report)
            continue

        try:
            probe = ffprobe(path)
            facts = probe_facts(probe)
        except (RuntimeError, KeyError, ValueError) as e:
            report["errors"].append({"file": spath, "error": str(e)})
            continue
        clip_id = clip_id_for(fp)
        if conn.execute("SELECT 1 FROM clip WHERE id = ?", (clip_id,)).fetchone():
            raise RuntimeError(f"fingerprint prefix collision on {clip_id}")
        capture_date = parse_capture_date(probe)
        with transaction(conn):
            take_group, canonical = pair_take_group(conn, clip_id, path, facts["duration_s"])
            conn.execute(
                """INSERT INTO clip (id, fingerprint, size_bytes, path, source_name,
                     duration_s, fps, start_tc, capture_date, capture_date_source,
                     codec, width, height, take_group, is_canonical_audio, ingested_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (clip_id, fp, st.st_size, spath, path.name, facts["duration_s"],
                 facts["fps"], facts["start_tc"], capture_date,
                 "embedded" if capture_date else None, facts["codec"],
                 facts["width"], facts["height"], take_group, canonical, now))
            upsert_file(conn, spath, clip_id, st, now)
        report["new"].append({"clip_id": clip_id, "file": spath,
                              "capture_date": capture_date})

    # Files that were in an available source and aren't any more.
    if not only:
        for spath, prev in known.items():
            if prev["status"] != "present" or spath in seen_paths:
                continue
            if any(spath.startswith(r.as_posix() + "/") for r in walked_roots):
                conn.execute("UPDATE file SET status = 'missing' WHERE path = ?", (spath,))
                report["missing"].append({"clip_id": prev["clip_id"], "file": spath})
        refresh_clip_paths(conn)
    angles.link(conn)
    return report


def upsert_file(conn, spath, clip_id, st, now):
    conn.execute(
        """INSERT INTO file (path, clip_id, size_bytes, mtime, status, first_seen, last_seen)
           VALUES (?,?,?,?, 'present', ?, ?)
           ON CONFLICT(path) DO UPDATE SET clip_id = excluded.clip_id,
             size_bytes = excluded.size_bytes, mtime = excluded.mtime,
             status = 'present', full_hash = NULL, last_seen = excluded.last_seen""",
        (spath, clip_id, st.st_size, st.st_mtime, now, now))


def record_known_footage(conn, clip, path: Path, st, now, report):
    """A file whose content is already a clip: moved there, or a second copy."""
    spath = str(path)
    others = [r["path"] for r in conn.execute(
        "SELECT path FROM file WHERE clip_id = ? AND path != ? AND status = 'present'",
        (clip["id"], spath))]
    still_there = [p for p in others if os.path.exists(p)]
    with transaction(conn):
        upsert_file(conn, spath, clip["id"], st, now)
        if still_there:
            report["copies"].append({"clip_id": clip["id"], "file": spath,
                                     "also_at": still_there})
        else:
            for p in others:
                conn.execute("UPDATE file SET status = 'missing' WHERE path = ?", (p,))
            conn.execute("UPDATE clip SET path = ? WHERE id = ?", (spath, clip["id"]))
            if others or clip["path"] != spath:
                report["moved"].append({"clip_id": clip["id"], "file": spath,
                                        "from": others or [clip["path"]]})


def refresh_clip_paths(conn):
    """Point each clip at a present copy when its current path went missing."""
    for r in conn.execute(
            "SELECT c.id, (SELECT f.path FROM file f WHERE f.clip_id = c.id "
            "AND f.status = 'present' ORDER BY f.first_seen LIMIT 1) AS present "
            "FROM clip c JOIN file cur ON cur.path = c.path "
            "WHERE cur.status != 'present'").fetchall():
        if r["present"]:
            conn.execute("UPDATE clip SET path = ? WHERE id = ?", (r["present"], r["id"]))
