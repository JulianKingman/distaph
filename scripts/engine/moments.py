"""Moments as people see them. A moment is something said (a segment) or a
stretch of picture (a clip with times); videos, narratives and stories all
hold them (specs/09-native-app.md "Moment", specs/12-stories.md). Checking a
moment against the library is videos.normalize; this module describes one."""

import os

COLUMNS = ("segment_id", "clip_id", "t_in", "t_out")


def describe(conn, cfg, row: dict) -> dict:
    """The moment in `row` (segment_id, or clip_id + t_in/t_out; other keys
    are kept), with what's said, its clip, a thumbnail, whether the footage
    can play right now, and the described frame nearest to it."""
    from engine.library import thumb_url
    it = dict(row)
    if it.get("segment_id"):
        s = conn.execute("SELECT clip_id, t_in, t_out, text FROM segment WHERE id = ?",
                         (it["segment_id"],)).fetchone()
        it.update(clip_id=s["clip_id"], t_in=s["t_in"], t_out=s["t_out"], text=s["text"],
                  kind="speech")
    else:
        it.update(text=None, kind="picture")
    c = conn.execute("SELECT source_name, capture_date, path, visual_summary, "
                     "duration_s FROM clip WHERE id = ?", (it["clip_id"],)).fetchone()
    it.update(source_name=c["source_name"], capture_date=c["capture_date"], path=c["path"],
              visual_summary=c["visual_summary"], clip_duration_s=c["duration_s"],
              thumb=thumb_url(cfg, it["clip_id"]), available=os.path.exists(c["path"]))
    # The described frame nearest the moment (for a picture moment, the one
    # it was made from: it sits in the middle).
    mid = it["t_in"] if it["kind"] == "speech" else (it["t_in"] + it["t_out"]) / 2
    kf = conn.execute("SELECT caption FROM keyframe WHERE clip_id = ? "
                      "ORDER BY abs(t - ?) LIMIT 1", (it["clip_id"], mid)).fetchone()
    it["shot"] = kf["caption"] if kf else None
    return it


def same(a: dict, b: dict) -> bool:
    """The same moment, however it was stored."""
    return all(a.get(k) == b.get(k) for k in COLUMNS)
