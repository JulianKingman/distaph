"""Projects (nesting, moving, import), videos (ID rule, export) and settings
(sources in distaph.toml)."""

import sys
import tomllib
import xml.etree.ElementTree as ET

import pytest

from conftest import make_clip, rows, run_script, SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from common import load_config, open_db  # noqa: E402
from engine import inbox, projects, settings, videos  # noqa: E402


@pytest.fixture
def lib(env):
    cfg = load_config(str(env.cfg))
    return env, cfg, open_db(cfg, str(env.db))


def test_projects_nest_and_move_with_their_clips(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    run_script("scan", env)
    cid = rows(env, "SELECT id FROM clip")[0]["id"]
    projects.create(conn, "Kingman Studios")
    projects.create(conn, "Mask Projector", parent="kingman-studios")
    projects.create(conn, "Art")
    inbox.assign(conn, [cid], ["kingman-studios/mask-projector"])
    assert projects.move(conn, "kingman-studios", "art") == "art/kingman-studios"
    assert rows(env, "SELECT project FROM clip_project") == [
        {"project": "art/kingman-studios/mask-projector"}]
    with pytest.raises(projects.ProjectError):
        projects.move(conn, "art", "art/kingman-studios")
    with pytest.raises(projects.ProjectError, match="still has clips"):
        projects.delete(conn, "art/kingman-studios/mask-projector")
    listed = {p["slug"]: p for p in projects.list_all(conn)}
    assert listed["art"]["clips_including_children"] == 1


def test_import_vault_projects(lib, tmp_path):
    env, cfg, conn = lib
    vp = tmp_path / "vault" / "projects"
    (vp / "kingman-studios").mkdir(parents=True)
    (vp / "kingman-studios.md").write_text("---\ntype: project\nslug: kingman-studios\n---\n"
                                           "# Kingman Studios\nDad's art projects.\n")
    (vp / "kingman-studios" / "mask.md").write_text(
        '---\nslug: kingman-studios/mask-projections\nparent: kingman-studios\n'
        'aliases: ["mask projector"]\n---\n# Mask Projections\n')
    added = projects.import_vault(conn, tmp_path / "vault")
    assert added == ["kingman-studios", "kingman-studios/mask-projections"]
    p = {r["slug"]: r for r in projects.list_all(conn)}
    assert p["kingman-studios/mask-projections"]["title"] == "Mask Projections"
    assert "mask projector" in p["kingman-studios/mask-projections"]["notes"]
    assert p["kingman-studios"]["notes"] == "Dad's art projects."
    assert projects.import_vault(conn, tmp_path / "vault") == []
    # a description written in the app isn't replaced by a later import
    projects.set_notes(conn, "kingman-studios", "My own words")
    projects.import_vault(conn, tmp_path / "vault")
    assert {r["slug"]: r for r in projects.list_all(conn)}["kingman-studios"]["notes"] == "My own words"


def test_videos_only_hold_real_moments_and_export_a_timeline(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    run_script("scan", env)
    run_script("transcribe", env)
    segs = [r["id"] for r in rows(env, "SELECT id FROM segment ORDER BY idx")]
    v = videos.create(conn, "Charango overview, Part 1", "overview of my charango")
    with pytest.raises(videos.VideoError, match="not a real moment"):
        videos.set_items(conn, v["id"], [segs[0], "seg_made_up_r1_0000"])
    videos.set_items(conn, v["id"], [segs[1], segs[0]])
    got = videos.get(conn, cfg, v["id"])
    assert [i["segment_id"] for i in got["items"]] == [segs[1], segs[0]]
    out = videos.export(conn, cfg, v["id"])
    root = ET.fromstring(open(out["fcpxml"]).read())
    assert [c.get("name") for c in root.findall(".//asset-clip")] == [segs[1], segs[0]]
    assert out["fcpxml"].endswith("cuts/charango-overview-part-1.fcpxml")


def test_picture_moments_from_frames_and_by_hand(lib, engine):
    """Silent footage can be in a video: the seconds around a described frame,
    or a stretch picked by hand. Both are checked against the clip."""
    env, cfg, conn = lib
    make_clip(env.footage / "a.mov", duration=12, freq=440)
    run_script("scan", env)
    cid = rows(env, "SELECT id FROM clip")[0]["id"]
    for n, t in enumerate([1.0, 5.0, 6.0]):
        conn.execute("INSERT INTO keyframe (id, clip_id, t, caption, model) VALUES (?,?,?,?,?)",
                     (f"kf_{cid}_{n:04d}", cid, t, f"frame {n}", "test"))
    v = videos.create(conn, "Bridge", None)["id"]
    videos.set_items(conn, v, [f"kf_{cid}_0001", {"clip_id": cid, "t_in": 8, "t_out": 11.5,
                                                   "note": "the glue-up"}])
    videos.add_items(conn, v, [f"{cid}@0.5-2"])
    got = videos.get(conn, cfg, v)["items"]
    # Halfway to the frames either side (3.0 and 5.5), widened to 2s.
    assert [(i["kind"], i["t_in"], i["t_out"]) for i in got] == [
        ("picture", 3.0, 5.5), ("picture", 8.0, 11.5), ("picture", 0.5, 2.0)]
    assert got[0]["shot"] == "frame 1" and got[1]["note"] == "the glue-up"
    assert videos.list_all(conn)[0]["duration_s"] == pytest.approx(2.5 + 3.5 + 1.5)
    with pytest.raises(videos.VideoError, match="only 12.0s long"):
        videos.add_items(conn, v, [f"{cid}@10-30"])
    with pytest.raises(videos.VideoError, match="not a clip"):
        videos.add_items(conn, v, ["clip_00000000@1-2"])
    with pytest.raises(videos.VideoError, match="not a real moment"):
        videos.add_items(conn, v, ["kf_made_up_0000"])
    out = videos.export(conn, cfg, v)
    root = ET.fromstring(open(out["fcpxml"]).read())
    assert [c.get("name") for c in root.findall(".//asset-clip")] == [
        f"{cid}@3.0-5.5", f"{cid}@8.0-11.5", f"{cid}@0.5-2.0"]
    assert run_script("validate", env, "--cut", out["cut"])["ok"]
    engine(env)
    shown = run_script("video", env, "show", v)["moments"][0]
    assert shown["moment"] == f"{cid}@3-5.5" and shown["shows"] == "frame 1"


def test_old_video_items_get_the_new_shape(env):
    import sqlite3
    open_db(load_config(str(env.cfg)), str(env.db)).close()
    conn = sqlite3.connect(env.db)
    conn.executescript("""
        INSERT INTO clip (id, fingerprint, size_bytes, path, ingested_at)
            VALUES ('clip_a', 'fp', 1, '/x.mov', 'x');
        INSERT INTO segment (id, clip_id, gen, idx, t_in, t_out, text)
            VALUES ('seg_a_r1_0000', 'clip_a', 1, 0, 0, 1, 'hi');
        INSERT INTO video (id, title, prompt, created_at, updated_at)
            VALUES ('vid_1', 'Old', NULL, 'x', 'x');
        DROP TABLE video_item;
        CREATE TABLE video_item (video_id TEXT NOT NULL, idx INTEGER NOT NULL,
                                 segment_id TEXT NOT NULL, note TEXT,
                                 PRIMARY KEY (video_id, idx));
        INSERT INTO video_item VALUES ('vid_1', 0, 'seg_a_r1_0000', 'kept');""")
    conn.commit()
    conn.close()
    conn = open_db(load_config(str(env.cfg)), str(env.db))
    cols = [r[1] for r in conn.execute("PRAGMA table_info(video_item)")]
    assert {"clip_id", "t_in", "t_out"} <= set(cols)
    assert dict(conn.execute("SELECT segment_id, note FROM video_item").fetchone()) == {
        "segment_id": "seg_a_r1_0000", "note": "kept"}


def test_sources_are_edited_keeping_comments(lib, tmp_path):
    env, cfg, conn = lib
    new = tmp_path / "Old Drive Footage"
    new.mkdir()
    settings.add_source(cfg, str(new))
    text = env.cfg.read_text()
    assert text.startswith("# test library")  # comments kept
    data = tomllib.loads(text)
    assert [s["path"] for s in data["sources"]] == [str(env.footage), str(new)]
    assert data["sources"][0]["name"] == "Footage"
    with pytest.raises(ValueError, match="already"):
        settings.add_source(load_config(str(env.cfg)), str(new))
    settings.remove_source(load_config(str(env.cfg)), str(new))
    assert [s["path"] for s in tomllib.loads(env.cfg.read_text())["sources"]] == [
        str(env.footage)]


def test_drop_plan(lib, tmp_path):
    env, cfg, conn = lib
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    loose = outside / "x.mov"
    loose.write_bytes(b"")
    plan = settings.source_for_drop(cfg, [str(env.footage / "a.mov"), str(loose)])
    assert plan == {"scan": [str(env.footage / "a.mov")], "new_sources": [str(outside)]}
