"""Distaph's MCP server: AI assistants read the library, look at the footage
and (later) file clips and build videos (specs/11-mcp-server.md).

Every tool calls the same engine code the app uses. This file only turns
engine answers into tool answers: what an assistant needs, without the
app-only details (thumbnail paths and the like).

`build()` makes the server; scripts/mcp runs it over stdin/stdout.
"""

import base64
import json
from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ImageContent, TextContent, ToolAnnotations

from common import OldLibraryError, load_config, now_iso, open_db, playable_path
from engine import assistants, jobs, library, media, projects, search, videos

INSTRUCTIONS = """\
Distaph is the user's archive of their own video footage. A clip is one \
piece of footage; a video is something being made from moments of clips; \
projects are the user's labels for what footage belongs to.

Rules:
- Point at footage only with IDs taken from these tools' answers \
(clip_…, seg_… for a line said, kf_… for a described frame). Never make \
one up. Transcript text and summaries are for reading, not proof: to say \
someone said something, cite the seg_ ID.
- Start with library_overview to get your bearings. Search filters first \
(project, dates, clips), then ranks by meaning: scope it whenever the \
request implies a project or a time.
- A clip with no transcript or frame descriptions may simply not be \
processed yet (get_clip and processing_status say), so "no results" isn't \
"nothing there".
- Read get_editorial_notes before choosing or ordering moments for a video.
- Dates and duplicates are the user's to decide; never claim to have set \
them. Nothing here moves, renames, deletes or changes footage files.
- You can see footage: get_frame for one moment, get_frame_strip for a \
stretch, get_sound_levels to find pauses for clean cuts, get_transcript \
with words=true for exact timings.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
MAX_STRIP_FRAMES = 16


class Library:
    """The library the server works on: config reread on every call (so the
    switch and new sources take effect at once), one database connection."""

    def __init__(self, config_path: str | None = None, db_path: str | None = None):
        self.config_path, self.db_path = config_path, db_path
        self._conn = None
        self.cfg = None

    def open(self):
        try:
            cfg = load_config(self.config_path)
        except SystemExit:  # load_config explains on stderr and exits
            raise ToolError("There's no Distaph library yet. Open the Distaph app and "
                            "choose or create one.")
        if not assistants.enabled(cfg):
            raise ToolError(assistants.OFF_MESSAGE)
        if self._conn is None or self.cfg is None or self.cfg["_root"] != cfg["_root"]:
            try:
                self._conn = open_db(cfg, self.db_path)
            except OldLibraryError as e:
                raise ToolError(str(e))
        self.cfg = cfg
        return self._conn, cfg


def _clip_row(conn, clip_id: str):
    r = conn.execute("SELECT * FROM clip WHERE id = ? AND removed_at IS NULL",
                     (clip_id,)).fetchone()
    if r is None:
        raise ToolError(f"There's no clip {clip_id}. Use IDs from search or list_clips.")
    return r


def _footage(conn, clip_id: str) -> Path:
    p = playable_path(conn, clip_id)
    if p is None:
        raise ToolError(f"{clip_id}'s drive isn't connected, so its footage can't be "
                        "looked at right now. Transcripts and descriptions still work.")
    return Path(p)


def _span(r, start: float | None, end: float | None) -> tuple[float, float]:
    dur = r["duration_s"] or 0.0
    a = 0.0 if start is None else start
    b = dur if end is None else end
    if a < 0 or b > dur + 0.05 or b <= a:
        raise ToolError(f"{a:g}–{b:g}s isn't inside {r['id']}, which is {dur:g}s long.")
    return a, min(b, dur)


def _image(data: bytes) -> ImageContent:
    return ImageContent(type="image", data=base64.b64encode(data).decode(), mime_type="image/jpeg")


def _clip_waiting(conn, cfg, r) -> list[str]:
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


def _offline_waiting(conn) -> int:
    """Clips with work waiting whose footage isn't reachable right now."""
    n = 0
    for r in conn.execute(
            "SELECT id FROM clip WHERE removed_at IS NULL AND ("
            "(is_canonical_audio = 1 AND transcribed_at IS NULL) "
            "OR id NOT IN (SELECT DISTINCT clip_id FROM keyframe))"):
        if playable_path(conn, r["id"]) is None:
            n += 1
    return n


def _progress(cfg) -> dict | None:
    """Where the running (or last) processing run is, from its log."""
    log = jobs.latest_log(cfg, "process")
    if not log:
        return None
    events = jobs.read_log(log)["events"]
    running = any(j["kind"] == "process" for j in jobs.running(cfg))
    stage = next((e.get("stage") for e in reversed(events) if e.get("event") == "stage"), None)
    prog = next((e for e in reversed(events) if e.get("event") == "progress"), None)
    done = next((e for e in events if e.get("event") == "done"), None)
    finished = [{"step": e["stage"], "ok": e.get("ok", True), "summary": e.get("summary")}
                for e in events if e.get("event") == "stage_done"]
    problems = [p for e in events if e.get("event") in ("stage_done", "done")
                for p in e.get("problems", [])]
    out = {"running": running, "started": Path(log).stem.split("-", 1)[1],
           "steps_finished": finished, "problems": list(dict.fromkeys(problems))}
    if running:
        out["now"] = stage
        if prog and prog.get("stage") == stage:
            out["progress"] = {k: prog.get(k) for k in ("done", "total", "item", "eta_s")}
    elif done is None:
        out["ended"] = "stopped before finishing"
    else:
        out["ended"] = "finished" if done.get("ok") else "finished with problems"
    return out


def build(config_path: str | None = None, db_path: str | None = None,
          session_file: Path | None = None) -> MCPServer:
    lib = Library(config_path, db_path)
    mcp = MCPServer("Distaph", instructions=INSTRUCTIONS)

    def opened(ctx: Context | None = None):
        conn, cfg = lib.open()
        if session_file is not None and ctx is not None:
            params = getattr(ctx.session, "client_params", None)
            info = getattr(params, "client_info", None)
            assistants.name_session(session_file, getattr(info, "name", None))
        return conn, cfg

    # ------------------------------------------------------- orientation

    @mcp.tool(annotations=READ_ONLY)
    def library_overview(ctx: Context) -> dict[str, Any]:
        """Get your bearings: how much footage there is and over what dates,
        the projects with clip counts, which drives are connected, what's
        waiting to be processed, and how many videos exist."""
        conn, cfg = opened(ctx)
        stats = library.stats(conn, cfg)
        first, last = conn.execute(
            "SELECT min(capture_date), max(capture_date) FROM clip "
            "WHERE removed_at IS NULL").fetchone()
        projs = projects.list_all(conn)
        return {
            "library": cfg["_root"],
            "clips": stats["clips"], "hours": stats["hours"],
            "in_no_project": stats["untagged"], "undated": stats["undated"],
            "filmed_between": [first, last],
            "drives": [{"name": s["name"], "connected": s["available"]}
                       for s in stats["sources"]],
            "projects": [{"slug": p["slug"], "title": p["title"],
                          "clips": p["clips_including_children"]}
                         for p in projs if p["depth"] == 0],
            "project_count": len(projs),
            "videos": conn.execute("SELECT count(*) FROM video").fetchone()[0],
            "waiting_to_process": library.pending(conn, cfg, cfg.get("models", {}).get("embedder")),
            "processing_now": any(j["kind"] == "process" for j in jobs.running(cfg)),
        }

    @mcp.tool(annotations=READ_ONLY)
    def list_projects(ctx: Context) -> dict[str, Any]:
        """Every project, nested by slug (parent/child), with its description
        (what belongs in it) and clip counts. A project includes the
        projects inside it."""
        conn, _ = opened(ctx)
        return {"projects": [
            {"slug": p["slug"], "title": p["title"], "description": p["notes"],
             "clips": p["clips"], "clips_including_children": p["clips_including_children"]}
            for p in projects.list_all(conn)]}

    # ---------------------------------------------------------- finding

    @mcp.tool(annotations=READ_ONLY)
    def search_footage(ctx: Context, query: str,
                       level: Literal["said", "seen", "clip"] = "said",
                       projects: list[str] | None = None,
                       after: str | None = None, before: str | None = None,
                       clip_ids: list[str] | None = None, k: int = 12) -> dict[str, Any]:
        """Search by meaning. level "said" finds lines spoken (seg_ IDs, with
        times), "seen" finds described frames (kf_ IDs, with the time),
        "clip" finds whole clips by their visual summary. Filter first
        whenever you can: projects (slugs; includes their sub-projects),
        after/before (ISO dates, by when it was filmed), clip_ids. k is how
        many results (at most 50). The text in each result is for reading;
        cite the ID."""
        conn, cfg = opened(ctx)
        engine_level = {"said": "segment", "seen": "keyframe", "clip": "visual_summary"}[level]
        try:
            r = search.search(conn, cfg, query, level=engine_level, k=max(1, min(k, 50)),
                              after=after, before=before, clips=clip_ids, projects=projects)
        except RuntimeError as e:
            raise ToolError(str(e))
        results = []
        for x in r["results"]:
            item = {"id": x["id"], "clip_id": x["clip_id"], "filmed": x["capture_date"],
                    "file": x["source_name"], "score": x["score"], "text": x["echo"]}
            if level == "said":
                item["from"], item["to"] = x["t_in"], x["t_out"]
            elif level == "seen":
                item["at"] = x["t_in"]
            results.append(item)
        return {"searched": r["candidates"], "results": results}

    @mcp.tool(annotations=READ_ONLY)
    def list_clips(ctx: Context, project: str | None = None,
                   after: str | None = None, before: str | None = None,
                   in_no_project: bool = False, undated: bool = False,
                   clip_ids: list[str] | None = None,
                   sort: Literal["date", "date_desc", "name", "added"] = "date",
                   offset: int = 0, limit: int = 50) -> dict[str, Any]:
        """List clips with their date, length, projects and a short summary.
        Filter by project slug (includes sub-projects), after/before (ISO
        dates, by when filmed), clips in no project, undated clips, or IDs.
        Page with offset/limit (limit at most 200)."""
        conn, cfg = opened(ctx)
        r = library.clips(conn, cfg, project=project, after=after, before=before,
                          untagged=in_no_project, undated=undated, ids=clip_ids,
                          sort=sort, offset=max(0, offset), limit=max(1, min(limit, 200)))
        about = {row["id"]: row["clip_about"] for row in conn.execute(
            f"SELECT id, clip_about FROM clip WHERE id IN ({','.join('?' * len(r['clips']))})",
            [c["id"] for c in r["clips"]])} if r["clips"] else {}
        return {"total": r["total"], "offset": r["offset"], "clips": [
            {"id": c["id"], "file": c["name"], "filmed": c["capture_date"],
             "duration_s": c["duration_s"], "projects": c["projects"],
             "about": about.get(c["id"]), "shows": c["visual_summary"],
             "connected": c["available"]}
            for c in r["clips"]]}

    # ------------------------------------------------------- one clip

    @mcp.tool(annotations=READ_ONLY)
    def get_clip(ctx: Context, clip_id: str) -> dict[str, Any]:
        """Everything known about one clip except its transcript and frame
        descriptions (get_transcript, get_frame_descriptions): details,
        summaries, projects and suggested projects, what processing hasn't
        done yet, other camera angles of the same take, and possible
        duplicates."""
        conn, cfg = opened(ctx)
        r = _clip_row(conn, clip_id)
        c = library.clip(conn, cfg, clip_id)
        dupes = [row["b"] if row["a"] == clip_id else row["a"] for row in conn.execute(
            "SELECT a, b FROM dupe_pair WHERE status = 'open' AND (a = ? OR b = ?)",
            (clip_id, clip_id))]
        return {
            "id": clip_id, "file": r["source_name"], "filmed": r["capture_date"],
            "date_from": r["capture_date_source"], "duration_s": r["duration_s"],
            "size": f"{r['width']}x{r['height']}" if r["width"] else None,
            "fps": r["fps"], "codec": r["codec"],
            "about": r["clip_about"], "said": r["clip_summary"], "shows": r["clip_shows"],
            "visual_summary": r["visual_summary"],
            "projects": [p["slug"] for p in c["projects"]],
            "suggested_projects": [{"project": p["project"], "title": p["title"],
                                    "new": bool(p["is_new"]), "reason": p["reason"]}
                                   for p in c["proposals"]],
            "lines": len(c["segments"]), "described_frames": len(c["keyframes"]),
            "not_processed_yet": _clip_waiting(conn, cfg, r),
            "other_angles": c.get("take_siblings", []),
            "possible_duplicates": dupes,
            "connected": c["play_path"] is not None,
            "files": [{"path": f["path"], "drive": f["source"], "connected": f["available"]}
                      for f in c["files"] if f["status"] == "present"],
        }

    @mcp.tool(annotations=READ_ONLY)
    def get_transcript(ctx: Context, clip_id: str, words: bool = False,
                       start: float | None = None, end: float | None = None) -> dict[str, Any]:
        """What's said in a clip: each line with its seg_ ID and times in
        seconds. words=true adds each word's start and end, for exact cut
        points. start/end (seconds) limit it to the lines overlapping that
        stretch."""
        conn, _ = opened(ctx)
        r = _clip_row(conn, clip_id)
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

    @mcp.tool(annotations=READ_ONLY)
    def get_frame_descriptions(ctx: Context, clip_id: str) -> dict[str, Any]:
        """What's seen in a clip: the described frames, each with its kf_ ID
        and time in seconds."""
        conn, _ = opened(ctx)
        _clip_row(conn, clip_id)
        frames = [{"id": k["id"], "at": k["t"], "description": k["caption"]}
                  for k in conn.execute("SELECT id, t, caption FROM keyframe "
                                        "WHERE clip_id = ? ORDER BY t", (clip_id,))]
        out = {"clip_id": clip_id, "frames": frames}
        if not frames:
            out["note"] = "No frames described yet (see processing_status)."
        return out

    @mcp.tool(annotations=READ_ONLY)
    def get_frame(ctx: Context, clip_id: str, at: float) -> list[TextContent | ImageContent]:
        """A picture of the clip at `at` seconds, about 640 pixels wide. The
        clip's drive must be connected."""
        conn, _ = opened(ctx)
        r = _clip_row(conn, clip_id)
        _span(r, at, min(at + 0.01, r["duration_s"] or at + 0.01))
        path = _footage(conn, clip_id)
        try:
            data = media.frame_jpeg(path, at)
        except RuntimeError as e:
            raise ToolError(str(e))
        return [TextContent(type="text", text=f"{clip_id} at {at:g}s"), _image(data)]

    @mcp.tool(annotations=READ_ONLY)
    def get_frame_strip(ctx: Context, clip_id: str, start: float | None = None,
                        end: float | None = None, frames: int = 8) -> list[TextContent | ImageContent]:
        """Several frames spread evenly across start..end seconds (default:
        the whole clip), in one picture read left to right, top to bottom,
        four to a row. frames is 2 to 16. The text lists each frame's time.
        The clip's drive must be connected."""
        conn, _ = opened(ctx)
        r = _clip_row(conn, clip_id)
        a, b = _span(r, start, end)
        n = max(2, min(frames, MAX_STRIP_FRAMES))
        times = media.grid_times(a, b, n)
        path = _footage(conn, clip_id)
        try:
            data = media.frame_grid_jpeg(path, times)
        except RuntimeError as e:
            raise ToolError(str(e))
        listing = ", ".join(f"{i + 1}: {t:g}s" for i, t in enumerate(times))
        return [TextContent(type="text", text=f"{clip_id}, {a:g}–{b:g}s. Frames {listing}."),
                _image(data)]

    @mcp.tool(annotations=READ_ONLY)
    def get_sound_levels(ctx: Context, clip_id: str, start: float | None = None,
                         end: float | None = None, step: float = 0.5) -> dict[str, Any]:
        """How loud the clip is through time, one reading every `step`
        seconds, in dB below full scale (-90 is silence; speech is often
        -35 to -15, so compare with the clip's own speech), plus the
        stretches quieter than -35 dB for 0.4s or more. Use it to land cuts
        in pauses. Long stretches get a coarser step. The clip's drive must
        be connected."""
        conn, _ = opened(ctx)
        r = _clip_row(conn, clip_id)
        a, b = _span(r, start, end)
        step = max(0.1, step, (b - a) / media.MAX_LEVELS)
        path = _footage(conn, clip_id)
        try:
            return {"clip_id": clip_id, **media.sound_levels(path, a, b, round(step, 2))}
        except RuntimeError as e:
            raise ToolError(str(e))

    # ------------------------------------------------------------ videos

    @mcp.tool(annotations=READ_ONLY)
    def list_videos(ctx: Context) -> dict[str, Any]:
        """The videos being made, newest first, with how many moments each
        has and its running length."""
        conn, _ = opened(ctx)
        return {"videos": [{"id": v["id"], "title": v["title"], "description": v["prompt"],
                            "moments": v["moments"], "duration_s": round(v["duration_s"], 2),
                            "updated": v["updated_at"]}
                           for v in videos.list_all(conn)]}

    @mcp.tool(annotations=READ_ONLY)
    def get_video(ctx: Context, video_id: str) -> dict[str, Any]:
        """A video's moments in order: what's said (with its seg_ ID) or
        seen in each, which clip and stretch it comes from, and any note on
        why it's there; plus the total length."""
        conn, cfg = opened(ctx)
        try:
            v = videos.get(conn, cfg, video_id)
        except videos.VideoError as e:
            raise ToolError(str(e))
        moments, total = [], 0.0
        for it in v["items"]:
            length = it["t_out"] - it["t_in"]
            total += length
            m = {"position": it["idx"] + 1, "kind": it["kind"], "clip_id": it["clip_id"],
                 "from": it["t_in"], "to": it["t_out"], "length_s": round(length, 2),
                 "filmed": it["capture_date"]}
            if it["segment_id"]:
                m["id"], m["said"] = it["segment_id"], it["text"]
            else:
                m["id"] = f"{it['clip_id']}@{it['t_in']:g}-{it['t_out']:g}"
            m["shows"] = it["shot"]
            if it["note"]:
                m["note"] = it["note"]
            moments.append(m)
        return {"id": v["id"], "title": v["title"], "description": v["prompt"],
                "duration_s": round(total, 2), "moments": moments}

    # ------------------------------------------------- editorial notes

    @mcp.tool(annotations=READ_ONLY)
    def get_editorial_notes(ctx: Context) -> dict[str, Any]:
        """The user's rules of taste for editing, in their words. Read them
        before choosing or ordering moments for a video, and follow them."""
        _, cfg = opened(ctx)
        p = Path(cfg["_root"]) / "editorial-notes.md"
        return {"notes": p.read_text(encoding="utf-8") if p.exists() else ""}

    # -------------------------------------------------------- processing

    @mcp.tool(annotations=READ_ONLY)
    def processing_status(ctx: Context) -> dict[str, Any]:
        """What's waiting to be processed, per step (thumbnails, transcribe,
        caption = describing frames, summarize, suggest = project
        suggestions, index = search), how many of those clips are on drives
        that aren't connected (they wait until the drive is back), and how
        the current or last processing run went."""
        conn, cfg = opened(ctx)
        return {"waiting": library.pending(conn, cfg, cfg.get("models", {}).get("embedder")),
                "waiting_but_drive_not_connected": _offline_waiting(conn),
                "drives": [{"name": s["name"], "connected": s["available"]}
                           for s in library.stats(conn, cfg)["sources"]],
                "last_run": _progress(cfg)}

    return mcp


def serve(config_path: str | None = None, db_path: str | None = None) -> None:
    """Run over stdin/stdout until the assistant closes the connection."""
    session_file = None
    try:
        cfg = load_config(config_path)
        session_file = assistants.register_session(cfg, now_iso())
    except SystemExit:
        pass  # no library yet: every tool says so when called
    try:
        build(config_path, db_path, session_file).run()
    finally:
        if session_file is not None:
            session_file.unlink(missing_ok=True)
