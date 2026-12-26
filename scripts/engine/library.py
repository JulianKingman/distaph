"""Seeing your footage: the grid, a clip's page, counts and waiting work."""

import os
from pathlib import Path

from common import playable_path, source_for, sources, thumbs_dir
from engine import angles, clips as clips_mod, jobs, projects as projects_mod, suggestions, summaries


def thumb_url(cfg, clip_id: str) -> str | None:
    p = thumbs_dir(cfg) / f"{clip_id}.jpg"
    return str(p) if p.exists() else None


# The day shown under a clip (media.local_day, and Fmt.day in the app), then the
# moment itself. Dates are stored with different time zones, or as just a day,
# so comparing them as text puts clips in the wrong order.
_DAY = ("CASE WHEN c.capture_date LIKE '%+00:00' OR c.capture_date LIKE '%Z' "
        "THEN date(c.capture_date, 'localtime') ELSE substr(c.capture_date, 1, 10) END")
_MOMENT = ("CASE WHEN c.capture_date GLOB '*T*[+-][0-9][0-9]:[0-9][0-9]' "
           "OR c.capture_date LIKE '%Z' THEN julianday(c.capture_date) "
           "ELSE julianday(c.capture_date, 'utc') END")

# Clips without a date come last either way. The ID settles ties, so pages
# never repeat or skip a clip.
SORTS = {
    "date": f"c.capture_date IS NULL, {_DAY}, {_MOMENT}, c.source_name, c.id",
    "date_desc": f"c.capture_date IS NULL, {_DAY} DESC, {_MOMENT} DESC, c.source_name, c.id",
    "name": "c.source_name, c.id",
    "name_desc": "c.source_name DESC, c.id",
    "added": "c.ingested_at DESC, c.source_name, c.id",  # newest first
    "added_asc": "c.ingested_at, c.source_name, c.id",
}


def _filter(*, project: str | None = None, after: str | None = None,
            before: str | None = None, untagged: bool = False, undated: bool = False,
            source: str | None = None, ids: list[str] | None = None) -> tuple[str, list]:
    """The WHERE for these filters (on clip `c`) and its values."""
    where = ["c.removed_at IS NULL"]
    params: list = []
    if project:
        where.append("c.id IN (SELECT clip_id FROM clip_project "
                     "WHERE project = ? OR project LIKE ?)")
        params += [project, project + "/%"]
    if after:
        where.append("c.capture_date >= ?"); params.append(after)
    if before:
        where.append("c.capture_date <= ?"); params.append(before + "￿")
    if untagged:
        where.append("c.id NOT IN (SELECT clip_id FROM clip_project)")
    if undated:
        where.append("c.capture_date IS NULL")
    if source:
        where.append("c.id IN (SELECT clip_id FROM file WHERE status = 'present' "
                     "AND path LIKE ?)")
        params.append(source.rstrip("/") + "/%")
    if ids:
        where.append(f"c.id IN ({','.join('?' * len(ids))})"); params += ids
    return " AND ".join(where), params


def clips(conn, cfg, *, sort: str = "date", offset: int = 0, limit: int = 500,
          **filters) -> dict:
    """One clip per row, filtered as in _filter."""
    order = SORTS[sort]
    sql_where, params = _filter(**filters)
    total = conn.execute(f"SELECT count(*) FROM clip c WHERE {sql_where}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT c.* FROM clip c WHERE {sql_where} ORDER BY {order} LIMIT ? OFFSET ?",
        params + [limit, offset]).fetchall()
    return {"total": total, "offset": offset, "clips": _cards(conn, cfg, rows)}


def takes(conn, cfg, *, sort: str = "date", offset: int = 0, limit: int = 300,
          **filters) -> dict:
    """The same, with clips recorded at the same time together
    (engine/angles.py). `offset`, `limit` and `total` count takes, so one is
    never split over two pages. A take is placed by its first angle, and
    comes with every angle when any of them matches."""
    order = SORTS[sort]
    sql_where, params = _filter(**filters)
    take = "coalesce(c.take_group, c.id)"
    found = (f"WITH member AS (SELECT c.*, {take} AS take, row_number() OVER ("
             f"PARTITION BY {take} ORDER BY c.capture_date IS NULL, {_MOMENT}, "
             f"c.source_name, c.id) AS n FROM clip c WHERE c.removed_at IS NULL AND {take} IN "
             f"(SELECT {take} FROM clip c WHERE {sql_where})) ")
    total, n_clips = conn.execute(
        found + "SELECT count(DISTINCT take), count(*) FROM member", params).fetchone()
    page = [r["take"] for r in conn.execute(
        found + f"SELECT c.take FROM member c WHERE c.n = 1 ORDER BY {order} LIMIT ? OFFSET ?",
        params + [limit, offset])]
    rows = conn.execute(
        found + f"SELECT * FROM member WHERE take IN ({','.join('?' * len(page))}) ORDER BY n",
        params + page).fetchall()
    angles_of: dict[str, list[dict]] = {t: [] for t in page}
    for r, card in zip(rows, _cards(conn, cfg, rows)):
        angles_of[r["take"]].append(card)
    return {"total": total, "clips": n_clips, "offset": offset,
            "takes": [{"id": t, "clips": cs} for t, cs in angles_of.items()]}


def _cards(conn, cfg, rows) -> list[dict]:
    projects: dict[str, list[str]] = {}
    if rows:
        ph = ",".join("?" * len(rows))
        for r in conn.execute(f"SELECT clip_id, project FROM clip_project "
                              f"WHERE clip_id IN ({ph}) ORDER BY project",
                              [r["id"] for r in rows]):
            projects.setdefault(r["clip_id"], []).append(r["project"])
    out = []
    for r in rows:
        out.append({"id": r["id"], "name": r["source_name"], "path": r["path"],
                    "capture_date": r["capture_date"], "ingested_at": r["ingested_at"],
                    "duration_s": r["duration_s"],
                    "width": r["width"], "height": r["height"],
                    "thumb": thumb_url(cfg, r["id"]),
                    "available": os.path.exists(r["path"]),
                    "projects": projects.get(r["id"], []),
                    "visual_summary": r["visual_summary"],
                    "about": r["clip_about"]})
    return out


def clip(conn, cfg, clip_id: str) -> dict:
    r = conn.execute("SELECT * FROM clip WHERE id = ?", (clip_id,)).fetchone()
    if r is None:
        raise KeyError(f"unknown clip {clip_id}")
    c = dict(r)
    c.pop("signature", None)
    c["thumb"] = thumb_url(cfg, clip_id)
    c["play_path"] = playable_path(conn, clip_id)
    c["files"] = []
    for f in conn.execute("SELECT path, status, size_bytes FROM file WHERE clip_id = ? "
                          "ORDER BY first_seen", (clip_id,)):
        src = source_for(cfg, f["path"])
        c["files"].append({**dict(f), "available": os.path.exists(f["path"]),
                           "source": src["name"] if src else None})
    c["projects"] = [dict(p) for p in conn.execute(
        "SELECT p.slug, p.title FROM clip_project cp JOIN project p ON p.slug = cp.project "
        "WHERE cp.clip_id = ? ORDER BY p.slug", (clip_id,))]
    c["segments"] = [dict(s) for s in conn.execute(
        "SELECT id, t_in, t_out, text FROM segment WHERE clip_id = ? ORDER BY idx",
        (clip_id,))]
    c["keyframes"] = [dict(k) for k in conn.execute(
        "SELECT id, t, caption FROM keyframe WHERE clip_id = ? ORDER BY t", (clip_id,))]
    c["proposals"] = [dict(p) for p in conn.execute(
        "SELECT project, title, is_new, reason FROM proposal WHERE clip_id = ?", (clip_id,))]
    c["angles"] = [{"id": o["id"], "name": o["source_name"], "duration_s": o["duration_s"],
                    "offset": o["offset"], "thumb": thumb_url(cfg, o["id"]),
                    "available": playable_path(conn, o["id"]) is not None}
                   for o in angles.others(conn, r)]
    c["waiting"] = clips_mod.waiting(conn, cfg, r)
    c["possible_duplicates"] = clips_mod.possible_duplicates(conn, clip_id)
    return c


def pending(conn, cfg, embedder: str | None) -> dict:
    """Work the Process button would do, per stage (the badge)."""
    made = {p.name for p in thumbs_dir(cfg).glob("*.jpg")}
    live = [r["id"] for r in conn.execute("SELECT id FROM clip WHERE removed_at IS NULL")]
    thumbs = {c for c in live if f"{c}.jpg" in made and f"{c}.strip.jpg" in made}
    q = lambda sql: conn.execute(sql).fetchone()[0]
    out = {
        "thumbnails": sum(1 for c in live if c not in thumbs),
        "transcribe": q("SELECT count(*) FROM clip WHERE removed_at IS NULL "
                        "AND is_canonical_audio = 1 AND transcribed_at IS NULL"),
        "caption": q("SELECT count(*) FROM clip WHERE removed_at IS NULL "
                     "AND id NOT IN (SELECT DISTINCT clip_id FROM keyframe)"),
        "summarize": len(summaries.stale(conn)),
        "suggest": suggestions.stale_count(conn),
    }
    if embedder:
        out["index"] = q(
            "SELECT (SELECT count(*) FROM segment s WHERE NOT EXISTS (SELECT 1 FROM embedding e "
            f"  WHERE e.ref_type='segment' AND e.ref_id=s.id AND e.model='{embedder}'))"
            " + (SELECT count(*) FROM keyframe k WHERE NOT EXISTS (SELECT 1 FROM embedding e "
            f"  WHERE e.ref_type='keyframe' AND e.ref_id=k.id AND e.model='{embedder}'))")
    out["new_clips"] = max(out["thumbnails"], out["transcribe"], out["caption"], out["suggest"])
    return out


def stats(conn, cfg) -> dict:
    q = lambda sql: conn.execute(sql).fetchone()[0]
    return {
        "clips": q("SELECT count(*) FROM clip WHERE removed_at IS NULL"),
        "untagged": q("SELECT count(*) FROM clip WHERE removed_at IS NULL "
                      "AND id NOT IN (SELECT clip_id FROM clip_project)"),
        "undated": q("SELECT count(*) FROM clip WHERE removed_at IS NULL "
                     "AND capture_date IS NULL"),
        "hours": round((q("SELECT coalesce(sum(duration_s), 0) FROM clip "
                          "WHERE removed_at IS NULL")) / 3600, 1),
        "sources": sources(cfg),
    }


def overview(conn, cfg) -> dict:
    """Getting your bearings: counts, dates, projects, drives, waiting work."""
    first, last = conn.execute("SELECT min(capture_date), max(capture_date) FROM clip "
                               "WHERE removed_at IS NULL").fetchone()
    return {"library": cfg["_root"], "stats": stats(conn, cfg),
            "filmed_between": [first, last],
            "projects": projects_mod.list_all(conn),
            "videos": conn.execute("SELECT count(*) FROM video").fetchone()[0],
            "pending": pending(conn, cfg, cfg.get("models", {}).get("embedder")),
            "processing_now": any(j["kind"] == "process" for j in jobs.running(cfg))}


def offline_waiting(conn) -> int:
    """Clips with work waiting whose footage isn't reachable right now."""
    n = 0
    for r in conn.execute(
            "SELECT id FROM clip WHERE removed_at IS NULL AND ("
            "(is_canonical_audio = 1 AND transcribed_at IS NULL) "
            "OR id NOT IN (SELECT DISTINCT clip_id FROM keyframe))"):
        if playable_path(conn, r["id"]) is None:
            n += 1
    return n


def last_run(cfg) -> dict | None:
    """Where the running (or last) processing run is, from its log."""
    log = jobs.latest_log(cfg, "process")
    if not log:
        return None
    running = any(j["log"] == log for j in jobs.running(cfg))
    run = jobs.summarize(log, {log} if running else set())
    out = {"running": running, "started": Path(log).stem.split("-", 1)[1],
           "steps_finished": [{k: s[k] for k in ("step", "ok", "summary")}
                              for s in run["steps"]],
           "problems": run["problems"]}
    if running:
        events = jobs.read_log(log)["events"]
        stage = next((e.get("stage") for e in reversed(events) if e.get("event") == "stage"),
                     None)
        prog = next((e for e in reversed(events) if e.get("event") == "progress"), None)
        out["now"] = stage
        if prog and prog.get("stage") == stage:
            out["progress"] = {k: prog.get(k) for k in ("done", "total", "item", "eta_s")}
    else:
        out["ended"] = ("stopped before finishing" if run["result"] == "stopped"
                        else run["result"])
    return out


def processing_status(conn, cfg) -> dict:
    """What's waiting per step, what can't be done until a drive is back, and
    how the current or last processing run went."""
    return {"waiting": pending(conn, cfg, cfg.get("models", {}).get("embedder")),
            "waiting_but_drive_not_connected": offline_waiting(conn),
            "drives": [{"name": s["name"], "connected": s["available"]} for s in sources(cfg)],
            "last_run": last_run(cfg)}

