"""Videos (specs/09-native-app.md, "Videos"): one specific edit, made of
moments (transcript segments) in order. Only IDs of real segments are ever
stored — the ID rule from 01-architecture.md, Principle 2."""

import json
import os
import re
from pathlib import Path

from common import now_iso, transaction
from engine import timeline
from engine.search import search


class VideoError(ValueError):
    pass


def _next_id(conn) -> str:
    n = conn.execute("SELECT coalesce(max(CAST(substr(id, 5) AS INTEGER)), 0) + 1 "
                     "FROM video").fetchone()[0]
    return f"vid_{n}"


def create(conn, title: str, prompt: str | None = None) -> dict:
    if not title.strip():
        raise VideoError("a video needs a title")
    vid, now = _next_id(conn), now_iso()
    conn.execute("INSERT INTO video (id, title, prompt, created_at, updated_at) "
                 "VALUES (?,?,?,?,?)", (vid, title.strip(), prompt, now, now))
    return {"id": vid, "title": title.strip()}


def list_all(conn) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT v.*, (SELECT count(*) FROM video_item i WHERE i.video_id = v.id) AS moments, "
        "(SELECT coalesce(sum(s.t_out - s.t_in), 0) FROM video_item i "
        " JOIN segment s ON s.id = i.segment_id WHERE i.video_id = v.id) AS duration_s "
        "FROM video v ORDER BY v.updated_at DESC")]


def get(conn, cfg, vid: str) -> dict:
    from engine.library import thumb_url
    v = conn.execute("SELECT * FROM video WHERE id = ?", (vid,)).fetchone()
    if v is None:
        raise VideoError(f"no video {vid}")
    items = []
    for r in conn.execute(
            "SELECT i.idx, i.note, s.id AS segment_id, s.t_in, s.t_out, s.text, "
            "c.id AS clip_id, c.source_name, c.capture_date, c.path, c.visual_summary "
            "FROM video_item i JOIN segment s ON s.id = i.segment_id "
            "JOIN clip c ON c.id = s.clip_id WHERE i.video_id = ? ORDER BY i.idx", (vid,)):
        it = dict(r)
        it["thumb"] = thumb_url(cfg, r["clip_id"])
        it["available"] = os.path.exists(r["path"])
        kf = conn.execute("SELECT caption FROM keyframe WHERE clip_id = ? "
                          "ORDER BY abs(t - ?) LIMIT 1",
                          (r["clip_id"], r["t_in"])).fetchone()
        it["shot"] = kf["caption"] if kf else None
        items.append(it)
    return {**dict(v), "items": items}


def _validate(conn, segment_ids: list[str]):
    missing = [s for s in segment_ids
               if not conn.execute("SELECT 1 FROM segment WHERE id = ?", (s,)).fetchone()]
    if missing:
        raise VideoError(f"not real moments in your library: {', '.join(missing)}")


def set_items(conn, vid: str, items: list) -> None:
    """Replace the video's moments. Each item: a segment ID, or
    {"segment_id", "note"}."""
    norm = [i if isinstance(i, dict) else {"segment_id": i} for i in items]
    _validate(conn, [i["segment_id"] for i in norm])
    if not conn.execute("SELECT 1 FROM video WHERE id = ?", (vid,)).fetchone():
        raise VideoError(f"no video {vid}")
    with transaction(conn):
        conn.execute("DELETE FROM video_item WHERE video_id = ?", (vid,))
        conn.executemany(
            "INSERT INTO video_item (video_id, idx, segment_id, note) VALUES (?,?,?,?)",
            [(vid, n, i["segment_id"], i.get("note")) for n, i in enumerate(norm)])
        conn.execute("UPDATE video SET updated_at = ? WHERE id = ?", (now_iso(), vid))


def add_items(conn, vid: str, segment_ids: list[str], note: str | None = None) -> int:
    _validate(conn, segment_ids)
    with transaction(conn):
        n = conn.execute("SELECT coalesce(max(idx), -1) + 1 FROM video_item "
                         "WHERE video_id = ?", (vid,)).fetchone()[0]
        conn.executemany(
            "INSERT INTO video_item (video_id, idx, segment_id, note) VALUES (?,?,?,?)",
            [(vid, n + k, s, note) for k, s in enumerate(segment_ids)])
        conn.execute("UPDATE video SET updated_at = ? WHERE id = ?", (now_iso(), vid))
    return n + len(segment_ids)


def update(conn, vid: str, title: str | None = None, prompt: str | None = None) -> None:
    if title is not None:
        conn.execute("UPDATE video SET title = ?, updated_at = ? WHERE id = ?",
                     (title, now_iso(), vid))
    if prompt is not None:
        conn.execute("UPDATE video SET prompt = ?, updated_at = ? WHERE id = ?",
                     (prompt, now_iso(), vid))


def delete(conn, vid: str) -> None:
    with transaction(conn):
        conn.execute("DELETE FROM video_item WHERE video_id = ?", (vid,))
        conn.execute("DELETE FROM video WHERE id = ?", (vid,))


def local_shortlist(conn, cfg, prompt: str, *, projects: list[str] | None = None,
                    k: int = 24) -> list[str]:
    """The local engine: everything that matches the prompt, in the order it
    was filmed. A rough first selection, not a story — Claude does that."""
    hits = search(conn, cfg, prompt, level="segment", k=k, projects=projects)["results"]
    seen, ordered = set(), []
    for h in sorted(hits, key=lambda h: (h.get("capture_date") or "", h["clip_id"], h["t_in"])):
        if h["id"] not in seen:
            seen.add(h["id"])
            ordered.append(h["id"])
    return ordered


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "video"


def export(conn, cfg, vid: str, *, pad: float = timeline.DEFAULT_PAD_S) -> dict:
    """Write cuts/<title>.json (the ID list) and cuts/<title>.fcpxml."""
    v = get(conn, cfg, vid)
    ids = [i["segment_id"] for i in v["items"]]
    if not ids:
        raise VideoError("this video has no moments yet")
    segs = timeline.resolve(conn, [{"id": s} for s in ids])
    if pad:
        timeline.apply_padding(segs, pad)
    cuts = Path(cfg["_root"]) / "cuts"
    cuts.mkdir(exist_ok=True)
    base = cuts / slug(v["title"])
    base.with_suffix(".json").write_text(
        json.dumps({"name": v["title"], "segments": ids}, indent=2) + "\n")
    fcpxml = base.with_suffix(".fcpxml")
    fcpxml.write_text(timeline.emit_fcpxml(v["title"], segs))
    offline = sorted({s["path"] for s in segs if not os.path.exists(s["path"])})
    return {"fcpxml": str(fcpxml), "cut": str(base.with_suffix(".json")),
            "moments": len(segs), "offline_files": offline}


def open_in_resolve(cfg, export: dict, title: str) -> dict:
    """Import the exported timeline into Resolve's open project (a job: it
    may need to open Resolve and wait for it). Also keeps "Workspace ›
    Scripts › Import from Distaph" in Resolve's menu, pointing at it."""
    from common import APP_ROOT
    from engine import jobs, resolve
    if not resolve.installed():
        raise VideoError("DaVinci Resolve isn't installed in /Applications")
    resolve.remember_last(export["fcpxml"], title)
    resolve.install_menu_script(APP_ROOT)
    return jobs.start(cfg, "resolve-import", [export["fcpxml"], title], kind="resolve")
