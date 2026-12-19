"""Smarter project suggestions (specs/10-undo-and-delete.md): projects filed
nearby in time, examples of filed clips, and asking again when the
question changes."""

import sys

from conftest import SCRIPTS, make_clip, run_script

sys.path.insert(0, str(SCRIPTS))


def setup(env):
    from common import load_config, open_db
    from engine import projects
    make_clip(env.footage / "a.mov", duration=3, freq=440, creation_time="2026-07-10T15:00:00Z")
    make_clip(env.footage / "b.mov", duration=4, freq=660, creation_time="2026-07-12T15:00:00Z")
    make_clip(env.footage / "c.mov", duration=5, freq=880, creation_time="2026-09-30T15:00:00Z")
    run_script("scan", env)
    cfg = load_config(str(env.cfg))
    conn = open_db(cfg, str(env.db))
    projects.create(conn, "Lucid Box")
    projects.create(conn, "Charango")
    ids = {r["source_name"]: r["id"] for r in conn.execute("SELECT id, source_name FROM clip")}
    return cfg, conn, ids


def test_inbox_offers_projects_filed_nearby_in_time(env):
    from engine import inbox
    cfg, conn, ids = setup(env)
    inbox.assign(conn, [ids["a.mov"]], ["lucid-box"])
    shoots = {s["clips"][0]["name"]: s for s in inbox.shoots(conn, cfg)}
    near = shoots["b.mov"]["suggested"]
    assert [s["project"] for s in near] == ["lucid-box"] and near[0]["nearby"]
    assert near[0]["reason"] == "1 clip filmed within 2 days of this is here"
    assert shoots["c.mov"]["suggested"] == []  # months away: nothing nearby


def test_the_suggester_is_told_about_nearby_and_filed_examples(env):
    from engine import inbox, suggestions
    cfg, conn, ids = setup(env)
    conn.execute("UPDATE clip SET clip_about = 'Lucid Box booth test' WHERE id = ?",
                 (ids["a.mov"],))
    inbox.assign(conn, [ids["a.mov"]], ["lucid-box"])
    q = {x["members"][0]["source_name"]: x for x in suggestions.questions(conn)}
    p = q["b.mov"]["prompt"]
    assert "- lucid-box — Lucid Box — filed: Lucid Box booth test" in p
    assert "- lucid-box — Lucid Box: 1 clip filmed within 2 days" in p
    assert "(nothing filed nearby yet)" in q["c.mov"]["prompt"]


def test_shoots_are_asked_again_when_their_question_changes(env):
    from engine import inbox, library, suggestions
    cfg, conn, ids = setup(env)
    run_script("suggest", env)
    assert library.pending(conn, cfg, None)["suggest"] == 0
    assert run_script("suggest", env)["shoots"] == []  # nothing changed
    inbox.assign(conn, [ids["a.mov"]], ["charango"])
    # b was filmed two days after a: its question changed; c's didn't
    assert [q["members"][0]["source_name"] for q in suggestions.questions(conn)
            if q["stale"]] == ["b.mov"]
    assert library.pending(conn, cfg, None)["suggest"] == 1
    assert len(run_script("suggest", env)["shoots"]) == 1


def test_projects_mentioned_by_name_are_offered(env):
    from engine import inbox, suggestions
    cfg, conn, ids = setup(env)
    conn.execute("UPDATE project SET notes = 'AI photo booth.\nAlso called: Lucidbox' "
                 "WHERE slug = 'lucid-box'")
    conn.execute("UPDATE clip SET clip_about = 'Restringing the charango' WHERE id = ?",
                 (ids["c.mov"],))
    terms = suggestions.name_terms(conn)
    assert terms["charango"] == ["charango"]
    assert {"lucid box", "lucidbox"} <= set(terms["lucid-box"])
    assert suggestions.mentioned(terms, "Testing LucidBox today")[0]["project"] == "lucid-box"
    assert suggestions.mentioned(terms, "my charangos") == []  # whole words only
    shoots = {s["clips"][0]["name"]: s for s in inbox.shoots(conn, cfg)}
    s = shoots["c.mov"]["suggested"]
    assert s[0]["project"] == "charango" and s[0]["reason"] == "Mentioned by name: “charango”"
