"""Undo and redo for changes made in the app (specs/10-undo-and-delete.md).

Uses the method from sqlite.org's "Automatic Undo/Redo Using SQLite": temporary
triggers on this connection write, for every row a command inserts, updates
or deletes, the SQL that puts the row back. The engine server collects what
one command wrote as a *step*. Undoing a step runs its SQL newest first; the
triggers record that too, which becomes the step that redoes it.

Only this connection's changes are recorded (the triggers are TEMP), so work
done meanwhile by a background job is left alone: an undo puts back only the
columns the command itself changed.

Files a command moved to the Trash are part of its step: undo moves them back
from where the Trash put them, and redo moves them to the Trash again.
"""

import os
from pathlib import Path

from common import fingerprint, move_to_trash, transaction

TABLES = ("clip", "file", "project", "clip_project", "proposal", "dupe_pair",
          "video", "video_item", "narrative", "narrative_moment", "story",
          "story_narrative", "beat", "beat_moment", "editorial_notes")


class UndoError(ValueError):
    pass


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def install(conn) -> None:
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS undolog "
                 "(seq INTEGER PRIMARY KEY, sql TEXT NOT NULL)")
    for t in TABLES:
        cols = [r["name"] for r in conn.execute(f"PRAGMA main.table_info({_q(t)})")]
        names = ",".join(_q(c) for c in cols)
        olds = "||','||".join(f"quote(old.{_q(c)})" for c in cols)
        changed = " OR ".join(f"old.{_q(c)} IS NOT new.{_q(c)}" for c in cols)
        sets = "||".join(
            f"(CASE WHEN old.{_q(c)} IS NOT new.{_q(c)} "
            f"THEN ',{_q(c)}='||quote(old.{_q(c)}) ELSE '' END)" for c in cols)
        lit = t.replace("'", "''")
        conn.executescript(f"""
            DROP TRIGGER IF EXISTS temp.undo_{t}_i;
            DROP TRIGGER IF EXISTS temp.undo_{t}_u;
            DROP TRIGGER IF EXISTS temp.undo_{t}_d;
            CREATE TEMP TRIGGER undo_{t}_i AFTER INSERT ON main.{_q(t)} BEGIN
              INSERT INTO undolog(sql) VALUES ('DELETE FROM "{lit}" WHERE rowid='||new.rowid);
            END;
            CREATE TEMP TRIGGER undo_{t}_u AFTER UPDATE ON main.{_q(t)} WHEN {changed} BEGIN
              INSERT INTO undolog(sql) VALUES (
                'UPDATE "{lit}" SET '||substr({sets}, 2)||' WHERE rowid='||old.rowid);
            END;
            CREATE TEMP TRIGGER undo_{t}_d AFTER DELETE ON main.{_q(t)} BEGIN
              INSERT INTO undolog(sql) VALUES (
                'INSERT INTO "{lit}"(rowid,{names.replace("'", "''")}) VALUES('||old.rowid||','||{olds}||')');
            END;
        """)


def take(conn) -> list[str]:
    """What's been recorded since the last take, oldest first; clears it."""
    rows = [r["sql"] for r in conn.execute("SELECT sql FROM undolog ORDER BY seq")]
    conn.execute("DELETE FROM undolog")
    return rows


def _restore(entry: dict) -> None:
    """Move a binned file back from where the Trash put it."""
    src, dst = entry["trash"], entry["path"]
    if not os.path.exists(src):
        raise UndoError(f"{Path(dst).name} is no longer in the Trash (was it emptied?), "
                        "so this can't be undone.")
    if os.path.exists(dst):
        raise UndoError(f"there's already a file at {dst}, so this can't be undone.")
    if not os.path.isdir(os.path.dirname(dst)):
        raise UndoError(f"the folder {os.path.dirname(dst)} isn't there "
                        "(is the drive connected?), so this can't be undone.")
    if entry.get("fp") and fingerprint(Path(src)) != entry["fp"]:
        raise UndoError(f"the file in the Trash named {Path(src).name} isn't the one "
                        "Distaph moved there, so this can't be undone.")
    os.rename(src, dst)


def apply(conn, step: dict) -> dict:
    """Reverse a step. Returns the step that reverses this one (redo)."""
    redo_files = {"trashed": [], "restored": []}
    for e in step["files"]["trashed"]:
        _restore(e)
        redo_files["restored"].append({"path": e["path"], "fp": e.get("fp")})
    for e in step["files"]["restored"]:
        if not os.path.exists(e["path"]):
            raise UndoError(f"{e['path']} isn't there any more (is the drive connected?), "
                            "so this can't be undone.")
        redo_files["trashed"].append({"path": e["path"], "fp": e.get("fp"),
                                      "trash": move_to_trash(e["path"])})
    take(conn)
    conn.execute("PRAGMA foreign_keys = OFF")  # rows go back exactly as they were
    try:
        with transaction(conn):
            for sql in reversed(step["sql"]):
                conn.execute(sql)
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return {"label": step["label"], "sql": take(conn), "files": redo_files}
