"""The processing job (progress events, suggestions) and the engine server
(JSON Lines requests, save after changes)."""

import json
import os
import subprocess
import sys
import time

import pytest

from conftest import SCRIPTS, child_env, make_clip, rows, run_process, run_script


def test_process_runs_every_stage_and_reports_progress(env):
    (env.footage / "music").mkdir()
    make_clip(env.footage / "music" / "a.mov", duration=4, freq=440,
              creation_time="2024-05-01T10:00:00Z")
    events = run_process(env)
    stages = [e["stage"] for e in events if e["event"] == "stage_done"]
    assert stages == ["scan", "thumbnails", "duplicates", "transcribe", "caption", "summarize",
                      "suggest", "index"]
    assert events[-1]["ok"] is True, events
    assert any(e["event"] == "progress" and e["stage"] == "transcribe" for e in events)
    cid = rows(env, "SELECT id FROM clip")[0]["id"]
    thumbs = env.library / ".distaph" / "thumbs"
    assert (thumbs / f"{cid}.jpg").exists()
    # The hover-scrub strip: 20 frames of 256x144 side by side.
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height",
                            "-of", "csv=p=0", str(thumbs / f"{cid}.strip.jpg")],
                           capture_output=True, text=True, check=True)
    assert probe.stdout.strip() == "5120,144"
    # no projects yet: the stub suggests a new one
    p = rows(env, "SELECT * FROM proposal")
    assert p and p[0]["is_new"] == 1 and p[0]["title"] == "Stub Project"


def test_suggest_prefers_existing_projects(env):
    sys.path.insert(0, str(SCRIPTS))
    from common import load_config, open_db
    from engine import projects
    (env.footage / "music").mkdir()
    make_clip(env.footage / "music" / "a.mov", duration=4, freq=440)
    conn = open_db(load_config(str(env.cfg)), str(env.db))
    projects.create(conn, "Crafts")
    projects.create(conn, "Music")
    run_process(env, "--stages", "scan,transcribe,suggest")
    assert [r["project"] for r in rows(env, "SELECT project FROM proposal")] == ["music"]


def test_engine_server_answers_and_saves(env):
    subprocess.run(["git", "init", "-q", str(env.library)], check=True)
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    run_script("scan", env)
    proc = subprocess.Popen(
        [sys.executable, str(SCRIPTS / "engine-server"), "--config", str(env.cfg),
         "--db", str(env.db)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env=child_env())

    def ask(i, cmd, **args):
        proc.stdin.write(json.dumps({"id": i, "cmd": cmd, "args": args}) + "\n")
        proc.stdin.flush()
        return json.loads(proc.stdout.readline())

    assert json.loads(proc.stdout.readline())["event"] == "ready"
    status = ask(1, "app.status")["result"]
    assert status["stats"]["clips"] == 1 and status["inbox"] >= 1
    cid = ask(2, "library.clips")["result"]["clips"][0]["id"]
    r = ask(3, "inbox.assign", clip_ids=[cid], projects=[],
            new_projects=[{"title": "Peru"}])
    assert r["ok"] and r["result"]["projects"] == ["peru"]
    bad = ask(4, "inbox.assign", clip_ids=["clip_nope"], projects=["peru"])
    assert bad["ok"] is False and "unknown clip" in bad["error"]
    proc.stdin.close()  # exit saves
    proc.wait(timeout=30)
    log = subprocess.run(["git", "-C", str(env.library), "log", "--oneline"],
                         capture_output=True, text=True).stdout
    assert "filed 1 clip(s) in peru" in log
    facts = (env.library / "facts" / "clip_project.jsonl").read_text()
    assert '"project": "peru"' in facts


def test_suggest_survives_a_project_named_twice(env):
    sys.path.insert(0, str(SCRIPTS))
    from common import load_config, open_db
    from engine import projects
    (env.footage / "music").mkdir()
    make_clip(env.footage / "music" / "a.mov", duration=4, freq=440)
    projects.create(open_db(load_config(str(env.cfg)), str(env.db)), "Music")
    run_script("scan", env)
    run_script("suggest", env, env_extra={"STUB_VLM_REPEAT_PROJECT": "1"})
    assert [r["project"] for r in rows(env, "SELECT project FROM proposal")] == ["music"]


def test_runs_are_listed_newest_first_with_how_they_ended(env):
    sys.path.insert(0, str(SCRIPTS))
    from common import load_config
    from engine import jobs
    cfg = load_config(str(env.cfg))
    d = jobs.jobs_dir(cfg)

    def write(name, events):
        (d / name).write_text("".join(json.dumps(e) + "\n" for e in events))

    # an old log, without times
    write("process-20261201-090000.jsonl", [
        {"event": "start", "stages": ["scan"]}, {"event": "stage", "stage": "scan"}])
    write("scan-20261205-090000.jsonl", [
        {"event": "start", "stages": ["scan"], "at": 100.0},
        {"event": "stage_done", "stage": "scan", "ok": True, "summary": "2 new",
         "problems": [], "at": 110.0},
        {"event": "done", "ok": True, "problems": [], "at": 112.0}])
    write("process-20261210-090000.jsonl", [
        {"event": "start", "stages": ["transcribe"], "at": 200.0},
        {"event": "stage_done", "stage": "transcribe", "ok": False, "summary": "0 transcribed",
         "problems": ["Couldn't transcribe a.mov: bad audio"], "at": 260.0},
        {"event": "done", "ok": False, "problems": ["Couldn't transcribe a.mov: bad audio"],
         "at": 261.0}])
    runs = jobs.history(cfg)
    assert [(r["kind"], r["result"]) for r in runs] == [
        ("process", "finished with problems"), ("scan", "finished"), ("process", "stopped")]
    assert runs[0]["started"] == 200.0 and runs[0]["ended"] == 261.0
    assert runs[0]["steps"][0]["problems"] == ["Couldn't transcribe a.mov: bad audio"]
    assert runs[0]["problems"] == ["Couldn't transcribe a.mov: bad audio"]  # not twice
    assert runs[2]["started"] > 0 and runs[2]["ended"] > 0  # from the name and the file


def test_process_events_carry_their_time(env):
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    events = run_process(env, "--stages", "scan")
    assert all(isinstance(e.get("at"), float) for e in events), events


def test_a_finished_job_does_not_block_the_next_one(env, tmp_path, monkeypatch):
    """The engine starts jobs and outlives them: once one has ended it must not
    be reported as still running ("scan is already running")."""
    sys.path.insert(0, str(SCRIPTS))
    from common import load_config
    from engine import jobs
    cfg = load_config(str(env.cfg))
    job = tmp_path / "job"
    job.write_text("#!/bin/sh\nread -r _ < \"$1\"\n")  # runs until told to end
    job.chmod(0o755)
    gate = tmp_path / "gate"
    os.mkfifo(gate)
    monkeypatch.setattr(jobs, "SCRIPTS", tmp_path)

    jobs.start(cfg, "job", [str(gate)], kind="scan")
    with pytest.raises(RuntimeError, match="scan is already running"):
        jobs.start(cfg, "job", [str(gate)], kind="process")
    gate.write_text("end\n")
    deadline = time.time() + 10
    while jobs.running(cfg) and time.time() < deadline:
        time.sleep(0.05)
    assert jobs.running(cfg) == []
    jobs.start(cfg, "job", [str(gate)], kind="process")
    gate.write_text("end\n")
