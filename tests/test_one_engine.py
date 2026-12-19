"""One engine (specs/13-one-engine.md): assistants and the command line reach
the open app's engine through its socket, the app hears about their changes
and can undo them, and nothing works when the app isn't open."""

import socket
import sys

import pytest

from conftest import SCRIPTS, make_clip, rows, run_script

sys.path.insert(0, str(SCRIPTS))
from common import load_config  # noqa: E402
from engine import assistants, rpc  # noqa: E402


@pytest.fixture
def lib(env):
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    run_script("scan", env)
    env.clip_id = rows(env, "SELECT id FROM clip")[0]["id"]
    env.config = load_config(str(env.cfg))
    return env


def ask(e, cmd, origin=rpc.ASSISTANT, **args):
    return rpc.call(load_config(str(e.cfg)), cmd, args, origin=origin)


def test_nothing_works_when_the_app_isnt_open(lib):
    with pytest.raises(rpc.EngineUnavailable, match="Distaph isn't open"):
        ask(lib, "projects.list")


def test_an_assistants_change_reaches_the_app_and_can_be_undone(lib, engine):
    app = engine()
    assistants.set_enabled(lib.config, True)
    r = ask(lib, "inbox.assign", clip_ids=[lib.clip_id], projects=[],
            new_projects=[{"title": "Peru"}])
    assert r["projects"] == ["peru"]
    event = app.next_event()
    assert event["event"] == "changed" and "peru" in event["what"]
    assert event["undo"]["label"] == "Filing"
    # The app sees it straight away, and ⌘Z in the app takes it back.
    clip = app.ask("library.clip", id=lib.clip_id)["result"]
    assert [p["slug"] for p in clip["projects"]] == ["peru"]
    assert app.ask("undo.apply", step=event["undo"]["step"], record_as="app-1")["ok"]
    assert rows(lib, "SELECT * FROM clip_project") == []


def test_reading_tells_the_app_nothing(lib, engine):
    app = engine()
    ask(lib, "projects.list", origin=rpc.COMMAND_LINE)
    app.ask("ping")
    assert app.events == []


def test_failures_are_the_apps_failures(lib, engine):
    app = engine()
    assistants.set_enabled(lib.config, True)
    from_app = app.ask("inbox.assign", clip_ids=["clip_nope"], projects=[])["error"]
    with pytest.raises(rpc.EngineRefused) as e:
        ask(lib, "inbox.assign", clip_ids=["clip_nope"], projects=[])
    assert str(e.value) == from_app


def test_the_switch_applies_to_assistants_not_the_command_line(lib, engine):
    engine()
    with pytest.raises(rpc.EngineRefused, match="switched off"):
        ask(lib, "projects.list")
    assert ask(lib, "projects.list", origin=rpc.COMMAND_LINE) == []
    with pytest.raises(rpc.EngineRefused, match="where the request comes from"):
        ask(lib, "projects.list", origin="somewhere")
    assistants.set_enabled(lib.config, True)  # takes effect without restarting
    assert ask(lib, "projects.list") == []


def test_quitting_the_app_stops_the_engine_for_everyone(lib, engine):
    app = engine()
    path = rpc.socket_path(lib.config)
    assert path.exists() and oct(path.stat().st_mode & 0o777) == "0o600"
    app.close()
    assert not path.exists()
    with pytest.raises(rpc.EngineUnavailable):
        ask(lib, "projects.list", origin=rpc.COMMAND_LINE)


def test_a_waiting_request_hears_that_distaph_closed(lib, engine):
    app = engine()
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(str(rpc.socket_path(lib.config)))
    app.close()  # before the request was sent
    with pytest.raises(rpc.EngineUnavailable, match="Distaph was closed"):
        rpc.exchange(s, {"id": 1, "cmd": "ping", "from": rpc.COMMAND_LINE})
    s.close()


def test_one_engine_per_library(lib, engine):
    engine()
    second = rpc.socket_path(lib.config)
    with pytest.raises(AssertionError):
        engine()  # refuses to start: this library is already open
    assert second.exists()  # the first one is untouched


def test_an_engine_that_crashed_leaves_nothing_in_the_way(lib, engine):
    path = rpc.socket_path(lib.config)
    path.parent.mkdir(parents=True, exist_ok=True)
    dead = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    dead.bind(str(path))
    dead.close()  # the file stays, nothing listens
    engine()
    assert ask(lib, "ping", origin=rpc.COMMAND_LINE) == "pong"


def test_video_command_line_changes_show_in_the_app(lib, engine):
    app = engine()
    v = run_script("video", lib, "create", "Tone")
    assert app.next_event()["undo"]["label"] == "New Video"
    run_script("video", lib, "add", v["id"], f"{lib.clip_id}@0-1")
    assert app.next_event()["undo"]["label"] == "Add to Video"
    shown = run_script("video", lib, "show", v["id"])
    assert shown["moments"][0]["moment"] == f"{lib.clip_id}@0-1"
    app.close()
    r = run_script("video", lib, "list", expect_ok=False)
    assert r.returncode == 1 and "Distaph isn't open" in r.stderr
