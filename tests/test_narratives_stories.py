"""Narratives, stories and editorial notes in the database
(specs/12-stories.md, build step 1)."""

import sqlite3
import sys

import pytest

from conftest import make_clip, rows, run_script, SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from common import export_facts, load_config, open_db  # noqa: E402
from engine import narratives, notes, stories, undo, videos  # noqa: E402


@pytest.fixture
def lib(env):
    make_clip(env.footage / "a.mov", duration=3, freq=440,
              creation_time="2026-02-01T10:00:00Z")
    make_clip(env.footage / "b.mov", duration=4, freq=660,
              creation_time="2026-01-01T10:00:00Z")
    run_script("scan", env)
    run_script("transcribe", env)
    cfg = load_config(str(env.cfg))
    conn = open_db(cfg, str(env.db))
    a, b = (rows(env, f"SELECT id FROM clip WHERE source_name='{n}'")[0]["id"]
            for n in ("a.mov", "b.mov"))
    segs = [r["id"] for r in rows(env, f"SELECT id FROM segment WHERE clip_id='{a}' "
                                       "ORDER BY idx")]
    assert len(segs) >= 2
    return env, cfg, conn, a, b, segs


# ------------------------------------------------------------------ narratives

def test_narrative_holds_real_moments_with_roles_in_filming_order(lib):
    env, cfg, conn, a, b, segs = lib
    n = narratives.create(conn, "Building the charango", "Patience, learned by mistakes")
    with pytest.raises(videos.VideoError, match="not a real moment"):
        narratives.add_moments(conn, n["id"], ["seg_made_up_r1_0000"])
    with pytest.raises(narratives.NarrativeError, match="role"):
        narratives.add_moments(conn, n["id"], [segs[0]], role="climax")
    assert narratives.add_moments(conn, n["id"], [
        segs[0], {"ref": f"{b}@1-2.5", "role": "turn", "note": "the neck cracks"}]) == 2
    # the same moment isn't added twice, however it's given
    assert narratives.add_moments(conn, n["id"], [{"segment_id": segs[0]}]) == 0
    got = narratives.get(conn, cfg, n["id"])
    # b was filmed first, so it comes first
    assert [m["clip_id"] for m in got["moments"]] == [b, a]
    assert [m["role"] for m in got["moments"]] == ["turn", "event"]
    assert got["moments"][0]["kind"] == "picture" and got["moments"][1]["text"]
    narratives.set_moment(conn, n["id"], got["moments"][1]["n"], role="reflection")
    listed = narratives.list_all(conn)[0]
    assert (listed["moments"], listed["turns"], listed["status"]) == (2, 1, "kept")


def test_a_moment_can_sit_in_several_narratives(lib):
    env, cfg, conn, a, b, segs = lib
    one = narratives.create(conn, "Building the charango", moments=[segs[0]])
    two = narratives.create(conn, "Learning to let go", moments=[segs[0]])
    assert {r["narrative_id"] for r in rows(env, "SELECT narrative_id FROM narrative_moment")} \
        == {one["id"], two["id"]}


def test_suggestions_need_evidence_and_are_kept_or_dismissed(lib):
    env, cfg, conn, a, b, segs = lib
    with pytest.raises(narratives.NarrativeError, match="evidence"):
        narratives.suggest(conn, "Tuning", "Getting it right", "keeps coming up", [], "claude")
    with pytest.raises(narratives.NarrativeError, match="reason"):
        narratives.suggest(conn, "Tuning", "Getting it right", " ", [segs[0]], "claude")
    s = narratives.suggest(conn, "Tuning", "Getting it right", "said in two clips",
                           [segs[0], segs[1]], "claude")
    assert s["status"] == "suggested"
    assert [n["id"] for n in narratives.list_all(conn, "suggested")] == [s["id"]]
    narratives.dismiss(conn, s["id"])
    assert narratives.list_all(conn, "dismissed")[0]["suggested_by"] == "claude"
    with pytest.raises(narratives.NarrativeError, match="only a suggested"):
        narratives.dismiss(conn, s["id"])
    narratives.keep(conn, s["id"])
    assert narratives.list_all(conn, "kept")[0]["id"] == s["id"]


# ------------------------------------------------------------------ stories

def test_beats_flag_gaps_talk_only_and_missing_connections(lib):
    env, cfg, conn, a, b, segs = lib
    n = narratives.create(conn, "Building the charango")
    s = stories.create(conn, "The charango", "Making my first instrument", [n["id"]])
    b1, b2, b3, b4 = stories.add_beats(conn, s["id"], [
        {"text": "Choosing the wood", "moments": [segs[0]]},
        {"text": "Gluing the neck", "connection": "and then I glue it",
         "moments": [segs[1], f"{b}@0-2"]},
        {"text": "The neck cracks", "connection": "but the glue doesn't hold",
         "to_record": "Showing the crack, close up"},
        {"text": "What it taught me", "kind": "reflection", "connection": "so",
         "to_record": "Why I rushed it", "to_record_kind": "voiceover"},
    ])
    got = stories.get(conn, cfg, s["id"])
    beats = {x["id"]: x for x in got["beats"]}
    assert [x["id"] for x in got["beats"]] == [b1, b2, b3, b4]
    assert got["narratives"][0]["id"] == n["id"]
    assert beats[b1]["talk_only"] and not beats[b2]["talk_only"]
    assert beats[b3]["gap"] and beats[b4]["gap"] and not beats[b1]["gap"]
    assert [x["connection_missing"] for x in got["beats"]] == [False, True, False, False]
    assert beats[b3]["to_record_kind"] == "footage"
    listed = stories.list_all(conn)[0]
    assert (listed["beats"], listed["gaps"], listed["missing_connections"]) == (4, 2, 1)
    # accepting a plain "and then" clears the flag; rewriting it checks again
    stories.update_beat(conn, b2, connection_ok=True)
    assert not stories.get(conn, cfg, s["id"])["beats"][1]["connection_missing"]
    stories.update_beat(conn, b2, connection="then the clamps go on")
    assert stories.get(conn, cfg, s["id"])["beats"][1]["connection_missing"]
    with pytest.raises(stories.StoryError, match="footage or voiceover"):
        stories.update_beat(conn, b3, to_record="x", to_record_kind="music")
    assert [(r["beat_id"], r["to_record_kind"]) for r in stories.to_record(conn)] == [
        (b3, "footage"), (b4, "voiceover")]


def test_beats_insert_move_and_remove_keep_their_order(lib):
    env, cfg, conn, a, b, segs = lib
    s = stories.create(conn, "Order")
    first, last = stories.add_beats(conn, s["id"], [{"text": "one"}, {"text": "three"}])
    (mid,) = stories.add_beats(conn, s["id"], [{"text": "two"}], after=first)
    order = lambda: [x["text"] for x in stories.get(conn, cfg, s["id"])["beats"]]  # noqa: E731
    assert order() == ["one", "two", "three"]
    stories.move_beat(conn, last, 0)
    assert order() == ["three", "one", "two"]
    stories.remove_beat(conn, first)
    assert order() == ["three", "two"]
    assert [r["idx"] for r in rows(env, "SELECT idx FROM beat ORDER BY idx")] == [0, 1]
    with pytest.raises(stories.StoryError, match="isn't a beat"):
        stories.add_beats(conn, s["id"], [{"text": "x"}], after=first)


def test_moments_move_between_beats(lib):
    env, cfg, conn, a, b, segs = lib
    s = stories.create(conn, "Moves")
    one, two = stories.add_beats(conn, s["id"], [{"text": "one", "moments": segs[:2]},
                                                 {"text": "two"}])
    stories.add_moments(conn, two, [f"{b}@0-1"], note="b-roll")
    stories.move_moment(conn, one, 0, two, to_idx=0)
    beats = stories.get(conn, cfg, s["id"])["beats"]
    assert [m["segment_id"] for m in beats[0]["moments"]] == [segs[1]]
    assert [m.get("segment_id") or m["clip_id"] for m in beats[1]["moments"]] == [segs[0], b]
    assert beats[1]["moments"][1]["note"] == "b-roll"
    other = stories.create(conn, "Other")
    (elsewhere,) = stories.add_beats(conn, other["id"], [{"text": "x"}])
    with pytest.raises(stories.StoryError, match="same story"):
        stories.move_moment(conn, two, 0, elsewhere)


def test_deleting_keeps_what_was_made_from_it(lib):
    env, cfg, conn, a, b, segs = lib
    n = narratives.create(conn, "Meaning", moments=[segs[0]])
    s = stories.create(conn, "Story", narratives=[n["id"]])
    (beat,) = stories.add_beats(conn, s["id"], [{"text": "one", "moments": [segs[0]]}])
    v = videos.create(conn, "Story, Part 1")
    videos.set_items(conn, v["id"], [segs[0]])
    conn.execute("UPDATE video SET story_id = ? WHERE id = ?", (s["id"], v["id"]))
    conn.execute("UPDATE video_item SET beat_id = ? WHERE video_id = ?", (beat, v["id"]))
    assert stories.get(conn, cfg, s["id"])["beats"][0]["videos"][0]["id"] == v["id"]
    narratives.delete(conn, n["id"])
    assert stories.get(conn, cfg, s["id"])["narratives"] == []
    stories.delete(conn, s["id"])
    assert rows(env, "SELECT story_id FROM video") == [{"story_id": None}]
    assert rows(env, "SELECT beat_id FROM video_item") == [{"beat_id": None}]
    assert rows(env, "SELECT count(*) n FROM beat_moment") == [{"n": 0}]


# ------------------------------------------------------------------ undo, backup, upgrade

def test_story_edits_undo(lib):
    env, cfg, conn, a, b, segs = lib
    undo.install(conn)
    s = stories.create(conn, "Undo me")
    one, two = stories.add_beats(conn, s["id"], [{"text": "one"}, {"text": "two"}])
    undo.take(conn)
    stories.move_beat(conn, two, 0)
    step = {"label": "Move Beat", "sql": undo.take(conn), "files": {"trashed": [], "restored": []}}
    redo = undo.apply(conn, step)
    assert [x["id"] for x in stories.get(conn, cfg, s["id"])["beats"]] == [one, two]
    undo.apply(conn, redo)
    assert [x["id"] for x in stories.get(conn, cfg, s["id"])["beats"]] == [two, one]


def test_everything_but_embeddings_is_backed_up_and_rebuilt(lib, tmp_path):
    env, cfg, conn, a, b, segs = lib
    n = narratives.create(conn, "Meaning", moments=[segs[0]])
    narratives.suggest(conn, "A guess", "maybe", "said twice", [segs[1]], "claude")
    s = stories.create(conn, "Story", "mine", [n["id"]])
    stories.add_beats(conn, s["id"], [{"text": "one", "moments": [segs[0]]}])
    notes.set(conn, "Rhythm beats completeness.")
    conn.execute("INSERT INTO proposal (clip_id, project, title, reason, model, created_at) "
                 "VALUES (?, 'music', 'Music', 'a guitar', 'stub', '2026-01-01')", (a,))
    out = tmp_path / "facts"
    counts = export_facts(conn, out)
    tables = ("narrative", "narrative_moment", "story", "story_narrative", "beat",
              "beat_moment", "editorial_notes", "proposal")
    for t in tables:
        assert counts[t] >= 1, t
    assert "embedding" not in counts
    before = {t: rows(env, f"SELECT * FROM {t} ORDER BY 1, 2") for t in tables}
    env.db = tmp_path / "rebuilt.sqlite"
    run_script("import-facts", env, "--from", str(out))
    for t in tables:
        assert rows(env, f"SELECT * FROM {t} ORDER BY 1, 2") == before[t], t


def test_older_library_gains_story_links(env):
    db = env.db
    c = sqlite3.connect(db)
    c.executescript("""
        CREATE TABLE clip (id TEXT PRIMARY KEY, fingerprint TEXT);
        CREATE TABLE video (id TEXT PRIMARY KEY, title TEXT NOT NULL, prompt TEXT,
                            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        INSERT INTO video VALUES ('vid_1', 'Old', NULL, '2026-01-01', '2026-01-01');
    """)
    c.close()
    conn = open_db(load_config(str(env.cfg)), str(db))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(video)")}
    assert "story_id" in cols
    assert {r[1] for r in conn.execute("PRAGMA table_info(video_item)")} >= {"beat_id"}
    assert conn.execute("SELECT title FROM video").fetchone()[0] == "Old"


def test_editorial_notes_move_into_the_database(env, monkeypatch):
    monkeypatch.setenv("DISTAPH_TRASH_DIR", str(env.trash))
    cfg = load_config(str(env.cfg))
    conn = open_db(cfg, str(env.db))
    (env.library / "editorial-notes.md").write_text("Rhythm beats completeness.\n")
    assert notes.move_old_file(conn, cfg)
    assert notes.get(conn) == "Rhythm beats completeness.\n"
    assert not (env.library / "editorial-notes.md").exists()
    assert (env.trash / "editorial-notes.md").exists()
    assert not notes.move_old_file(conn, cfg)
    notes.set(conn, "Emotion first.")
    assert notes.get(conn) == "Emotion first."


# ------------------------------------------------------------------ through the engine

def test_the_app_edits_stories_and_undoes_them(lib, engine):
    env, cfg, conn, a, b, segs = lib
    app = engine(env)
    n = app.ask("narratives.create", title="Building the charango", moments=[segs[0]])
    assert n["ok"] and n["undo"]["label"] == "New Narrative"
    s = app.ask("stories.create", title="The charango", narratives=[n["result"]["id"]])["result"]
    r = app.ask("stories.add_beats", id=s["id"], beats=[
        {"text": "Choosing the wood", "moments": [segs[0]]},
        {"text": "The neck cracks", "connection": "but the glue doesn't hold"}])
    one, two = r["result"]
    moved = app.ask("stories.move_beat", beat_id=two, to_idx=0)
    assert moved["undo"]["label"] == "Move Beat"
    assert [x["id"] for x in app.ask("stories.get", id=s["id"])["result"]["beats"]] == [two, one]
    assert app.ask("undo.apply", step=moved["undo"]["step"], record_as="redo-1")["ok"]
    assert [x["id"] for x in app.ask("stories.get", id=s["id"])["result"]["beats"]] == [one, two]
    bad = app.ask("stories.add_moments", beat_id=two, items=["seg_made_up_r1_0000"])
    assert not bad["ok"] and "not a real moment" in bad["error"]
    gone = app.ask("stories.delete", id=s["id"])
    assert gone["undo"]["label"] == "Delete Story"
    assert app.ask("undo.apply", step=gone["undo"]["step"], record_as="redo-2")["ok"]
    assert len(app.ask("stories.get", id=s["id"])["result"]["beats"]) == 2


def test_the_engine_moves_editorial_notes_in_and_the_command_line_reads_them(env, engine):
    (env.library / "editorial-notes.md").write_text("Rhythm beats completeness.\n")
    app = engine(env)
    assert not (env.library / "editorial-notes.md").exists()
    assert app.ask("notes.get")["result"] == "Rhythm beats completeness.\n"
    r = app.ask("notes.set", text="Emotion first.")
    assert r["undo"]["label"] == "Editorial Notes"
    out = run_script("notes", env, "show", expect_ok=False)
    assert out.returncode == 0 and out.stdout.strip() == "Emotion first."
    assert app.ask("undo.apply", step=r["undo"]["step"], record_as="redo")["ok"]
    assert app.ask("notes.get")["result"] == "Rhythm beats completeness.\n"
