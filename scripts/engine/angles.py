"""Clips recorded at the same time are one take (specs/22-angles-together.md):
the front and back camera, or a screen recording and the camera filming it.

`clip.take_group` holds the take a clip is in. `link` fills it in from the
recorded times; `link_by_hand` and `separate` are your corrections, which
`link` then leaves alone (`clip.take_fixed`).
"""

from datetime import datetime

from common import transaction
from engine.dupes import MAX_DISTANCE
from engine.media import signature_distance

START_TOL_S = 1.0    # apps round the recorded time to a second
LENGTH_TOL_S = 0.5


class AngleError(ValueError):
    pass


def start(clip) -> float | None:
    """When recording started, or None if only the day (or nothing) is known."""
    d = clip["capture_date"]
    if not d or len(d) <= 10:
        return None
    try:
        return datetime.fromisoformat(d.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def same_length(a, b) -> bool:
    """Started and stopped together: cameras run by one app, so they also
    share their sound."""
    sa, sb = start(a), start(b)
    return (sa is not None and sb is not None and abs(sa - sb) <= START_TOL_S
            and abs((a["duration_s"] or 0) - (b["duration_s"] or 0)) <= LENGTH_TOL_S)


def offset(a, b) -> float:
    """Add this to a time in `a` for the same instant in `b`."""
    sa, sb = start(a), start(b)
    if sa is None or sb is None or same_length(a, b):
        return 0.0
    return sa - sb


def _together(a, b, different: set) -> bool:
    if same_length(a, b):
        # A re-saved copy of a video matches too, so the pictures decide.
        # Until both have been compared (dupes.find), they stay apart.
        if tuple(sorted((a["id"], b["id"]))) in different:
            return True
        return bool(a["signature"] and b["signature"]
                    and signature_distance(a["signature"], b["signature"]) > MAX_DISTANCE)
    sa, sb = start(a), start(b)
    la, lb = a["duration_s"] or 0, b["duration_s"] or 0
    overlap = min(sa + la, sb + lb) - max(sa, sb)
    return overlap > 0 and overlap * 2 >= min(la, lb)


def _set(conn, clip_id: str, **values) -> None:
    conn.execute(f"UPDATE clip SET {', '.join(k + ' = ?' for k in values)} WHERE id = ?",
                 (*values.values(), clip_id))


def _clips(conn, where: str = "1", params=()) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT id, source_name, capture_date, capture_date_source, duration_s, signature, "
        "take_group, take_fixed, is_canonical_audio, transcribed_at FROM clip "
        f"WHERE removed_at IS NULL AND {where} ORDER BY id", params)]


def _settle_sound(conn) -> int:
    """Every take needs an angle that gets transcribed: when the one that was
    has been deleted or separated, another takes over."""
    return conn.execute(
        "UPDATE clip SET is_canonical_audio = 1 WHERE is_canonical_audio = 0 "
        "AND removed_at IS NULL AND NOT EXISTS (SELECT 1 FROM clip o WHERE o.removed_at IS NULL "
        "AND o.is_canonical_audio = 1 AND o.take_group = clip.take_group)").rowcount


def link(conn) -> int:
    """Put clips recorded at the same time in one take. Dates set by hand don't
    count, and takes you corrected are left alone. Returns how many clips
    changed."""
    clips = [c for c in _clips(conn) if not c["take_fixed"]]
    different = {(r["a"], r["b"]) for r in conn.execute(
        "SELECT a, b FROM dupe_pair WHERE status = 'different'")}
    parent = {c["id"]: c["id"] for c in clips}

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    first_in: dict[str, str] = {}
    for c in clips:
        if c["take_group"]:
            parent[root(c["id"])] = root(first_in.setdefault(c["take_group"], c["id"]))
    timed = sorted((c for c in clips if c["capture_date_source"] == "embedded"
                    and start(c) is not None), key=start)
    for i, a in enumerate(timed):
        end = start(a) + max(a["duration_s"] or 0, START_TOL_S)
        for b in timed[i + 1:]:
            if start(b) > end:
                break
            if root(a["id"]) != root(b["id"]) and _together(a, b, different):
                parent[root(b["id"])] = root(a["id"])

    takes: dict[str, list[dict]] = {}
    for c in clips:
        takes.setdefault(root(c["id"]), []).append(c)
    changed = 0
    with transaction(conn):
        for members in takes.values():
            if len(members) < 2:
                continue
            group = next((c["take_group"] for c in members if c["take_group"]),
                         "take_" + members[0]["id"])
            # Angles that share their sound are transcribed once. Transcripts
            # that exist stay: videos and stories may point at their lines.
            heard = [c for c in members if c["is_canonical_audio"] and c["transcribed_at"]]
            for c in sorted(members, key=lambda c: (c["source_name"] or "", c["id"])):
                if c["take_group"] != group:
                    _set(conn, c["id"], take_group=group)
                    changed += 1
                if not c["is_canonical_audio"] or c["transcribed_at"]:
                    continue
                if any(same_length(c, h) for h in heard):
                    _set(conn, c["id"], is_canonical_audio=0)
                else:
                    heard.append(c)
        changed += _settle_sound(conn)
    return changed


def _live(conn, clip_ids: list[str]) -> list[dict]:
    ids = list(dict.fromkeys(clip_ids))
    found = _clips(conn, f"id IN ({','.join('?' * len(ids))})", ids) if ids else []
    if len(found) != len(ids):
        raise AngleError("one of those clips isn't in the library any more")
    return found


def link_by_hand(conn, clip_ids: list[str]) -> str:
    """These clips, and any already linked to them, are one take."""
    clips = _live(conn, clip_ids)
    if len(clips) < 2:
        raise AngleError("choose at least two clips to link")
    groups = list(dict.fromkeys(c["take_group"] for c in clips if c["take_group"]))
    group = groups[0] if groups else "take_" + clips[0]["id"]
    with transaction(conn):
        for c in clips:
            _set(conn, c["id"], take_group=group, take_fixed=1)
        for g in groups:
            conn.execute("UPDATE clip SET take_group = ?, take_fixed = 1 WHERE take_group = ?",
                         (group, g))
    return group


def separate(conn, clip_id: str) -> None:
    """This clip isn't another angle of the clips it's linked to."""
    (clip,) = _live(conn, [clip_id])
    group = clip["take_group"]
    if not group:
        raise AngleError("this clip isn't linked to any other")
    with transaction(conn):
        _set(conn, clip_id, take_group=None, take_fixed=1)
        rest = _clips(conn, "take_group = ?", (group,))
        if len(rest) == 1:
            _set(conn, rest[0]["id"], take_group=None)
        _settle_sound(conn)


def others(conn, clip) -> list[dict]:
    """The other angles of this clip's take, each with its `offset`."""
    if not clip["take_group"]:
        return []
    return [{**c, "offset": offset(clip, c)}
            for c in sorted(_clips(conn, "take_group = ? AND id != ?",
                                   (clip["take_group"], clip["id"])),
                            key=lambda c: (start(c) or 0, c["source_name"] or "", c["id"]))]
