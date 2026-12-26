"""The MCP server for AI assistants (specs/11-mcp-server.md): the off switch,
the read-only tools against a processed test library, and connecting
assistants. The server works through the open app's engine
(specs/13-one-engine.md), so each test starts one.

Run:  uv run --python 3.13 --with pytest --with "mcp>=2.4,<3" pytest tests/
"""

import base64
import json
import sys
from datetime import datetime

import pytest

from conftest import SCRIPTS, STUBS, child_env, make_clip, rows, run_process

sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(STUBS))

from mcp import Client, StdioServerParameters  # noqa: E402

from common import load_config, open_db  # noqa: E402
from engine import assistants, jobs, library, mcp_server, videos  # noqa: E402


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def lib(env, engine):
    """A processed library: one clip with speech, then a quiet stretch, open
    in the app (its engine running)."""
    make_clip(env.footage / "a.mov", duration=4, freq=440,
              creation_time="2024-05-01T10:00:00Z")
    run_process(env)
    cfg = load_config(str(env.cfg))
    env.clip_id = rows(env, "SELECT id FROM clip")[0]["id"]
    env.conn = open_db(cfg, str(env.db))
    env.app = engine()
    return env


def server(e):
    return mcp_server.build(str(e.cfg))


def switch(e, on: bool):
    assistants.set_enabled(load_config(str(e.cfg)), on)


async def call(client, tool, args=None):
    r = await client.call_tool(tool, args or {})
    assert not r.is_error, r.content
    return r


# ------------------------------------------------------------------ switch

@pytest.mark.anyio
async def test_off_until_switched_on_and_shares_nothing(lib):
    async with Client(server(lib)) as client:
        r = await client.call_tool("library_overview", {})
        assert r.is_error
        assert "switched off" in r.content[0].text
        r = await client.call_tool("get_transcript", {"clip_id": lib.clip_id})
        assert r.is_error and lib.clip_id not in r.content[0].text
        switch(lib, True)  # takes effect without restarting the server
        r = await call(client, "library_overview")
        assert r.structured_content["clips"] == 1
        switch(lib, False)
        assert (await client.call_tool("library_overview", {})).is_error


def test_switch_keeps_the_rest_of_the_config(env):
    before = env.cfg.read_text()
    assistants.set_enabled(load_config(str(env.cfg)), True)
    assistants.set_enabled(load_config(str(env.cfg)), True)
    cfg = load_config(str(env.cfg))
    assert assistants.enabled(cfg)
    assert cfg["sources"][0]["name"] == "Footage"
    assert env.cfg.read_text().count("[assistants]") == 1
    assistants.set_enabled(cfg, False)
    assert not assistants.enabled(load_config(str(env.cfg)))
    assert "[[sources]]" in env.cfg.read_text() and "[models]" in before


# ------------------------------------------------------------- the tools

@pytest.mark.anyio
async def test_reading_the_library(lib):
    switch(lib, True)
    async with Client(server(lib)) as client:
        names = {t.name for t in (await client.list_tools()).tools}
        assert {"library_overview", "list_projects", "search_footage", "list_clips",
                "get_clip", "get_transcript", "get_frame_descriptions", "get_frame",
                "get_frame_strip", "get_sound_levels", "list_videos", "get_video",
                "get_editorial_notes", "processing_status"} <= names
        assert all(t.annotations.read_only_hint for t in (await client.list_tools()).tools)

        ov = (await call(client, "library_overview")).structured_content
        assert ov["clips"] == 1 and ov["drives"] == [{"name": "Footage", "connected": True}]
        assert ov["filmed_between"][0].startswith("2024-05-01")

        clips = (await call(client, "list_clips")).structured_content
        assert clips["total"] == 1 and clips["clips"][0]["id"] == lib.clip_id
        added = clips["clips"][0]["added"]
        assert datetime.fromisoformat(added).tzinfo is not None

        clip = (await call(client, "get_clip", {"clip_id": lib.clip_id})).structured_content
        assert clip["not_processed_yet"] == [] and clip["lines"] == 2
        assert clip["added"] == added
        assert clip["suggested_projects"][0]["title"] == "Stub Project"

        tr = (await call(client, "get_transcript",
                         {"clip_id": lib.clip_id, "words": True})).structured_content
        first = tr["lines"][0]
        assert first["id"].startswith(f"seg_{lib.clip_id.removeprefix('clip_')}")
        assert first["words"][0] == {"word": "Hello", "from": 0.0, "to": 0.5}
        later = (await call(client, "get_transcript",
                            {"clip_id": lib.clip_id, "start": 2.0})).structured_content
        assert [l["text"] for l in later["lines"]] == ["Second sentence here."]

        found = (await call(client, "search_footage", {"query": "second"})).structured_content
        assert found["results"][0]["id"] == tr["lines"][1]["id"]
        assert found["results"][0]["from"] == 1.5

        kf = (await call(client, "get_frame_descriptions",
                         {"clip_id": lib.clip_id})).structured_content
        assert kf["frames"] and kf["frames"][0]["id"].startswith("kf_")

        status = (await call(client, "processing_status")).structured_content
        assert status["waiting"]["transcribe"] == 0
        assert status["last_run"] is None  # processed directly, not as a job

        notes = (await call(client, "get_editorial_notes")).structured_content
        assert notes == {"notes": ""}  # the test library has none


def test_progress_of_a_processing_run(env):
    cfg = load_config(str(env.cfg))
    log = jobs.jobs_dir(cfg) / "process-20261219-101500.jsonl"
    events = [{"event": "start", "stages": ["scan", "transcribe"]},
              {"event": "stage", "stage": "scan"},
              {"event": "stage_done", "stage": "scan", "ok": True, "summary": "1 new clip",
               "problems": []},
              {"event": "stage", "stage": "transcribe"},
              {"event": "progress", "stage": "transcribe", "done": 1, "total": 3,
               "item": "a.mov", "eta_s": 40}]
    log.write_text("".join(json.dumps(e) + "\n" for e in events))
    p = library.last_run(cfg)
    assert p["running"] is False and p["ended"] == "stopped before finishing"
    assert p["steps_finished"] == [{"step": "scan", "ok": True, "summary": "1 new clip"}]
    log.write_text(log.read_text() + json.dumps(
        {"event": "done", "ok": False, "problems": ["The Photos drive isn't connected."]}) + "\n")
    p = library.last_run(cfg)
    assert p["ended"] == "finished with problems"
    assert p["problems"] == ["The Photos drive isn't connected."]


@pytest.mark.anyio
async def test_looking_and_listening(lib):
    switch(lib, True)
    async with Client(server(lib)) as client:
        r = await call(client, "get_frame", {"clip_id": lib.clip_id, "at": 1.0})
        img = r.content[1]
        assert img.type == "image" and img.mime_type == "image/jpeg"
        assert base64.b64decode(img.data)[:2] == b"\xff\xd8"

        r = await call(client, "get_frame_strip",
                       {"clip_id": lib.clip_id, "start": 0, "end": 4, "frames": 4})
        assert "1: 0.5s, 2: 1.5s, 3: 2.5s, 4: 3.5s" in r.content[0].text
        assert r.content[1].type == "image"

        snd = (await call(client, "get_sound_levels",
                          {"clip_id": lib.clip_id, "step": 1.0})).structured_content
        assert [x["t"] for x in snd["levels"]] == [0.0, 1.0, 2.0, 3.0]
        assert all(-30 < x["db"] < -5 for x in snd["levels"])  # a steady tone
        assert snd["quiet"] == []


@pytest.mark.anyio
async def test_made_up_ids_and_bad_times_are_refused(lib):
    switch(lib, True)
    async with Client(server(lib)) as client:
        r = await client.call_tool("get_clip", {"clip_id": "clip_deadbeef"})
        assert r.is_error and "unknown clip clip_deadbeef" in r.content[0].text
        r = await client.call_tool("get_frame", {"clip_id": lib.clip_id, "at": 9})
        assert r.is_error and "isn't inside" in r.content[0].text
        r = await client.call_tool("get_video", {"video_id": "vid_99"})
        assert r.is_error


@pytest.mark.anyio
async def test_offline_footage_says_which_drive(lib):
    switch(lib, True)
    (lib.footage / "a.mov").rename(lib.footage.parent / "elsewhere.mov")
    async with Client(server(lib)) as client:
        r = await client.call_tool("get_frame", {"clip_id": lib.clip_id, "at": 1})
        assert r.is_error and "drive isn't connected" in r.content[0].text
        # what's already known still works
        await call(client, "get_transcript", {"clip_id": lib.clip_id})


@pytest.mark.anyio
async def test_videos(lib):
    switch(lib, True)
    v = videos.create(lib.conn, "Tone", "a test")
    seg = rows(lib, "SELECT id FROM segment ORDER BY idx")[1]["id"]
    videos.set_items(lib.conn, v["id"], [seg, f"{lib.clip_id}@0-1.5"])
    async with Client(server(lib)) as client:
        lst = (await call(client, "list_videos")).structured_content
        assert lst["videos"][0]["moments"] == 2
        got = (await call(client, "get_video", {"video_id": v["id"]})).structured_content
        assert [m["id"] for m in got["moments"]] == [seg, f"{lib.clip_id}@0-1.5"]
        assert got["moments"][0]["said"] == "Second sentence here."
        assert got["duration_s"] == pytest.approx(1.4 + 1.5)


@pytest.mark.anyio
async def test_runs_over_stdio_as_an_assistant_starts_it(lib):
    """Started as a program, the way Claude Code or Codex would."""
    switch(lib, True)
    params = StdioServerParameters(
        command=sys.executable,
        args=[str(SCRIPTS / "mcp"), "--config", str(lib.cfg)],
        env=child_env())
    async with Client(params) as client:
        r = await call(client, "list_clips")
        assert r.structured_content["total"] == 1
        sessions = assistants.sessions(load_config(str(lib.cfg)))
        assert len(sessions) == 1 and sessions[0]["client"]
    assert assistants.sessions(load_config(str(lib.cfg))) == []


# ------------------------------------------------------ connecting

def test_connect_claude_desktop(tmp_path, monkeypatch):
    app = tmp_path / "Claude.app"
    app.mkdir()
    conf = tmp_path / "claude_desktop_config.json"
    conf.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "keep": 1}))
    monkeypatch.setattr(assistants, "CLAUDE_DESKTOP_APP", app)
    monkeypatch.setattr(assistants, "CLAUDE_DESKTOP_CONFIG", conf)
    desktop = lambda: next(c for c in assistants.clients() if c["id"] == "claude-desktop")
    assert desktop()["installed"] and not desktop()["connected"]
    assistants.connect("claude-desktop")
    data = json.loads(conf.read_text())
    assert data["mcpServers"]["distaph"]["args"][-1].endswith("scripts/mcp")
    assert data["mcpServers"]["distaph"]["command"].endswith("/uv")
    assert data["mcpServers"]["other"] == {"command": "x"} and data["keep"] == 1
    assert desktop()["connected"]
    assistants.disconnect("claude-desktop")
    assert "distaph" not in json.loads(conf.read_text())["mcpServers"]


def test_connect_uses_each_assistants_own_command(monkeypatch, tmp_path):
    calls = []

    class Done:
        returncode, stdout, stderr = 0, "[]", ""

    monkeypatch.setattr(assistants, "_which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(assistants, "_run", lambda args: calls.append(args) or Done())
    assistants.connect("claude-code")
    assistants.connect("codex")
    cmd = assistants.server_command()
    assert ["/bin/claude", "mcp", "add", "--scope", "user", "distaph", "--", *cmd] in calls
    assert ["/bin/codex", "mcp", "add", "distaph", "--", *cmd] in calls
    with pytest.raises(ValueError):
        assistants.connect("something-else")
