"""Shared plumbing for Distaph scripts: library/config resolution, sources,
DB, fingerprints, export and the library commit.

The app (this repo) and the library (the user's data) are separate
(specs/08-library-and-launcher.md). The library is found by, in order:
$DISTAPH_LIBRARY, the path in ~/.config/distaph/library, then ~/Distaph.
Relative paths in distaph.toml resolve against the config file's folder.

Footage lives in **sources**: folders anywhere, listed in distaph.toml as
[[sources]] tables. Distaph never copies, moves or renames footage
(specs/09-native-app.md).
"""

import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tomllib
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = APP_ROOT  # back-compat alias
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
CONFIG_NAME = "distaph.toml"
LIBRARY_POINTER = Path("~/.config/distaph/library").expanduser()

VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".mts", ".avi", ".mkv"}
HASH_PREFIX_LEN = 12
FINGERPRINT_CHUNK = 1 << 20  # 1 MiB from the start, middle and end


def die(msg: str, code: int = 1):
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def library_root() -> Path:
    env = os.environ.get("DISTAPH_LIBRARY")
    if env:
        return Path(env).expanduser()
    if LIBRARY_POINTER.exists():
        return Path(LIBRARY_POINTER.read_text().strip()).expanduser()
    return Path("~/Distaph").expanduser()


def load_config(path: str | None = None) -> dict:
    p = Path(path).expanduser() if path else library_root() / CONFIG_NAME
    if not p.exists():
        die(f"config not found: {p} (run `distaph init` to create a library)")
    with open(p, "rb") as f:
        cfg = tomllib.load(f)
    cfg["_root"] = str(p.resolve().parent)
    cfg["_path"] = str(p.resolve())
    return cfg


def resolve_path(cfg: dict, value: str) -> Path:
    """A distaph.toml path: absolute as given, else relative to the library."""
    p = Path(value).expanduser()
    return p if p.is_absolute() else Path(cfg["_root"]) / p


def state_dir(cfg: dict) -> Path:
    """<library>/.distaph: thumbnails, job logs, locks. Not versioned."""
    d = Path(cfg["_root"]) / ".distaph"
    d.mkdir(parents=True, exist_ok=True)
    return d


def thumbs_dir(cfg: dict) -> Path:
    d = state_dir(cfg) / "thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ------------------------------------------------------------------ sources

def sources(cfg: dict) -> list[dict]:
    """Every configured source with whether it can be read right now.

    A source on an unplugged drive is 'offline', not an error: its clips stay
    in the library and simply can't play until it's back.
    """
    out = []
    for s in cfg.get("sources", []):
        p = resolve_path(cfg, s["path"])
        out.append({"path": str(p), "name": s.get("name") or p.name,
                    "available": p.is_dir(),
                    "on_external_drive": str(p).startswith("/Volumes/")})
    return out


def source_for(cfg: dict, path: str) -> dict | None:
    """The configured source a file path lives under (longest match)."""
    best = None
    for s in sources(cfg):
        root = s["path"].rstrip("/") + "/"
        if path.startswith(root) and (best is None or len(root) > len(best["path"])):
            best = s
    return best


# ------------------------------------------------------------------ files

def fingerprint(path: Path, size: int | None = None) -> str:
    """Identify a file by its size plus 1 MiB from its start, middle and end.

    Seconds per file even over USB, where reading every byte of a large
    collection takes hours. Byte-for-byte certainty (`full_hash`) is only paid
    for before a duplicate is deleted.
    """
    size = path.stat().st_size if size is None else size
    h = hashlib.sha256(f"distaph-fp1:{size}:".encode())
    with open(path, "rb") as f:
        offsets = sorted({0, max(0, size // 2 - FINGERPRINT_CHUNK // 2),
                          max(0, size - FINGERPRINT_CHUNK)})
        for off in offsets:
            f.seek(off)
            h.update(f.read(FINGERPRINT_CHUNK))
    return h.hexdigest()


def full_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(8 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def clip_id_for(fp: str) -> str:
    return f"clip_{fp[:HASH_PREFIX_LEN]}"


def playable_path(conn, clip_id: str) -> str | None:
    """A present copy of the clip that exists on disk right now, if any."""
    for r in conn.execute(
            "SELECT path FROM file WHERE clip_id = ? AND status = 'present' "
            "ORDER BY first_seen", (clip_id,)):
        if os.path.exists(r["path"]):
            return r["path"]
    return None


# Files moved to the Trash since the engine last asked (engine/undo.py makes
# them part of the command's undo step).
TRASHED: list[dict] = []


def move_to_trash(path: str) -> str:
    """macOS Trash (recoverable until emptied), via the system's own tool.
    Returns where the file went in the Trash. DISTAPH_TRASH_DIR (tests only)
    moves into that folder instead."""
    fp = fingerprint(Path(path))
    test_dir = os.environ.get("DISTAPH_TRASH_DIR")
    if test_dir:
        dest = Path(test_dir) / Path(path).name
        n = 2
        while dest.exists():
            dest = Path(test_dir) / f"{Path(path).stem} {n}{Path(path).suffix}"
            n += 1
        os.rename(path, dest)
    else:
        r = subprocess.run(["/usr/bin/trash", "-v", path], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"couldn't move {path} to the Trash: "
                               f"{(r.stderr or r.stdout).strip()}")
        m = re.search(r'to "(.*)"\s*$', r.stdout.strip())
        if not m:
            raise RuntimeError(f"moved {path} to the Trash but couldn't tell where: "
                               f"{r.stdout.strip()!r}")
        dest = Path(m.group(1))
    TRASHED.append({"path": path, "trash": str(dest), "fp": fp})
    return str(dest)


# ------------------------------------------------------------------ database

class OldLibraryError(RuntimeError):
    """The library predates the app (specs/09-native-app.md, "Starting fresh");
    `distaph upgrade-library` moves it to the new layout."""


def is_old_library(cfg: dict, db_override: str | None = None) -> bool:
    if "media" in cfg:
        return True
    path = Path(db_override) if db_override else resolve_path(cfg, cfg["db"]["path"])
    if not path.exists():
        return False
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(clip)")}
    finally:
        c.close()
    return bool(cols) and "fingerprint" not in cols


def open_db(cfg: dict, db_override: str | None = None) -> sqlite3.Connection:
    path = Path(db_override) if db_override else resolve_path(cfg, cfg["db"]["path"])
    if is_old_library(cfg, db_override):
        raise OldLibraryError(
            "This library was made by an older Distaph. Upgrade it first "
            "(the app offers this, or run `distaph upgrade-library`).")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, autocommit=True, timeout=30,
                           check_same_thread=False)
    conn.row_factory = sqlite3.Row
    # WAL lets the app's engine read while a processing job writes.
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    _add_picture_moments(conn)
    _add_clip_summary_columns(conn)
    _add_story_columns(conn)
    _add_take_fixed(conn)
    conn.executescript(SCHEMA_PATH.read_text())
    return conn


def _add_story_columns(conn):
    """Libraries made before stories: videos don't yet remember the story
    and beat they were made from (specs/12-stories.md)."""
    for table, col, ref in (("video", "story_id", "story(id)"),
                            ("video_item", "beat_id", "beat(id)")):
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        if cols and col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT "
                         f"REFERENCES {ref} ON DELETE SET NULL")


def _add_take_fixed(conn):
    """Libraries made before angles could be corrected (specs/22-angles-together.md)."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(clip)")]
    if cols and "take_fixed" not in cols:
        conn.execute("ALTER TABLE clip ADD COLUMN take_fixed INTEGER NOT NULL DEFAULT 0")


def _add_clip_summary_columns(conn):
    """Libraries made before clip summaries (and smarter suggestions) lack
    some of their columns."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(clip)")]
    for col in ("clip_about", "clip_shows", "suggest_input_hash"):
        if cols and col not in cols:
            conn.execute(f"ALTER TABLE clip ADD COLUMN {col} TEXT")


def _add_picture_moments(conn):
    """Libraries made before picture moments have video_item without clip_id
    (and segment_id required): rebuild that table in the new shape."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(video_item)")]
    if not cols or "clip_id" in cols:
        return
    conn.execute("ALTER TABLE video_item RENAME TO video_item_before_pictures")
    conn.executescript(SCHEMA_PATH.read_text())
    conn.execute("INSERT INTO video_item (video_id, idx, segment_id, note) "
                 "SELECT video_id, idx, segment_id, note FROM video_item_before_pictures")
    conn.execute("DROP TABLE video_item_before_pictures")


@contextmanager
def transaction(conn):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise


# Tables written out as text (specs/09-native-app.md, "One working copy").
# Every kind of data is backed up the same way (specs/12-stories.md); the one
# exception is embeddings, which are large and rebuild from the exported text
# in minutes. Columns that change on every scan are left out so git history
# only shows real changes.
EXPORT_TABLES = {
    "clip": ("id", ()),
    "file": ("path", ("last_seen", "mtime")),
    "segment": ("id", ()),
    "keyframe": ("id", ()),
    "project": ("slug", ()),
    "clip_project": ("clip_id, project", ()),
    "proposal": ("clip_id, project", ()),
    "dupe_pair": ("a, b", ()),
    "video": ("id", ()),
    "video_item": ("video_id, idx", ()),
    "narrative": ("id", ()),
    "narrative_moment": ("narrative_id, n", ()),
    "story": ("id", ()),
    "story_narrative": ("story_id, narrative_id", ()),
    "beat": ("id", ()),
    "beat_moment": ("beat_id, idx", ()),
    "editorial_notes": ("id", ()),
}
FACT_TABLES = {t: order for t, (order, _) in EXPORT_TABLES.items()}  # back-compat


def export_facts(conn: sqlite3.Connection, out_dir: Path) -> dict:
    """Write each table as sorted JSON Lines: deterministic, diffable, and
    enough to rebuild the DB without re-running Whisper. Files are only
    rewritten when their content changed."""
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for table, (order, skip) in EXPORT_TABLES.items():
        lines = []
        for r in conn.execute(f"SELECT * FROM {table} ORDER BY {order}"):
            row = {k: r[k] for k in r.keys() if k not in skip}
            lines.append(json.dumps(row, sort_keys=True, ensure_ascii=False))
        text = "".join(line + "\n" for line in lines)
        f = out_dir / f"{table}.jsonl"
        if not f.exists() or f.read_text(encoding="utf-8") != text:
            f.write_text(text, encoding="utf-8")
        counts[table] = len(lines)
    return counts


@contextmanager
def library_lock(cfg: dict):
    """One writer of facts/ and git at a time (the app's engine and a
    processing job can both commit)."""
    with open(state_dir(cfg) / "commit.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def commit_library(cfg: dict, conn: sqlite3.Connection | None, message: str) -> str:
    """Export facts and commit the library, if the library is a git repo.

    Distaph is opinionated: your library should be under version control. It
    never pushes — where (and whether) the library goes is your call.
    """
    root = Path(cfg["_root"])
    probe = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True)
    if probe.returncode != 0 or Path(probe.stdout.strip()).resolve() != root.resolve():
        return "skipped: library is not a git repository"
    with library_lock(cfg):
        if conn is not None:
            export_facts(conn, root / "facts")
        subprocess.run(["git", "-C", str(root), "add", "-A", "."], capture_output=True)
        c = subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", message],
                           capture_output=True, text=True)
    return "committed" if c.returncode == 0 else "nothing to commit"


# ------------------------------------------------------------------ progress

class Progress:
    """Per-item progress as JSON lines on stderr, when asked for (--progress).

    `scripts/process` reads these and adds stage names and time estimates;
    the app shows them. Without --progress, nothing is printed.
    """

    def __init__(self, enabled: bool, total: int, stage: str = ""):
        self.enabled, self.total, self.stage, self.done = enabled, total, stage, 0

    def item(self, label: str):
        if self.enabled:
            print(json.dumps({"progress": {"stage": self.stage, "done": self.done,
                                           "total": self.total, "item": label}}),
                  file=sys.stderr, flush=True)

    def step(self):
        self.done += 1
        if self.enabled:
            print(json.dumps({"progress": {"stage": self.stage, "done": self.done,
                                           "total": self.total}}),
                  file=sys.stderr, flush=True)
