"""Clip summaries: what it's about, what's said, what's shown
(specs/09-native-app.md, the side of a shoot card)."""

import json
import sqlite3
import sys

from conftest import SCRIPTS, make_clip, rows, run_process, run_script


def summarized(env):
    return rows(env, "SELECT id, clip_about, clip_summary, clip_shows, "
                     "clip_summary_input_hash FROM clip")


def test_summaries_are_made_once_and_remade_when_the_transcript_changes(env):
    make_clip(env.footage / "a.mov", duration=4, freq=440)
    events = run_process(env, "--stages", "scan,transcribe,caption,summarize")
    done = [e for e in events if e["event"] == "stage_done" and e["stage"] == "summarize"]
    assert done[0]["summary"] == "1 summarized", events
    c = summarized(env)[0]
    assert c["clip_about"] == "Stub title"
    assert c["clip_summary"].startswith("Talks about") and c["clip_shows"] == "Stub shows"

    assert run_script("summarize", env)["summarized"] == []  # up to date

    with sqlite3.connect(env.db) as conn:
        conn.execute("UPDATE segment SET text = 'Something new entirely'")
    r = run_script("summarize", env)
    assert r["summarized"][0]["said"].startswith("Talks about Something new entirely")


def test_waits_for_the_transcript_and_counts_as_waiting_work(env):
    sys.path.insert(0, str(SCRIPTS))
    from common import load_config, open_db
    from engine import library
    make_clip(env.footage / "a.mov", duration=4, freq=440)
    run_script("scan", env)
    assert run_script("summarize", env)["summarized"] == []  # not transcribed yet
    run_script("transcribe", env)
    conn = open_db(load_config(str(env.cfg)), str(env.db))
    assert library.pending(conn, load_config(str(env.cfg)), None)["summarize"] == 1
    r = run_script("summarize", env)
    assert r["summarized"][0]["shows"] == ""  # frames not described yet
    assert library.pending(conn, load_config(str(env.cfg)), None)["summarize"] == 0
    run_script("caption", env)  # new frame descriptions: summary is out of date
    assert library.pending(conn, load_config(str(env.cfg)), None)["summarize"] == 1


def test_an_answer_without_a_title_is_an_error_and_saves_nothing(env):
    make_clip(env.footage / "a.mov", duration=4, freq=440)
    run_script("scan", env)
    run_script("transcribe", env)
    r = run_script("summarize", env, expect_ok=False,
                   env_extra={"STUB_VLM_SUMMARY_NO_TITLE": "1"})
    assert "no title" in json.loads(r.stdout)["errors"][0]["error"]
    assert summarized(env)[0]["clip_summary_input_hash"] is None


def test_the_inbox_and_library_show_the_summary(env):
    sys.path.insert(0, str(SCRIPTS))
    from common import load_config, open_db
    from engine import inbox, library
    make_clip(env.footage / "a.mov", duration=4, freq=440)
    run_process(env, "--stages", "scan,transcribe,summarize")
    cfg = load_config(str(env.cfg))
    conn = open_db(cfg, str(env.db))
    card = inbox.shoots(conn, cfg)[0]["clips"][0]
    assert card["about"] == "Stub title" and card["said"].startswith("Talks about")
    assert library.clips(conn, cfg)["clips"][0]["about"] == "Stub title"


def test_older_libraries_get_the_new_columns(env, tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    from common import load_config, open_db
    old = tmp_path / "old.sqlite"
    with sqlite3.connect(old) as conn:
        conn.execute("CREATE TABLE clip (id TEXT PRIMARY KEY, fingerprint TEXT, "
                     "clip_summary TEXT, clip_summary_input_hash TEXT)")
    conn = open_db(load_config(str(env.cfg)), str(old))
    cols = [r[1] for r in conn.execute("PRAGMA table_info(clip)")]
    assert "clip_about" in cols and "clip_shows" in cols
