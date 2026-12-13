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
                                           "# Kingman Studios\n")
    (vp / "kingman-studios" / "mask.md").write_text(
        '---\nslug: kingman-studios/mask-projections\nparent: kingman-studios\n'
        'aliases: ["mask projector"]\n---\n# Mask Projections\n')
    added = projects.import_vault(conn, tmp_path / "vault")
    assert added == ["kingman-studios", "kingman-studios/mask-projections"]
    p = {r["slug"]: r for r in projects.list_all(conn)}
    assert p["kingman-studios/mask-projections"]["title"] == "Mask Projections"
    assert "mask projector" in p["kingman-studios/mask-projections"]["notes"]
    assert projects.import_vault(conn, tmp_path / "vault") == []


def test_videos_only_hold_real_moments_and_export_a_timeline(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    run_script("scan", env)
    run_script("transcribe", env)
    segs = [r["id"] for r in rows(env, "SELECT id FROM segment ORDER BY idx")]
    v = videos.create(conn, "Charango overview, Part 1", "overview of my charango")
    with pytest.raises(videos.VideoError, match="not real moments"):
        videos.set_items(conn, v["id"], [segs[0], "seg_made_up_r1_0000"])
    videos.set_items(conn, v["id"], [segs[1], segs[0]])
    got = videos.get(conn, cfg, v["id"])
    assert [i["segment_id"] for i in got["items"]] == [segs[1], segs[0]]
    out = videos.export(conn, cfg, v["id"])
    root = ET.fromstring(open(out["fcpxml"]).read())
    assert [c.get("name") for c in root.findall(".//asset-clip")] == [segs[1], segs[0]]
    assert out["fcpxml"].endswith("cuts/charango-overview-part-1.fcpxml")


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
