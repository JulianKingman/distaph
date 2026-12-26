"""The Inbox (specs/09-native-app.md): everything waiting for your call, and
the commands that apply your answers.

Items:
  shoot   — new clips recorded at the same time, with suggested projects
            (specs/21-tick-and-tag.md)
  undated — clips with no capture date, with suggested dates
  dupe    — two clips that look like the same footage
  copies  — one clip found at several paths (identical files)

Decisions are written straight to the database; the engine server writes
them out as text and commits shortly after (common.commit_library).
"""

import os
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from common import (full_hash, move_to_trash, now_iso, playable_path,
                    source_for, transaction)
from engine import projects as projects_mod
from engine.angles import start as start_of
from engine.media import dates_in_text, local_day


class InboxError(ValueError):
    pass


# ------------------------------------------------------------------ shoots

def takes(clips: list[dict]) -> list[dict]:
    """[{"key", "folder", "day", "members"}]: clips from one folder and day
    whose recordings overlap, such as a screen recording and the camera filming
    the person at the screen, and clips already linked as angles of one take
    (engine/angles.py), wherever they are. Any other clip is a take of its own."""
    days: dict[tuple, list[dict]] = defaultdict(list)
    for c in clips:
        days[str(Path(c["path"]).parent), local_day(c["capture_date"])].append(c)
    out = []
    for (folder, day), members in days.items():
        end = None  # when the take being put together stops
        for c in sorted(members, key=lambda c: (start_of(c) is None, start_of(c) or 0)):
            # One you separated or linked by hand is only grouped by its link.
            start = None if c.get("take_fixed") else start_of(c)
            stop = None if start is None else start + (c["duration_s"] or 0)
            if start is not None and end is not None and start < end:
                out[-1]["members"].append(c)
                end = max(end, stop)
            else:
                out.append({"key": f"{folder}|{day}|{c['id']}", "folder": folder,
                            "day": day, "members": [c]})
                end = stop
    linked: dict[str, dict] = {}  # by take_group
    joined = []
    for t in out:
        groups = {c["take_group"] for c in t["members"] if c.get("take_group")}
        into = next((linked[g] for g in groups if g in linked), None)
        if into is None:
            joined.append(t)
        else:
            into["members"] += t["members"]
        for g in groups:
            linked.setdefault(g, into or t)
    return joined


def clip_card(conn, cfg, c: dict) -> dict:
    from engine.library import thumb_url
    return {"id": c["id"], "name": c["source_name"], "path": c["path"],
            "duration_s": c["duration_s"], "capture_date": c["capture_date"],
            "thumb": thumb_url(cfg, c["id"]),
            "available": os.path.exists(c["path"]),
            "transcribed": c["transcribed_at"] is not None,
            "about": c["clip_about"], "said": c["clip_summary"], "shows": c["clip_shows"]}


def shoots(conn, cfg) -> list[dict]:
    clips = [dict(r) for r in conn.execute(
        "SELECT * FROM clip WHERE removed_at IS NULL AND reviewed_at IS NULL "
        "AND id NOT IN (SELECT clip_id FROM clip_project) "
        "ORDER BY capture_date, source_name")]
    proposals = defaultdict(list)
    for r in conn.execute("SELECT * FROM proposal ORDER BY rowid"):
        proposals[r["clip_id"]].append(dict(r))
    titles = {r["slug"]: r["title"] for r in conn.execute("SELECT slug, title FROM project")}
    from engine import suggestions  # it uses takes from here
    filed = suggestions.filed_days(conn)
    terms = suggestions.name_terms(conn)

    out = []
    for take in takes(clips):
        folder, day, members = take["folder"], take["day"], take["members"]
        votes, reasons, info = Counter(), {}, {}
        for c in members:
            for p in proposals.get(c["id"], []):
                votes[p["project"]] += 1
                reasons.setdefault(p["project"], p["reason"])
                info[p["project"]] = p
        suggested = [{"project": slug,
                      "title": titles.get(slug, info[slug]["title"]),
                      "is_new": bool(info[slug]["is_new"]) and slug not in titles,
                      "reason": reasons[slug], "clips": n, "nearby": False}
                     for slug, n in votes.most_common()]
        # Projects named in the clips, and projects that footage filmed within
        # a few days is in: offered straight away, without the model.
        for m in suggestions.mentioned(terms, suggestions.shoot_text(conn, members)):
            if m["project"] not in {s["project"] for s in suggested}:
                suggested.append({"project": m["project"],
                                  "title": titles.get(m["project"], m["project"]),
                                  "is_new": False, "reason": f"Mentioned by name: “{m['term']}”",
                                  "clips": len(members), "nearby": False})
        for n in suggestions.nearby(filed, day,
                                    exclude={s["project"] for s in suggested}):  # noqa
            suggested.append({"project": n["project"], "title": titles.get(n["project"], n["project"]),
                              "is_new": False, "reason": suggestions.nearby_reason(n),
                              "clips": len(members), "nearby": True})
        src = source_for(cfg, members[0]["path"])
        rel = folder
        if src and folder.startswith(src["path"]):
            rel = folder[len(src["path"]):].lstrip("/") or Path(src["path"]).name
        out.append({"kind": "shoot", "key": take["key"], "folder": folder,
                    "folder_label": rel, "source": src["name"] if src else None,
                    "day": day,
                    "clips": [clip_card(conn, cfg, c) for c in members],
                    "suggested": suggested,
                    "waiting_for_suggestion": not votes})
    # Stable: takes from one folder and day stay in the order they were filmed.
    out.sort(key=lambda s: (s["day"] or "9999", s["folder"]))
    return out


# ------------------------------------------------------------------ dates

def date_suggestions(conn, clip: dict) -> list[dict]:
    """Ordered guesses for an undated clip; never applied without you."""
    out = []

    def add(date, why):
        if date and all(s["date"] != date for s in out):
            out.append({"date": date, "why": why})

    path = Path(clip["path"])
    for d in dates_in_text(path.name):
        add(d, "in the file name")
    for parent in list(path.parents)[:3]:
        for d in dates_in_text(parent.name):
            add(d, f"in the folder name “{parent.name}”")
    folder = str(path.parent)
    near = conn.execute(
        "SELECT substr(capture_date, 1, 10) AS d, count(*) AS n FROM clip "
        "WHERE capture_date IS NOT NULL AND removed_at IS NULL AND path LIKE ? "
        "GROUP BY d ORDER BY n DESC LIMIT 2", (folder + "/%",)).fetchall()
    for r in near:
        if "/" not in r["d"]:
            add(r["d"], f"{r['n']} other clip{'s' if r['n'] != 1 else ''} in this folder")
    text = " ".join(r["text"] for r in conn.execute(
        "SELECT text FROM segment WHERE clip_id = ? ORDER BY idx", (clip["id"],)))
    for d in dates_in_text(text)[:2]:
        add(d, "mentioned in what's said")
    try:
        mtime = os.stat(clip["path"]).st_mtime
        add(datetime.fromtimestamp(mtime).date().isoformat(),
            "the file's modified date (often the day it was copied, not filmed)")
    except OSError:
        pass
    return out


def undated(conn, cfg) -> list[dict]:
    rows = [dict(r) for r in conn.execute(
        "SELECT * FROM clip WHERE capture_date IS NULL AND removed_at IS NULL "
        "ORDER BY path")]
    return [{"kind": "undated", "clip": clip_card(conn, cfg, c),
             "suggestions": date_suggestions(conn, c)} for c in rows]


# ------------------------------------------------------------------ dupes & copies

def compare_fields(conn, cfg, clip_id: str) -> dict:
    c = dict(conn.execute("SELECT * FROM clip WHERE id = ?", (clip_id,)).fetchone())
    card = clip_card(conn, cfg, c)
    card.update({"width": c["width"], "height": c["height"], "codec": c["codec"],
                 "fps": c["fps"], "size_bytes": c["size_bytes"],
                 "projects": [r["project"] for r in conn.execute(
                     "SELECT project FROM clip_project WHERE clip_id = ?", (clip_id,))],
                 "in_videos": [r["title"] for r in conn.execute(
                     "SELECT DISTINCT v.title FROM video_item vi "
                     "JOIN video v ON v.id = vi.video_id "
                     "LEFT JOIN segment s ON s.id = vi.segment_id "
                     "WHERE coalesce(s.clip_id, vi.clip_id) = ?",
                     (clip_id,))]})
    return card


def dupes(conn, cfg) -> list[dict]:
    return [{"kind": "dupe", "a": compare_fields(conn, cfg, r["a"]),
             "b": compare_fields(conn, cfg, r["b"]), "distance": r["distance"]}
            for r in conn.execute(
                "SELECT d.* FROM dupe_pair d JOIN clip ca ON ca.id = d.a "
                "JOIN clip cb ON cb.id = d.b WHERE d.status = 'open' "
                "AND ca.removed_at IS NULL AND cb.removed_at IS NULL ORDER BY d.distance")]


def copies(conn, cfg) -> list[dict]:
    out = []
    for r in conn.execute(
            "SELECT clip_id FROM file WHERE status = 'present' GROUP BY clip_id "
            "HAVING count(*) > 1 AND min(keep_copy) = 0"):
        files = [dict(f) for f in conn.execute(
            "SELECT path, size_bytes FROM file WHERE clip_id = ? AND status = 'present' "
            "ORDER BY first_seen", (r["clip_id"],))]
        for f in files:
            f["available"] = os.path.exists(f["path"])
            src = source_for(cfg, f["path"])
            f["source"] = src["name"] if src else None
        out.append({"kind": "copies", "clip": compare_fields(conn, cfg, r["clip_id"]),
                    "files": files})
    return out


def items(conn, cfg) -> dict:
    data = {"shoots": shoots(conn, cfg), "undated": undated(conn, cfg),
            "dupes": dupes(conn, cfg), "copies": copies(conn, cfg)}
    data["count"] = (sum(len(s["clips"]) for s in data["shoots"]) + len(data["undated"])
                     + len(data["dupes"]) + len(data["copies"]))
    return data


def count(conn) -> int:
    n = conn.execute(
        "SELECT (SELECT count(*) FROM clip WHERE removed_at IS NULL AND reviewed_at IS NULL "
        "        AND id NOT IN (SELECT clip_id FROM clip_project))"
        " + (SELECT count(*) FROM clip WHERE capture_date IS NULL AND removed_at IS NULL)"
        " + (SELECT count(*) FROM dupe_pair WHERE status = 'open')"
        " + (SELECT count(*) FROM (SELECT clip_id FROM file WHERE status = 'present' "
        "    GROUP BY clip_id HAVING count(*) > 1 AND min(keep_copy) = 0))").fetchone()[0]
    return n


# ------------------------------------------------------------------ decisions

def _require_clips(conn, clip_ids: list[str]):
    if not clip_ids:
        raise InboxError("no clips given")
    for cid in clip_ids:
        if not conn.execute("SELECT 1 FROM clip WHERE id = ?", (cid,)).fetchone():
            raise InboxError(f"unknown clip {cid}")


def assign(conn, clip_ids: list[str], projects: list[str],
           new_projects: list[dict] | None = None) -> dict:
    """Put clips in projects; create any new ones first ({"title", "parent"}).
    Answers the Inbox question for these clips."""
    _require_clips(conn, clip_ids)
    created = []
    with transaction(conn):
        for np in new_projects or []:
            created.append(projects_mod.create(conn, np["title"], np.get("parent"))["slug"])
        slugs = list(projects) + created
        if not slugs:
            raise InboxError("choose at least one project, or say none fits")
        for s in slugs:
            if not conn.execute("SELECT 1 FROM project WHERE slug = ?", (s,)).fetchone():
                raise InboxError(f"no project {s!r}")
        now = now_iso()
        for cid in clip_ids:
            for s in slugs:
                conn.execute("INSERT OR IGNORE INTO clip_project (clip_id, project, decided_at) "
                             "VALUES (?,?,?)", (cid, s, now))
            conn.execute("UPDATE clip SET reviewed_at = ? WHERE id = ?", (now, cid))
    return {"assigned": len(clip_ids), "projects": slugs, "created": created}


def unassign(conn, clip_id: str, project: str) -> None:
    conn.execute("DELETE FROM clip_project WHERE clip_id = ? AND project = ?",
                 (clip_id, project))


def no_project(conn, clip_ids: list[str]) -> None:
    """None of the projects fit; stop asking."""
    _require_clips(conn, clip_ids)
    now = now_iso()
    conn.executemany("UPDATE clip SET reviewed_at = ? WHERE id = ?",
                     [(now, c) for c in clip_ids])


def set_date(conn, clip_ids: list[str], date: str) -> None:
    try:
        d = datetime.fromisoformat(date)
    except ValueError:
        raise InboxError(f"not a date: {date!r} (use YYYY-MM-DD)")
    _require_clips(conn, clip_ids)
    iso = d.date().isoformat() if len(date) <= 10 else d.isoformat(timespec="seconds")
    conn.executemany("UPDATE clip SET capture_date = ?, capture_date_source = 'manual' "
                     "WHERE id = ?", [(iso, c) for c in clip_ids])


def dupe_different(conn, a: str, b: str) -> None:
    x, y = sorted((a, b))
    if conn.execute("UPDATE dupe_pair SET status = 'different', decided_at = ? "
                    "WHERE a = ? AND b = ?", (now_iso(), x, y)).rowcount == 0:
        raise InboxError("no such possible duplicate")


def _videos_using(conn, clip_id: str) -> list[str]:
    return [r["title"] for r in conn.execute(
        "SELECT DISTINCT v.title FROM video_item vi JOIN video v ON v.id = vi.video_id "
        "LEFT JOIN segment s ON s.id = vi.segment_id "
                     "WHERE coalesce(s.clip_id, vi.clip_id) = ?", (clip_id,))]


def dupe_same(conn, a: str, b: str, keep: str) -> dict:
    """Same footage: keep one clip, move the other's files to the Trash.

    The removed clip's record and transcript stay (marked removed, pointing at
    the one kept); its projects move to the kept clip. A clip used in a video
    is never removed.
    """
    x, y = sorted((a, b))
    if keep not in (x, y):
        raise InboxError("keep must be one of the pair")
    drop = y if keep == x else x
    if not conn.execute("SELECT 1 FROM dupe_pair WHERE a = ? AND b = ? AND status = 'open'",
                        (x, y)).fetchone():
        raise InboxError("no such open possible duplicate")
    used = _videos_using(conn, drop)
    if used:
        raise InboxError(f"the copy you're removing is used in: {', '.join(used)}. "
                         "Keep that one instead, or take it out of the video first.")
    files = [r["path"] for r in conn.execute(
        "SELECT path FROM file WHERE clip_id = ? AND status = 'present'", (drop,))]
    offline = [p for p in files if not os.path.exists(p)]
    if offline:
        raise InboxError("connect the drive with the copy you're removing first: "
                         + ", ".join(offline))
    trashed = []
    for p in files:
        move_to_trash(p)
        trashed.append(p)
        conn.execute("UPDATE file SET status = 'trashed' WHERE path = ?", (p,))
    now = now_iso()
    with transaction(conn):
        for r in conn.execute("SELECT project FROM clip_project WHERE clip_id = ?",
                              (drop,)).fetchall():
            conn.execute("INSERT OR IGNORE INTO clip_project (clip_id, project, decided_at) "
                         "VALUES (?,?,?)", (keep, r["project"], now))
        conn.execute("UPDATE clip SET removed_at = ?, merged_into = ? WHERE id = ?",
                     (now, keep, drop))
        conn.execute("UPDATE dupe_pair SET status = 'same', kept = ?, decided_at = ? "
                     "WHERE a = ? AND b = ?", (keep, now, x, y))
    return {"kept": keep, "removed": drop, "trashed": trashed}


def copies_keep(conn, clip_id: str, keep_path: str) -> dict:
    """Identical files at several paths: keep one, Trash the rest — after
    reading every byte of each to confirm they really are identical."""
    files = [r["path"] for r in conn.execute(
        "SELECT path FROM file WHERE clip_id = ? AND status = 'present'", (clip_id,))]
    if keep_path not in files:
        raise InboxError("that file isn't one of this clip's copies")
    missing = [p for p in files if not os.path.exists(p)]
    if missing:
        raise InboxError("connect the drive holding every copy first: " + ", ".join(missing))
    keep_hash = full_hash(Path(keep_path))
    conn.execute("UPDATE file SET full_hash = ? WHERE path = ?", (keep_hash, keep_path))
    different, trashed = [], []
    for p in files:
        if p == keep_path:
            continue
        h = full_hash(Path(p))
        conn.execute("UPDATE file SET full_hash = ? WHERE path = ?", (h, p))
        if h != keep_hash:
            different.append(p)
            continue
        move_to_trash(p)
        conn.execute("UPDATE file SET status = 'trashed' WHERE path = ?", (p,))
        trashed.append(p)
    conn.execute("UPDATE clip SET path = ? WHERE id = ?", (keep_path, clip_id))
    return {"kept": keep_path, "trashed": trashed, "not_identical": different}


def copies_keep_all(conn, clip_id: str) -> None:
    """Keep every copy on purpose (a backup drive, say): stop asking about
    these files. A copy found later is asked about again."""
    if conn.execute("UPDATE file SET keep_copy = 1 WHERE clip_id = ? AND status = 'present'",
                    (clip_id,)).rowcount == 0:
        raise InboxError(f"unknown clip {clip_id}")


# ------------------------------------------------------------------ deleting

def delete_plan(conn, clip_ids: list[str]) -> dict:
    """What deleting these clips would do, for the question the app asks
    first: how many files, how much space, and anything that stops it."""
    _require_clips(conn, clip_ids)
    files, used, offline = [], {}, []
    for cid in clip_ids:
        v = _videos_using(conn, cid)
        if v:
            used[cid] = v
        for r in conn.execute("SELECT path, size_bytes FROM file WHERE clip_id = ? "
                              "AND status = 'present'", (cid,)):
            (files if os.path.exists(r["path"]) else offline).append(dict(r))
    return {"clips": len(clip_ids), "files": len(files),
            "bytes": sum(f["size_bytes"] or 0 for f in files),
            "used_in_videos": used, "offline": [f["path"] for f in offline]}


def delete_clips(conn, clip_ids: list[str]) -> dict:
    """Move the clips' files to the Trash and take the clips out of the
    library. Their records (transcript, captions, projects) stay, marked
    removed, so undo is instant and a re-scan doesn't bring them back as new."""
    plan = delete_plan(conn, clip_ids)
    if plan["used_in_videos"]:
        names = sorted({v for vs in plan["used_in_videos"].values() for v in vs})
        raise InboxError("can't delete footage that's used in a video. Take it out of "
                         f"{', '.join(names)} first.")
    if plan["offline"]:
        raise InboxError("connect the drive with this footage first, so it can go to "
                         "the Trash: " + ", ".join(plan["offline"]))
    files = [r["path"] for cid in clip_ids for r in conn.execute(
        "SELECT path FROM file WHERE clip_id = ? AND status = 'present'", (cid,))]
    now = now_iso()
    for p in files:
        move_to_trash(p)
        conn.execute("UPDATE file SET status = 'trashed' WHERE path = ?", (p,))
    with transaction(conn):
        conn.executemany("UPDATE clip SET removed_at = ? WHERE id = ?",
                         [(now, c) for c in clip_ids])
    return {"deleted": len(clip_ids), "trashed": files}
