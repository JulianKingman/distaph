"""Narratives (specs/12-stories.md): a meaning running through events, such
as "building the charango", which later comes to mean something about
mistakes and patience. A narrative is a statement of what it means plus the
moments that are evidence for it, unordered (shown in filming order), from
any project. A moment can be in any number of narratives.

You make narratives yourself, or an assistant suggests them; a suggestion
waits for you to keep or dismiss it. Dismissed ones are remembered, so the
same thing isn't suggested again."""

from common import now_iso, transaction
from engine.moments import COLUMNS, describe, same
from engine.videos import normalize

ROLES = ("event", "turn", "reflection")
STATUSES = ("suggested", "kept", "dismissed")


class NarrativeError(ValueError):
    pass


def _next_id(conn) -> str:
    n = conn.execute("SELECT coalesce(max(CAST(substr(id, 6) AS INTEGER)), 0) + 1 "
                     "FROM narrative").fetchone()[0]
    return f"narr_{n}"


def _row(conn, nid: str):
    r = conn.execute("SELECT * FROM narrative WHERE id = ?", (nid,)).fetchone()
    if r is None:
        raise NarrativeError(f"no narrative {nid}")
    return r


def _touch(conn, nid: str):
    conn.execute("UPDATE narrative SET updated_at = ? WHERE id = ?", (now_iso(), nid))


def _moments(conn, items: list, role: str | None, note: str | None) -> list[dict]:
    """Check each moment against the library (videos.normalize) and its role."""
    out = []
    for item in items:
        m = normalize(conn, item)
        r = (item.get("role") if isinstance(item, dict) else None) or role or "event"
        if r not in ROLES:
            raise NarrativeError(f"a moment's role is one of {', '.join(ROLES)}, not {r!r}")
        m["role"], m["note"] = r, m.get("note") or note
        out.append(m)
    return out


def _insert_moments(conn, nid: str, rows: list[dict]) -> int:
    """Add moments not already in the narrative. Returns how many were added."""
    have = [dict(r) for r in conn.execute(
        f"SELECT {', '.join(COLUMNS)} FROM narrative_moment WHERE narrative_id = ?", (nid,))]
    n = conn.execute("SELECT coalesce(max(n), -1) + 1 FROM narrative_moment "
                     "WHERE narrative_id = ?", (nid,)).fetchone()[0]
    added = 0
    for r in rows:
        if any(same(r, h) for h in have):
            continue
        conn.execute(
            "INSERT INTO narrative_moment (narrative_id, n, segment_id, clip_id, t_in, t_out, "
            "role, note) VALUES (?,?,?,?,?,?,?,?)",
            (nid, n, r.get("segment_id"), r.get("clip_id"), r.get("t_in"), r.get("t_out"),
             r["role"], r.get("note")))
        have.append(r)
        n += 1
        added += 1
    return added


def create(conn, title: str, meaning: str | None = None, moments: list | None = None,
           *, status: str = "kept", reason: str | None = None,
           suggested_by: str | None = None) -> dict:
    if not title.strip():
        raise NarrativeError("a narrative needs a title")
    if status not in ("suggested", "kept"):
        raise NarrativeError(f"a new narrative is suggested or kept, not {status!r}")
    rows = _moments(conn, moments or [], None, None)
    nid, now = _next_id(conn), now_iso()
    with transaction(conn):
        conn.execute("INSERT INTO narrative (id, title, meaning, status, reason, suggested_by, "
                     "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                     (nid, title.strip(), meaning, status, reason, suggested_by, now, now))
        _insert_moments(conn, nid, rows)
    return {"id": nid, "title": title.strip(), "status": status}


def suggest(conn, title: str, meaning: str, reason: str, moments: list,
            suggested_by: str) -> dict:
    """An assistant's suggestion: it must come with evidence and a reason."""
    if not moments:
        raise NarrativeError("a suggested narrative needs moments as evidence")
    if not (reason or "").strip():
        raise NarrativeError("a suggested narrative needs a reason")
    return create(conn, title, meaning, moments, status="suggested", reason=reason,
                  suggested_by=suggested_by)


def list_all(conn, status: str | None = None) -> list[dict]:
    if status is not None and status not in STATUSES:
        raise NarrativeError(f"status is one of {', '.join(STATUSES)}")
    where, params = ("WHERE n.status = ?", (status,)) if status else ("", ())
    return [dict(r) for r in conn.execute(
        "SELECT n.*, "
        "(SELECT count(*) FROM narrative_moment m WHERE m.narrative_id = n.id) AS moments, "
        "(SELECT count(*) FROM narrative_moment m WHERE m.narrative_id = n.id "
        " AND m.role = 'turn') AS turns, "
        "(SELECT count(*) FROM story_narrative s WHERE s.narrative_id = n.id) AS stories "
        f"FROM narrative n {where} ORDER BY n.updated_at DESC", params)]


def get(conn, cfg, nid: str) -> dict:
    """The narrative, its moments in filming order, and the stories using it."""
    n = dict(_row(conn, nid))
    moments = [describe(conn, cfg, dict(r)) for r in conn.execute(
        "SELECT n, segment_id, clip_id, t_in, t_out, role, note FROM narrative_moment "
        "WHERE narrative_id = ?", (nid,))]
    moments.sort(key=lambda m: (m["capture_date"] or "", m["clip_id"], m["t_in"]))
    stories = [dict(r) for r in conn.execute(
        "SELECT s.id, s.title FROM story s JOIN story_narrative sn ON sn.story_id = s.id "
        "WHERE sn.narrative_id = ? ORDER BY s.title", (nid,))]
    return {**n, "moments": moments, "stories": stories}


def update(conn, nid: str, *, title: str | None = None, meaning: str | None = None) -> None:
    _row(conn, nid)
    if title is not None:
        if not title.strip():
            raise NarrativeError("a narrative needs a title")
        conn.execute("UPDATE narrative SET title = ? WHERE id = ?", (title.strip(), nid))
    if meaning is not None:
        conn.execute("UPDATE narrative SET meaning = ? WHERE id = ?", (meaning, nid))
    _touch(conn, nid)


def keep(conn, nid: str) -> None:
    """Keep a suggestion (or bring back a dismissed one): it's yours now."""
    _row(conn, nid)
    conn.execute("UPDATE narrative SET status = 'kept', updated_at = ? WHERE id = ?",
                 (now_iso(), nid))


def dismiss(conn, nid: str) -> None:
    """Turn down a suggestion. It stays, so it isn't suggested again."""
    if _row(conn, nid)["status"] != "suggested":
        raise NarrativeError("only a suggested narrative can be dismissed; delete it instead")
    conn.execute("UPDATE narrative SET status = 'dismissed', updated_at = ? WHERE id = ?",
                 (now_iso(), nid))


def add_moments(conn, nid: str, items: list, *, role: str | None = None,
                note: str | None = None) -> int:
    """Add evidence. A moment already in the narrative isn't added twice."""
    _row(conn, nid)
    rows = _moments(conn, items, role, note)
    with transaction(conn):
        added = _insert_moments(conn, nid, rows)
        _touch(conn, nid)
    return added


def _moment(conn, nid: str, n: int):
    r = conn.execute("SELECT 1 FROM narrative_moment WHERE narrative_id = ? AND n = ?",
                     (nid, n)).fetchone()
    if r is None:
        raise NarrativeError(f"{nid} has no moment {n}")


def set_moment(conn, nid: str, n: int, *, role: str | None = None,
               note: str | None = None) -> None:
    """Change a moment's role (event, turn, reflection) or why it belongs."""
    _moment(conn, nid, n)
    if role is not None:
        if role not in ROLES:
            raise NarrativeError(f"a moment's role is one of {', '.join(ROLES)}, not {role!r}")
        conn.execute("UPDATE narrative_moment SET role = ? WHERE narrative_id = ? AND n = ?",
                     (role, nid, n))
    if note is not None:
        conn.execute("UPDATE narrative_moment SET note = ? WHERE narrative_id = ? AND n = ?",
                     (note or None, nid, n))
    _touch(conn, nid)


def remove_moment(conn, nid: str, n: int) -> None:
    _moment(conn, nid, n)
    conn.execute("DELETE FROM narrative_moment WHERE narrative_id = ? AND n = ?", (nid, n))
    _touch(conn, nid)


def delete(conn, nid: str) -> None:
    """Delete a narrative. Stories that drew on it stay."""
    _row(conn, nid)
    with transaction(conn):
        conn.execute("DELETE FROM narrative_moment WHERE narrative_id = ?", (nid,))
        conn.execute("DELETE FROM story_narrative WHERE narrative_id = ?", (nid,))
        conn.execute("DELETE FROM narrative WHERE id = ?", (nid,))
