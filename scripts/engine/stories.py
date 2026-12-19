"""Stories (specs/12-stories.md): a telling built from narratives, as
ordered beats. A beat is a line of text plus the moments that cover it. A
beat with no moments is a gap, with an optional note on what to record
(footage to film, or a voiceover line). Between beats is the connection: how
the next beat follows ("but the glue doesn't hold"). A missing connection, or
one that's only "and then", is flagged like a gap, unless you accepted it.

Videos are made from stories (Make Video, built later); until then this
module holds the stories themselves."""

import re

from common import now_iso, transaction
from engine.moments import describe
from engine.videos import normalize

KINDS = ("event", "reflection", "recap")
RECORD_KINDS = ("footage", "voiceover")
BEAT_FIELDS = ("text", "kind", "connection", "connection_ok", "to_record", "to_record_kind")
# "and then", "then", "next", "after that", "later": sequence, not cause or a turn.
JUST_SEQUENCE = re.compile(r"^\s*(and\s+)?(then|next|after\s+that|later)\b", re.I)


class StoryError(ValueError):
    pass


def _next_id(conn, table: str, prefix: str) -> str:
    n = conn.execute(f"SELECT coalesce(max(CAST(substr(id, {len(prefix) + 2}) AS INTEGER)), 0)"
                     f" + 1 FROM {table}").fetchone()[0]
    return f"{prefix}_{n}"


def _story(conn, sid: str):
    r = conn.execute("SELECT * FROM story WHERE id = ?", (sid,)).fetchone()
    if r is None:
        raise StoryError(f"no story {sid}")
    return r


def _beat(conn, bid: str):
    r = conn.execute("SELECT * FROM beat WHERE id = ?", (bid,)).fetchone()
    if r is None:
        raise StoryError(f"no beat {bid}")
    return r


def _touch(conn, sid: str):
    conn.execute("UPDATE story SET updated_at = ? WHERE id = ?", (now_iso(), sid))


def connection_missing(beat: dict) -> bool:
    """The first beat needs no connection. Any other needs one that says
    why it follows, not only that it comes next, unless you accepted that."""
    if beat["idx"] == 0 or beat.get("connection_ok"):
        return False
    text = (beat.get("connection") or "").strip()
    return not text or bool(JUST_SEQUENCE.match(text))


def _check_narratives(conn, ids: list[str]):
    for nid in ids:
        if not conn.execute("SELECT 1 FROM narrative WHERE id = ?", (nid,)).fetchone():
            raise StoryError(f"no narrative {nid}")


def _beat_values(b: dict) -> dict:
    """A beat's fields as given, checked."""
    out = {k: b[k] for k in BEAT_FIELDS if k in b}
    if "text" in out and not (out["text"] or "").strip():
        raise StoryError("a beat needs a line of text")
    if "text" in out:
        out["text"] = out["text"].strip()
    if out.get("kind") is not None and out["kind"] not in KINDS:
        raise StoryError(f"a beat's kind is one of {', '.join(KINDS)}, not {out['kind']!r}")
    if out.get("to_record_kind") is not None and out["to_record_kind"] not in RECORD_KINDS:
        raise StoryError("what to record is footage or voiceover, "
                         f"not {out['to_record_kind']!r}")
    if "connection_ok" in out:
        out["connection_ok"] = 1 if out["connection_ok"] else 0
    for k in ("connection", "to_record"):
        if k in out and not (out[k] or "").strip():
            out[k] = None
    if out.get("to_record") and not out.get("to_record_kind"):
        out["to_record_kind"] = "footage"
    if "to_record" in out and out["to_record"] is None:
        out["to_record_kind"] = None
    return out


def _set_moments(conn, bid: str, rows: list[dict], *, append: bool) -> None:
    start = 0
    if append:
        start = conn.execute("SELECT coalesce(max(idx), -1) + 1 FROM beat_moment "
                             "WHERE beat_id = ?", (bid,)).fetchone()[0]
    else:
        conn.execute("DELETE FROM beat_moment WHERE beat_id = ?", (bid,))
    conn.executemany(
        "INSERT INTO beat_moment (beat_id, idx, segment_id, clip_id, t_in, t_out, note) "
        "VALUES (?,?,?,?,?,?,?)",
        [(bid, start + n, r.get("segment_id"), r.get("clip_id"), r.get("t_in"),
          r.get("t_out"), r.get("note")) for n, r in enumerate(rows)])


def _order(conn, sid: str) -> list[str]:
    return [r["id"] for r in conn.execute(
        "SELECT id FROM beat WHERE story_id = ? ORDER BY idx", (sid,))]


def _renumber(conn, sid: str, ids: list[str]) -> None:
    """Give the beats the order in `ids`, without tripping UNIQUE(story_id, idx)
    on the way: first to negative places, then to 0, 1, 2…"""
    for i, bid in enumerate(ids):
        conn.execute("UPDATE beat SET idx = ? WHERE id = ?", (-1 - i, bid))
    conn.execute("UPDATE beat SET idx = -1 - idx WHERE story_id = ? AND idx < 0", (sid,))


# ------------------------------------------------------------------ stories

def create(conn, title: str, description: str | None = None,
           narratives: list[str] | None = None) -> dict:
    if not title.strip():
        raise StoryError("a story needs a title")
    _check_narratives(conn, narratives or [])
    sid, now = _next_id(conn, "story", "story"), now_iso()
    with transaction(conn):
        conn.execute("INSERT INTO story (id, title, description, created_at, updated_at) "
                     "VALUES (?,?,?,?,?)", (sid, title.strip(), description, now, now))
        conn.executemany("INSERT INTO story_narrative (story_id, narrative_id) VALUES (?,?)",
                         [(sid, n) for n in dict.fromkeys(narratives or [])])
    return {"id": sid, "title": title.strip()}


def list_all(conn) -> list[dict]:
    out = []
    for s in conn.execute("SELECT * FROM story ORDER BY updated_at DESC"):
        beats = [dict(b) for b in conn.execute(
            "SELECT b.*, (SELECT count(*) FROM beat_moment m WHERE m.beat_id = b.id) AS moments "
            "FROM beat b WHERE b.story_id = ? ORDER BY b.idx", (s["id"],))]
        videos = [dict(v) for v in conn.execute(
            "SELECT id, title FROM video WHERE story_id = ? ORDER BY created_at", (s["id"],))]
        out.append({**dict(s), "beats": len(beats),
                    "gaps": sum(1 for b in beats if not b["moments"]),
                    "missing_connections": sum(1 for b in beats if connection_missing(b)),
                    "videos": videos})
    return out


def get(conn, cfg, sid: str) -> dict:
    """The story, its narratives, and its beats in order, each with its
    moments and checks: gap, said/seen, connection, and the videos using it."""
    s = dict(_story(conn, sid))
    narratives = [dict(r) for r in conn.execute(
        "SELECT n.id, n.title, n.meaning FROM narrative n "
        "JOIN story_narrative sn ON sn.narrative_id = n.id WHERE sn.story_id = ? "
        "ORDER BY n.title", (sid,))]
    beats = []
    for b in conn.execute("SELECT * FROM beat WHERE story_id = ? ORDER BY idx", (sid,)):
        beat = dict(b)
        beat["moments"] = [describe(conn, cfg, dict(r)) for r in conn.execute(
            "SELECT idx, segment_id, clip_id, t_in, t_out, note FROM beat_moment "
            "WHERE beat_id = ? ORDER BY idx", (b["id"],))]
        kinds = {m["kind"] for m in beat["moments"]}
        beat["gap"] = not beat["moments"]
        beat["said"], beat["seen"] = "speech" in kinds, "picture" in kinds
        beat["talk_only"] = beat["said"] and not beat["seen"]
        beat["connection_missing"] = connection_missing(beat)
        beat["videos"] = [dict(v) for v in conn.execute(
            "SELECT DISTINCT v.id, v.title FROM video_item i JOIN video v ON v.id = i.video_id "
            "WHERE i.beat_id = ? ORDER BY v.created_at", (b["id"],))]
        beats.append(beat)
    videos = [dict(v) for v in conn.execute(
        "SELECT id, title FROM video WHERE story_id = ? ORDER BY created_at", (sid,))]
    return {**s, "narratives": narratives, "beats": beats, "videos": videos}


def update(conn, sid: str, *, title: str | None = None,
           description: str | None = None) -> None:
    _story(conn, sid)
    if title is not None:
        if not title.strip():
            raise StoryError("a story needs a title")
        conn.execute("UPDATE story SET title = ? WHERE id = ?", (title.strip(), sid))
    if description is not None:
        conn.execute("UPDATE story SET description = ? WHERE id = ?", (description or None, sid))
    _touch(conn, sid)


def set_narratives(conn, sid: str, narratives: list[str]) -> None:
    """The narratives the story draws on."""
    _story(conn, sid)
    _check_narratives(conn, narratives)
    with transaction(conn):
        conn.execute("DELETE FROM story_narrative WHERE story_id = ?", (sid,))
        conn.executemany("INSERT INTO story_narrative (story_id, narrative_id) VALUES (?,?)",
                         [(sid, n) for n in dict.fromkeys(narratives)])
        _touch(conn, sid)


def delete(conn, sid: str) -> None:
    """Delete a story. Videos made from it stay; they lose the link."""
    _story(conn, sid)
    with transaction(conn):
        beats = _order(conn, sid)
        for bid in beats:
            conn.execute("UPDATE video_item SET beat_id = NULL WHERE beat_id = ?", (bid,))
            conn.execute("DELETE FROM beat_moment WHERE beat_id = ?", (bid,))
        conn.execute("DELETE FROM beat WHERE story_id = ?", (sid,))
        conn.execute("UPDATE video SET story_id = NULL WHERE story_id = ?", (sid,))
        conn.execute("DELETE FROM story_narrative WHERE story_id = ?", (sid,))
        conn.execute("DELETE FROM story WHERE id = ?", (sid,))


# ------------------------------------------------------------------ beats

def add_beats(conn, sid: str, beats: list[dict], *, after: str | None = None) -> list[str]:
    """Add beats at the end, or after the beat `after`. Each is a dict with
    text, and optionally kind, connection, to_record, to_record_kind and
    moments (see videos.normalize). Returns the new beats' IDs."""
    _story(conn, sid)
    if not beats:
        raise StoryError("no beats to add")
    prepared = []
    for b in beats:
        if "text" not in b:
            raise StoryError("a beat needs a line of text")
        prepared.append((_beat_values(b), [normalize(conn, m) for m in b.get("moments") or []]))
    order = _order(conn, sid)
    if after is not None:
        if after not in order:
            raise StoryError(f"{after} isn't a beat of {sid}")
        at = order.index(after) + 1
    else:
        at = len(order)
    new_ids = []
    with transaction(conn):
        n = int(_next_id(conn, "beat", "beat").split("_")[1])
        for values, moments in prepared:
            bid = f"beat_{n}"
            n += 1
            cols = ["id", "story_id", "idx", *values]
            # placed at the end first, then the story is put in order
            conn.execute(f"INSERT INTO beat ({', '.join(cols)}) VALUES "
                         f"({', '.join('?' * len(cols))})",
                         [bid, sid, len(order) + len(new_ids), *values.values()])
            _set_moments(conn, bid, moments, append=False)
            new_ids.append(bid)
        if at != len(order):
            _renumber(conn, sid, order[:at] + new_ids + order[at:])
        _touch(conn, sid)
    return new_ids


def update_beat(conn, bid: str, *, moments: list | None = None, **fields) -> None:
    """Change a beat's text, kind, connection (or accept a plain one with
    connection_ok), what to record, or replace its moments."""
    b = _beat(conn, bid)
    unknown = set(fields) - set(BEAT_FIELDS)
    if unknown:
        raise StoryError(f"a beat has no {', '.join(sorted(unknown))}")
    values = _beat_values(fields)
    if "connection" in values and "connection_ok" not in values \
            and values["connection"] != b["connection"]:
        values["connection_ok"] = 0  # a new connection is checked afresh
    rows = [normalize(conn, m) for m in moments] if moments is not None else None
    with transaction(conn):
        if values:
            conn.execute(f"UPDATE beat SET {', '.join(f'{k} = ?' for k in values)} "
                         "WHERE id = ?", [*values.values(), bid])
        if rows is not None:
            _set_moments(conn, bid, rows, append=False)
        _touch(conn, b["story_id"])


def add_moments(conn, bid: str, items: list, note: str | None = None) -> int:
    """Add moments to the end of a beat (Add to Story)."""
    b = _beat(conn, bid)
    rows = [normalize(conn, m) for m in items]
    for r in rows:
        r["note"] = r.get("note") or note
    with transaction(conn):
        _set_moments(conn, bid, rows, append=True)
        _touch(conn, b["story_id"])
    return len(rows)


def move_moment(conn, bid: str, idx: int, to_beat: str, to_idx: int | None = None) -> None:
    """Move one moment within a beat or to another beat of the same story."""
    b, t = _beat(conn, bid), _beat(conn, to_beat)
    if b["story_id"] != t["story_id"]:
        raise StoryError("a moment moves between beats of the same story")
    src = [dict(r) for r in conn.execute(
        "SELECT segment_id, clip_id, t_in, t_out, note FROM beat_moment WHERE beat_id = ? "
        "ORDER BY idx", (bid,))]
    if not 0 <= idx < len(src):
        raise StoryError(f"{bid} has no moment {idx}")
    m = src.pop(idx)
    dst = src if bid == to_beat else [dict(r) for r in conn.execute(
        "SELECT segment_id, clip_id, t_in, t_out, note FROM beat_moment WHERE beat_id = ? "
        "ORDER BY idx", (to_beat,))]
    dst.insert(len(dst) if to_idx is None else max(0, min(to_idx, len(dst))), m)
    with transaction(conn):
        _set_moments(conn, bid, src, append=False)
        if bid != to_beat:
            _set_moments(conn, to_beat, dst, append=False)
        _touch(conn, b["story_id"])


def move_beat(conn, bid: str, to_idx: int) -> None:
    """Move a beat to a new place (0 is first)."""
    b = _beat(conn, bid)
    order = _order(conn, b["story_id"])
    order.remove(bid)
    order.insert(max(0, min(int(to_idx), len(order))), bid)
    with transaction(conn):
        _renumber(conn, b["story_id"], order)
        _touch(conn, b["story_id"])


def remove_beat(conn, bid: str) -> None:
    """Delete a beat. Videos made from it keep their moments, without the link."""
    b = _beat(conn, bid)
    order = _order(conn, b["story_id"])
    order.remove(bid)
    with transaction(conn):
        conn.execute("UPDATE video_item SET beat_id = NULL WHERE beat_id = ?", (bid,))
        conn.execute("DELETE FROM beat_moment WHERE beat_id = ?", (bid,))
        conn.execute("DELETE FROM beat WHERE id = ?", (bid,))
        _renumber(conn, b["story_id"], order)
        _touch(conn, b["story_id"])


def to_record(conn) -> list[dict]:
    """What's missing across every story: footage to film and voiceover
    lines to record, in story order."""
    return [dict(r) for r in conn.execute(
        "SELECT s.id AS story_id, s.title AS story_title, b.id AS beat_id, b.idx, b.text, "
        "b.to_record, b.to_record_kind, "
        "(SELECT count(*) FROM beat_moment m WHERE m.beat_id = b.id) AS moments "
        "FROM beat b JOIN story s ON s.id = b.story_id "
        "WHERE b.to_record IS NOT NULL ORDER BY s.title, b.idx")]
