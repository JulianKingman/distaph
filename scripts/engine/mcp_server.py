"""Distaph's MCP server: AI assistants read the library, look at the footage
and (later) file clips and build videos (specs/11-mcp-server.md).

It is a messenger (specs/13-one-engine.md): every tool sends an engine
command to the open app's engine and passes the answer back, shaped for an
assistant (without app-only details such as thumbnail paths). It never opens
the database. When the app isn't open, every tool says so.

`build()` makes the server; scripts/mcp runs it over stdin/stdout.
"""

from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ImageContent, TextContent, ToolAnnotations

from common import load_config, now_iso
from engine import assistants, rpc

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


class Engine:
    """The open app's engine for the library the app last opened. The
    config is reread on every call, so switching libraries in the app takes
    effect at once."""

    def __init__(self, config_path: str | None = None):
        self.config_path = config_path

    def cfg(self):
        try:
            return load_config(self.config_path)
        except SystemExit:  # load_config explains on stderr and exits
            raise ToolError("There's no Distaph library yet. Open the Distaph app and "
                            "choose or create one.")

    def __call__(self, cmd: str, args: dict | None = None):
        try:
            return rpc.call(self.cfg(), cmd, args, origin=rpc.ASSISTANT)
        except (rpc.EngineUnavailable, rpc.EngineRefused) as e:
            raise ToolError(str(e))


def _picture(r: dict) -> list[TextContent | ImageContent]:
    return [TextContent(type="text", text=r["text"]),
            ImageContent(type="image", data=r["jpeg"], mime_type="image/jpeg")]


def build(config_path: str | None = None, session_file: Path | None = None) -> MCPServer:
    engine = Engine(config_path)
    mcp = MCPServer("Distaph", instructions=INSTRUCTIONS)

    def ask(ctx: Context | None, cmd: str, args: dict | None = None):
        if session_file is not None and ctx is not None:
            params = getattr(ctx.session, "client_params", None)
            info = getattr(params, "client_info", None)
            assistants.name_session(session_file, getattr(info, "name", None))
        return engine(cmd, args)

    # ------------------------------------------------------- orientation

    @mcp.tool(annotations=READ_ONLY)
    def library_overview(ctx: Context) -> dict[str, Any]:
        """Get your bearings: how much footage there is and over what dates,
        the projects with clip counts, which drives are connected, what's
        waiting to be processed, and how many videos exist."""
        o = ask(ctx, "library.overview")
        stats = o["stats"]
        return {
            "library": o["library"],
            "clips": stats["clips"], "hours": stats["hours"],
            "in_no_project": stats["untagged"], "undated": stats["undated"],
            "filmed_between": o["filmed_between"],
            "drives": [{"name": s["name"], "connected": s["available"]}
                       for s in stats["sources"]],
            "projects": [{"slug": p["slug"], "title": p["title"],
                          "clips": p["clips_including_children"]}
                         for p in o["projects"] if p["depth"] == 0],
            "project_count": len(o["projects"]),
            "videos": o["videos"],
            "waiting_to_process": o["pending"],
            "processing_now": o["processing_now"],
        }

    @mcp.tool(annotations=READ_ONLY)
    def list_projects(ctx: Context) -> dict[str, Any]:
        """Every project, nested by slug (parent/child), with its description
        (what belongs in it) and clip counts. A project includes the
        projects inside it."""
        return {"projects": [
            {"slug": p["slug"], "title": p["title"], "description": p["notes"],
             "clips": p["clips"], "clips_including_children": p["clips_including_children"]}
            for p in ask(ctx, "projects.list")]}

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
        engine_level = {"said": "segment", "seen": "keyframe", "clip": "visual_summary"}[level]
        r = ask(ctx, "search", {"query": query, "level": engine_level, "k": max(1, min(k, 50)),
                                "after": after, "before": before, "clips": clip_ids,
                                "projects": projects})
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
                   sort: Literal["date", "date_desc", "name", "name_desc",
                                 "added", "added_asc"] = "date",
                   offset: int = 0, limit: int = 50) -> dict[str, Any]:
        """List clips with when they were filmed and when they were added to
        the library, their length, projects and a short summary.
        Filter by project slug (includes sub-projects), after/before (ISO
        dates, by when filmed), clips in no project, undated clips, or IDs.
        sort "added" puts the most recently added first, "added_asc" last;
        clips added in the same scan share an "added" time.
        Page with offset/limit (limit at most 200)."""
        r = ask(ctx, "library.clips", {
            "project": project, "after": after, "before": before,
            "untagged": in_no_project, "undated": undated, "ids": clip_ids,
            "sort": sort, "offset": max(0, offset), "limit": max(1, min(limit, 200))})
        return {"total": r["total"], "offset": r["offset"], "clips": [
            {"id": c["id"], "file": c["name"], "filmed": c["capture_date"],
             "added": c["ingested_at"],
             "duration_s": c["duration_s"], "projects": c["projects"],
             "about": c["about"], "shows": c["visual_summary"],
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
        c = ask(ctx, "library.clip", {"id": clip_id})
        return {
            "id": clip_id, "file": c["source_name"], "filmed": c["capture_date"],
            "date_from": c["capture_date_source"], "added": c["ingested_at"],
            "duration_s": c["duration_s"],
            "size": f"{c['width']}x{c['height']}" if c["width"] else None,
            "fps": c["fps"], "codec": c["codec"],
            "about": c["clip_about"], "said": c["clip_summary"], "shows": c["clip_shows"],
            "visual_summary": c["visual_summary"],
            "projects": [p["slug"] for p in c["projects"]],
            "suggested_projects": [{"project": p["project"], "title": p["title"],
                                    "new": bool(p["is_new"]), "reason": p["reason"]}
                                   for p in c["proposals"]],
            "lines": len(c["segments"]), "described_frames": len(c["keyframes"]),
            "not_processed_yet": c["waiting"],
            "other_angles": [a["id"] for a in c["angles"]],
            "possible_duplicates": c["possible_duplicates"],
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
        return ask(ctx, "clips.transcript", {"clip_id": clip_id, "words": words,
                                             "start": start, "end": end})

    @mcp.tool(annotations=READ_ONLY)
    def get_frame_descriptions(ctx: Context, clip_id: str) -> dict[str, Any]:
        """What's seen in a clip: the described frames, each with its kf_ ID
        and time in seconds."""
        return ask(ctx, "clips.keyframes", {"clip_id": clip_id})

    @mcp.tool(annotations=READ_ONLY)
    def get_frame(ctx: Context, clip_id: str, at: float) -> list[TextContent | ImageContent]:
        """A picture of the clip at `at` seconds, about 640 pixels wide. The
        clip's drive must be connected."""
        return _picture(ask(ctx, "clips.frame", {"clip_id": clip_id, "at": at}))

    @mcp.tool(annotations=READ_ONLY)
    def get_frame_strip(ctx: Context, clip_id: str, start: float | None = None,
                        end: float | None = None, frames: int = 8) -> list[TextContent | ImageContent]:
        """Several frames spread evenly across start..end seconds (default:
        the whole clip), in one picture read left to right, top to bottom,
        four to a row. frames is 2 to 16. The text lists each frame's time.
        The clip's drive must be connected."""
        return _picture(ask(ctx, "clips.frame_strip", {"clip_id": clip_id, "start": start,
                                                       "end": end, "frames": frames}))

    @mcp.tool(annotations=READ_ONLY)
    def get_sound_levels(ctx: Context, clip_id: str, start: float | None = None,
                         end: float | None = None, step: float = 0.5) -> dict[str, Any]:
        """How loud the clip is through time, one reading every `step`
        seconds, in dB below full scale (-90 is silence; speech is often
        -35 to -15, so compare with the clip's own speech), plus the
        stretches quieter than -35 dB for 0.4s or more. Use it to land cuts
        in pauses. Long stretches get a coarser step. The clip's drive must
        be connected."""
        return ask(ctx, "clips.sound_levels", {"clip_id": clip_id, "start": start,
                                               "end": end, "step": step})

    # ------------------------------------------------------------ videos

    @mcp.tool(annotations=READ_ONLY)
    def list_videos(ctx: Context) -> dict[str, Any]:
        """The videos being made, newest first, with how many moments each
        has and its running length."""
        return {"videos": [{"id": v["id"], "title": v["title"], "description": v["prompt"],
                            "moments": v["moments"], "duration_s": round(v["duration_s"], 2),
                            "updated": v["updated_at"]}
                           for v in ask(ctx, "videos.list")]}

    @mcp.tool(annotations=READ_ONLY)
    def get_video(ctx: Context, video_id: str) -> dict[str, Any]:
        """A video's moments in order: what's said (with its seg_ ID) or
        seen in each, which clip and stretch it comes from, and any note on
        why it's there; plus the total length."""
        v = ask(ctx, "videos.get", {"id": video_id})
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
        return {"notes": ask(ctx, "notes.get")}

    # -------------------------------------------------------- processing

    @mcp.tool(annotations=READ_ONLY)
    def processing_status(ctx: Context) -> dict[str, Any]:
        """What's waiting to be processed, per step (thumbnails, transcribe,
        caption = describing frames, summarize, suggest = project
        suggestions, index = search), how many of those clips are on drives
        that aren't connected (they wait until the drive is back), and how
        the current or last processing run went."""
        return ask(ctx, "processing.status")

    return mcp


def serve(config_path: str | None = None) -> None:
    """Run over stdin/stdout until the assistant closes the connection."""
    session_file = None
    try:
        cfg = load_config(config_path)
        session_file = assistants.register_session(cfg, now_iso())
    except SystemExit:
        pass  # no library yet: every tool says so when called
    try:
        build(config_path, session_file).run()
    finally:
        if session_file is not None:
            session_file.unlink(missing_ok=True)
