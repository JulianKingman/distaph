"""Undo and redo of app changes, and deleting footage
(specs/10-undo-and-delete.md), through the engine server."""

import json
import subprocess
import sys

import pytest

from conftest import SCRIPTS, child_env, make_clip, rows, run_script


@pytest.fixture
def server(env):
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    make_clip(env.footage / "b.mov", duration=4, freq=660)
    run_script("scan", env)
    proc = subprocess.Popen(
        [sys.executable, str(SCRIPTS / "engine-server"), "--config", str(env.cfg),
         "--db", str(env.db)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True,
        env=child_env({"DISTAPH_TRASH_DIR": str(env.trash)}))
    assert json.loads(proc.stdout.readline())["event"] == "ready"
    n = iter(range(1, 10_000))

    def ask(cmd, **args):
        proc.stdin.write(json.dumps({"id": next(n), "cmd": cmd, "args": args}) + "\n")
        proc.stdin.flush()
        r = json.loads(proc.stdout.readline())
        assert r["ok"], r
        return r

    ask.env = env
    yield ask
    proc.stdin.close()
    proc.wait(timeout=30)


def ids(env):
    """The clips of a.mov and b.mov, in that order."""
    return [rows(env, f"SELECT id FROM clip WHERE source_name='{n}'")[0]["id"]
            for n in ("a.mov", "b.mov")]


def undo(ask, r, as_name):
    ask("undo.apply", step=r["undo"]["step"], record_as=as_name)


def test_filing_undoes_and_redoes(server):
    env = server.env
    a, b = ids(env)
    ask = server
    ask("projects.create", title="Hex Game")
    ask("inbox.assign", clip_ids=[a], projects=["hex-game"])
    r = ask("inbox.assign", clip_ids=[a, b], projects=["hex-game"])
    assert r["undo"]["label"] == "Filing"
    undo(ask, r, "redo1")
    # a was already filed before this step, so it stays; b goes back to the Inbox
    assert [x["clip_id"] for x in rows(env, "SELECT clip_id FROM clip_project")] == [a]
    assert rows(env, f"SELECT reviewed_at FROM clip WHERE id='{b}'")[0]["reviewed_at"] is None
    ask("undo.apply", step="redo1", record_as="undo2")
    assert len(rows(env, "SELECT * FROM clip_project")) == 2


def test_moving_a_project_undoes_with_its_clips(server):
    env = server.env
    a, _ = ids(env)
    ask = server
    ask("projects.create", title="Games")
    ask("projects.create", title="Hex")
    ask("inbox.assign", clip_ids=[a], projects=["hex"])
    r = ask("projects.move", slug="hex", parent="games")
    assert rows(env, "SELECT project FROM clip_project")[0]["project"] == "games/hex"
    undo(ask, r, "x")
    assert rows(env, "SELECT project FROM clip_project")[0]["project"] == "hex"
    assert {p["slug"] for p in rows(env, "SELECT slug FROM project")} == {"games", "hex"}


def test_delete_moves_to_trash_and_undo_brings_it_back(server):
    env = server.env
    a, b = ids(env)
    ask = server
    path = rows(env, f"SELECT path FROM clip WHERE id='{a}'")[0]["path"]
    plan = ask("inbox.delete_plan", clip_ids=[a])["result"]
    assert plan["files"] == 1 and plan["bytes"] > 0 and not plan["used_in_videos"]
    r = ask("inbox.delete", clip_ids=[a])
    assert not (env.footage / "a.mov").exists()
    assert (env.trash / "a.mov").exists()
    assert [c["id"] for c in ask("library.clips")["result"]["clips"]] == [b]
    undo(ask, r, "redo")
    assert (env.footage / "a.mov").exists() and not (env.trash / "a.mov").exists()
    assert rows(env, f"SELECT status FROM file WHERE path='{path}'")[0]["status"] == "present"
    assert len(ask("library.clips")["result"]["clips"]) == 2
    ask("undo.apply", step="redo", record_as="again")  # redo: back to the Trash
    assert not (env.footage / "a.mov").exists()
    assert len(ask("library.clips")["result"]["clips"]) == 1


def test_undo_says_so_when_the_trash_was_emptied(server):
    env = server.env
    a, _ = ids(env)
    r = server("inbox.delete", clip_ids=[a])
    (env.trash / "a.mov").unlink()
    proc_reply = None
    try:
        server("undo.apply", step=r["undo"]["step"], record_as="x")
    except AssertionError as e:
        proc_reply = str(e)
    assert proc_reply and "no longer in the Trash" in proc_reply
    assert rows(env, f"SELECT removed_at FROM clip WHERE id='{a}'")[0]["removed_at"]


def test_footage_in_a_video_cant_be_deleted(server):
    env = server.env
    a, _ = ids(env)
    vid = server("videos.create", title="Reel")["result"]["id"]
    server("videos.set_items", id=vid, items=[f"{a}@0-1"])
    with pytest.raises(AssertionError, match="used in a video"):
        server("inbox.delete", clip_ids=[a])
    assert (env.footage / "a.mov").exists()
