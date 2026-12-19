"""Looking closely at one clip: its lines with word timings, its described
frames, pictures of it, and how loud it is through time.

The app and assistants (through the MCP server) use these same commands
(specs/13-one-engine.md).
"""

import base64
import json
from pathlib import Path

from common import playable_path
from engine import media

MAX_STRIP_FRAMES = 16


class ClipError(ValueError):
    pass


def require(conn, clip_id: str):
    r = conn.execute("SELECT * FROM clip WHERE id = ? AND removed_at IS NULL",
                     (clip_id,)).fetchone()
    if r is None:
        raise ClipError(f"There's no clip {clip_id}.")
    return r


def footage(conn, clip_id: str) -> Path:
    p = playable_path(conn, clip_id)
    if p is None:
        raise ClipError(f"{clip_id}'s drive isn't connected, so its footage can't be "
                        "looked at right now. Transcripts and descriptions still work.")
    return Path(p)


def span(r, start: float | None, end: float | None) -> tuple[float, float]:
    dur = r["duration_s"] or 0.0
    a = 0.0 if start is None else start
    b = dur if end is None else end
    if a < 0 or b > dur + 0.05 or b <= a:
        raise ClipError(f"{a:g}–{b:g}s isn't inside {r['id']}, which is {dur:g}s long.")
    return a, min(b, dur)


def waiting(conn, cfg, r) -> list[str]:
    """What processing hasn't done yet for this clip, in plain words."""
    out = []
    if r["is_canonical_audio"] and r["transcribed_at"] is None:
        out.append("transcript")
    if not conn.execute("SELECT 1 FROM keyframe WHERE clip_id = ? LIMIT 1", (r["id"],)).fetchone():
        out.append("frame descriptions")
    if r["clip_about"] is None:
        out.append("summary")
    embedder = cfg.get("models", {}).get("embedder")
    if embedder and conn.execute(
            "SELECT 1 FROM segment s WHERE s.clip_id = ? AND NOT EXISTS (SELECT 1 FROM embedding e "
            "WHERE e.ref_type = 'segment' AND e.ref_id = s.id AND e.model = ?) LIMIT 1",
            (r["id"], embedder)).fetchone():
        out.append("search index")
    return out


def possible_duplicates(conn, clip_id: str) -> list[str]:
    return [row["b"] if row["a"] == clip_id else row["a"] for row in conn.execute(
        "SELECT a, b FROM dupe_pair WHERE status = 'open' AND (a = ? OR b = ?)",
        (clip_id, clip_id))]


def transcript(conn, clip_id: str, words: bool = False,
               start: float | None = None, end: float | None = None) -> dict:
    r = require(conn, clip_id)
    sql = "SELECT id, t_in, t_out, text, words_json FROM segment WHERE clip_id = ?"
    params: list = [clip_id]
    if start is not None:
        sql += " AND t_out > ?"; params.append(start)
    if end is not None:
        sql += " AND t_in < ?"; params.append(end)
    lines = []
    for s in conn.execute(sql + " ORDER BY idx", params):
        line = {"id": s["id"], "from": s["t_in"], "to": s["t_out"], "text": s["text"]}
        if words:
            line["words"] = [{"word": w["w"].strip(), "from": w["t0"], "to": w["t1"]}
                             for w in json.loads(s["words_json"] or "[]")]
        lines.append(line)
    out = {"clip_id": clip_id, "lines": lines}
    if not r["is_canonical_audio"]:
        out["note"] = ("This clip's sound is taken from another angle of the same take "
                       "(see other_angles in get_clip), so it has no transcript of its own.")
    elif r["transcribed_at"] is None:
        out["note"] = "Not transcribed yet (see processing_status)."
    return out


def keyframes(conn, clip_id: str) -> dict:
    require(conn, clip_id)
    frames = [{"id": k["id"], "at": k["t"], "description": k["caption"]}
              for k in conn.execute("SELECT id, t, caption FROM keyframe "
                                    "WHERE clip_id = ? ORDER BY t", (clip_id,))]
    out = {"clip_id": clip_id, "frames": frames}
    if not frames:
        out["note"] = "No frames described yet (see processing_status)."
    return out


def _jpeg(data: bytes) -> str:
    return base64.b64encode(data).decode()


def frame(conn, clip_id: str, at: float) -> dict:
    """One picture about 640 pixels wide, as base64 JPEG."""
    r = require(conn, clip_id)
    span(r, at, min(at + 0.01, r["duration_s"] or at + 0.01))
    data = media.frame_jpeg(footage(conn, clip_id), at)
    return {"text": f"{clip_id} at {at:g}s", "jpeg": _jpeg(data)}


def frame_strip(conn, clip_id: str, start: float | None = None,
                end: float | None = None, frames: int = 8) -> dict:
    r = require(conn, clip_id)
    a, b = span(r, start, end)
    times = media.grid_times(a, b, max(2, min(frames, MAX_STRIP_FRAMES)))
    data = media.frame_grid_jpeg(footage(conn, clip_id), times)
    listing = ", ".join(f"{i + 1}: {t:g}s" for i, t in enumerate(times))
    return {"text": f"{clip_id}, {a:g}–{b:g}s. Frames {listing}.", "jpeg": _jpeg(data)}


def sound_levels(conn, clip_id: str, start: float | None = None,
                 end: float | None = None, step: float = 0.5) -> dict:
    r = require(conn, clip_id)
    a, b = span(r, start, end)
    step = max(0.1, step, (b - a) / media.MAX_LEVELS)
    return {"clip_id": clip_id,
            **media.sound_levels(footage(conn, clip_id), a, b, round(step, 2))}
