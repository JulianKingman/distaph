"""Videos (specs/09-native-app.md, "Videos"): one specific edit, made of
moments in order. A moment is either something said (a transcript segment)
or a stretch of picture: the seconds around a frame the vision model
described, or a stretch picked by hand. Only real IDs are ever stored —
segment IDs, or a real clip ID with times inside that clip (the ID rule from
01-architecture.md, Principle 2)."""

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
        "(SELECT coalesce(sum(coalesce(s.t_out, i.t_out) - coalesce(s.t_in, i.t_in)), 0) "
        " FROM video_item i LEFT JOIN segment s ON s.id = i.segment_id "
        " WHERE i.video_id = v.id) AS duration_s "
        "FROM video v ORDER BY v.updated_at DESC")]


def get(conn, cfg, vid: str) -> dict:
    from engine.library import thumb_url
    v = conn.execute("SELECT * FROM video WHERE id = ?", (vid,)).fetchone()
    if v is None:
        raise VideoError(f"no video {vid}")
    items = []
    for r in conn.execute(
            "SELECT i.idx, i.note, i.segment_id, "
            "coalesce(s.t_in, i.t_in) AS t_in, coalesce(s.t_out, i.t_out) AS t_out, "
            "s.text, c.id AS clip_id, c.source_name, c.capture_date, c.path, c.visual_summary, "
            "c.duration_s AS clip_duration_s "
            "FROM video_item i LEFT JOIN segment s ON s.id = i.segment_id "
            "JOIN clip c ON c.id = coalesce(s.clip_id, i.clip_id) "
            "WHERE i.video_id = ? ORDER BY i.idx", (vid,)):
        it = dict(r)
        it["kind"] = "speech" if r["segment_id"] else "picture"
        it["thumb"] = thumb_url(cfg, r["clip_id"])
        it["available"] = os.path.exists(r["path"])
        # The described frame nearest the moment (for a picture moment, the
        # one it was made from: it sits in the middle).
        mid = r["t_in"] if r["segment_id"] else (r["t_in"] + r["t_out"]) / 2
        kf = conn.execute("SELECT caption FROM keyframe WHERE clip_id = ? "
                          "ORDER BY abs(t - ?) LIMIT 1",
                          (r["clip_id"], mid)).fetchone()
        it["shot"] = kf["caption"] if kf else None
        items.append(it)
    return {**dict(v), "items": items}


# A picture moment made from a described frame runs from halfway to the
# frame before to halfway to the frame after, kept between these lengths.
PICTURE_MAX_SIDE_S = 3.0
PICTURE_MIN_S = 2.0
SPAN_RE = re.compile(r"^(clip_[0-9a-f]+)@(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$")


def _clip_for_span(conn, clip_id, t_in, t_out) -> dict:
    c = conn.execute("SELECT id, duration_s, removed_at FROM clip WHERE id = ?",
                     (clip_id,)).fetchone()
    if c is None or c["removed_at"]:
        raise VideoError(f"not a clip in your library: {clip_id}")
    t_in, t_out = float(t_in), float(t_out)
    if not 0 <= t_in < t_out:
        raise VideoError(f"{clip_id}: a moment needs a start before its end ({t_in}–{t_out})")
    if c["duration_s"] and t_out > c["duration_s"] + 0.05:
        raise VideoError(f"{clip_id} is only {c['duration_s']:.1f}s long (asked for "
                         f"{t_in:.1f}–{t_out:.1f})")
    return {"clip_id": clip_id, "t_in": round(t_in, 3), "t_out": round(t_out, 3)}


def keyframe_span(conn, kf_id: str) -> dict:
    """The stretch of picture a described frame stands for."""
    k = conn.execute("SELECT k.clip_id, k.t, c.duration_s FROM keyframe k "
                     "JOIN clip c ON c.id = k.clip_id WHERE k.id = ?", (kf_id,)).fetchone()
    if k is None:
        raise VideoError(f"not a real moment in your library: {kf_id}")
    t, end = k["t"], k["duration_s"] or k["t"] + PICTURE_MAX_SIDE_S
    prev = conn.execute("SELECT max(t) FROM keyframe WHERE clip_id = ? AND t < ?",
                        (k["clip_id"], t)).fetchone()[0]
    nxt = conn.execute("SELECT min(t) FROM keyframe WHERE clip_id = ? AND t > ?",
                       (k["clip_id"], t)).fetchone()[0]
    lo = max(0.0, t - PICTURE_MAX_SIDE_S, (prev + t) / 2 if prev is not None else 0.0)
    hi = min(end, t + PICTURE_MAX_SIDE_S, (t + nxt) / 2 if nxt is not None else end)
    if hi - lo < PICTURE_MIN_S:   # frames close together: widen, inside the clip
        lo = max(0.0, min(lo, t - PICTURE_MIN_S / 2))
        hi = min(end, max(hi, lo + PICTURE_MIN_S))
    return {"clip_id": k["clip_id"], "t_in": round(lo, 3), "t_out": round(hi, 3)}


def normalize(conn, item) -> dict:
    """One moment, as given by the app, Claude or the command line, checked
    against the library:
      "seg_..."                 something said
      "kf_..."                  the picture around a described frame
      "clip_...@12.5-20"        a stretch of a clip, in seconds
      {"segment_id"|"keyframe_id"|"clip_id"+"t_in"+"t_out", "note"}"""
    d = dict(item) if isinstance(item, dict) else {"ref": item}
    note = d.get("note")
    ref = d.get("ref") or d.get("segment_id") or d.get("keyframe_id")
    if ref is None and d.get("clip_id"):
        out = _clip_for_span(conn, d["clip_id"], d.get("t_in", -1), d.get("t_out", -1))
    elif isinstance(ref, str) and ref.startswith("seg_"):
        if not conn.execute("SELECT 1 FROM segment WHERE id = ?", (ref,)).fetchone():
            raise VideoError(f"not a real moment in your library: {ref}")
        out = {"segment_id": ref}
    elif isinstance(ref, str) and ref.startswith("kf_"):
        out = keyframe_span(conn, ref)
    elif isinstance(ref, str) and (m := SPAN_RE.match(ref)):
        out = _clip_for_span(conn, m[1], m[2], m[3])
    else:
        raise VideoError(f"not a real moment in your library: {ref}")
    out["note"] = note
    return out


def _insert(conn, vid: str, start: int, rows: list[dict]):
    conn.executemany(
        "INSERT INTO video_item (video_id, idx, segment_id, clip_id, t_in, t_out, note) "
        "VALUES (?,?,?,?,?,?,?)",
        [(vid, start + n, r.get("segment_id"), r.get("clip_id"), r.get("t_in"),
          r.get("t_out"), r.get("note")) for n, r in enumerate(rows)])


def _check_video(conn, vid: str):
    if not conn.execute("SELECT 1 FROM video WHERE id = ?", (vid,)).fetchone():
        raise VideoError(f"no video {vid}")


def set_items(conn, vid: str, items: list) -> None:
    """Replace the video's moments (see normalize for what an item can be)."""
    rows = [normalize(conn, i) for i in items]
    _check_video(conn, vid)
    with transaction(conn):
        conn.execute("DELETE FROM video_item WHERE video_id = ?", (vid,))
        _insert(conn, vid, 0, rows)
        conn.execute("UPDATE video SET updated_at = ? WHERE id = ?", (now_iso(), vid))


def add_items(conn, vid: str, items: list, note: str | None = None) -> int:
    rows = [normalize(conn, i) for i in items]
    if note:
        for r in rows:
            r["note"] = r["note"] or note
    _check_video(conn, vid)
    with transaction(conn):
        n = conn.execute("SELECT coalesce(max(idx), -1) + 1 FROM video_item "
                         "WHERE video_id = ?", (vid,)).fetchone()[0]
        _insert(conn, vid, n, rows)
        conn.execute("UPDATE video SET updated_at = ? WHERE id = ?", (now_iso(), vid))
    return n + len(rows)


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
    was filmed. Things said, plus described frames where nobody is talking
    (so silent footage can make it in). A rough first selection, not a
    story — Claude does that."""
    said = search(conn, cfg, prompt, level="segment", k=k, projects=projects)["results"]
    seen = search(conn, cfg, prompt, level="keyframe", k=max(4, k // 2),
                  projects=projects)["results"]
    hits = [dict(h, at=h["t_in"]) for h in said]
    for h in seen:
        talking = conn.execute("SELECT 1 FROM segment WHERE clip_id = ? AND t_in <= ? "
                               "AND t_out >= ?", (h["clip_id"], h["t_in"], h["t_in"])).fetchone()
        if not talking:
            hits.append(dict(h, at=h["t_in"]))
    out, done = [], set()
    for h in sorted(hits, key=lambda h: (h.get("capture_date") or "", h["clip_id"], h["at"])):
        if h["id"] not in done:
            done.add(h["id"])
            out.append(h["id"])
    return out


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "video"


def export(conn, cfg, vid: str, *, pad: float = timeline.DEFAULT_PAD_S) -> dict:
    """Write cuts/<title>.json (the ID list) and cuts/<title>.fcpxml."""
    v = get(conn, cfg, vid)
    ids = [{"id": i["segment_id"]} if i["segment_id"] else
           {"clip_id": i["clip_id"], "t_in": i["t_in"], "t_out": i["t_out"]}
           for i in v["items"]]
    if not ids:
        raise VideoError("this video has no moments yet")
    segs = timeline.resolve(conn, ids)
    if pad:
        timeline.apply_padding(segs, pad)
    cuts = Path(cfg["_root"]) / "cuts"
    cuts.mkdir(exist_ok=True)
    base = cuts / slug(v["title"])
    base.with_suffix(".json").write_text(
        json.dumps({"name": v["title"], "segments": [i.get("id", i) for i in ids]}, indent=2) + "\n")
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
