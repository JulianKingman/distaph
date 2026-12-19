"""Editorial notes: your rules of taste for editing ("Rhythm beats
completeness."), read by assistants before they choose or order moments.
Kept in the database like everything else (specs/12-stories.md section 8);
they used to be editorial-notes.md in the library."""

from pathlib import Path

from common import move_to_trash, now_iso

OLD_FILE = "editorial-notes.md"


def get(conn) -> str:
    r = conn.execute("SELECT text FROM editorial_notes WHERE id = 1").fetchone()
    return r["text"] if r else ""


def set(conn, text: str) -> None:
    conn.execute("INSERT INTO editorial_notes (id, text, updated_at) VALUES (1, ?, ?) "
                 "ON CONFLICT(id) DO UPDATE SET text = excluded.text, "
                 "updated_at = excluded.updated_at", (text, now_iso()))


def move_old_file(conn, cfg) -> bool:
    """Read an existing editorial-notes.md in once and move it to the Trash.
    Notes already in the database win: the file is then only moved."""
    p = Path(cfg["_root"]) / OLD_FILE
    if not p.exists():
        return False
    if not get(conn).strip():
        set(conn, p.read_text(encoding="utf-8"))
    move_to_trash(str(p))
    return True
