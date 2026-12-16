"""scan: catalog in place, fingerprints, moved files, copies, missing, offline
sources, take groups (specs/09-native-app.md, "Getting footage in")."""

import os
import shutil
import sqlite3

from conftest import make_clip, rows, run_script

TS = "2026-01-01T12:00:00.000000Z"


def test_catalogs_in_place_without_touching_files(env):
    sub = env.footage / "2019 Peru trip"
    sub.mkdir()
    make_clip(sub / "market.mov", duration=3, freq=440, creation_time=TS)
    before = sorted(p.name for p in sub.iterdir())
    r = run_script("scan", env)
    assert len(r["new"]) == 1
    assert sorted(p.name for p in sub.iterdir()) == before  # never moved or renamed
    c = rows(env, "SELECT * FROM clip")[0]
    assert c["path"] == str(sub / "market.mov") and c["source_name"] == "market.mov"
    assert c["id"] == "clip_" + c["fingerprint"][:12]
    assert c["capture_date"].startswith("2026-01-01")
    # a second scan changes nothing
    r2 = run_script("scan", env)
    assert r2["new"] == [] and r2["unchanged"] == 1


def test_moved_file_is_followed(env):
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    run_script("scan", env)
    cid = rows(env, "SELECT id FROM clip")[0]["id"]
    (env.footage / "sorted").mkdir()
    shutil.move(env.footage / "a.mov", env.footage / "sorted" / "a.mov")
    r = run_script("scan", env)
    assert [m["clip_id"] for m in r["moved"]] == [cid]
    assert rows(env, "SELECT path FROM clip")[0]["path"] == str(env.footage / "sorted" / "a.mov")
    files = {f["path"]: f["status"] for f in rows(env, "SELECT * FROM file")}
    assert files[str(env.footage / "a.mov")] == "missing"
    assert files[str(env.footage / "sorted" / "a.mov")] == "present"


def test_identical_copy_is_recorded_not_a_new_clip(env):
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    shutil.copy2(env.footage / "a.mov", env.footage / "a copy.mov")
    r = run_script("scan", env)
    assert len(r["new"]) == 1 and len(r["copies"]) == 1
    assert len(rows(env, "SELECT * FROM clip")) == 1
    assert len(rows(env, "SELECT * FROM file WHERE status = 'present'")) == 2


def test_deleted_file_is_missing_and_offline_source_is_left_alone(env, tmp_path):
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    make_clip(env.footage / "b.mov", duration=3, freq=660)
    run_script("scan", env)
    os.remove(env.footage / "a.mov")
    r = run_script("scan", env)
    assert len(r["missing"]) == 1
    # a source that isn't there (unplugged drive) is reported, not an error
    with open(env.cfg, "a") as f:
        f.write(f'\n[[sources]]\npath = "{tmp_path / "unplugged"}"\n')
    r = run_script("scan", env)
    assert r["offline_sources"] == [str(tmp_path / "unplugged")]


def test_a_source_that_lists_empty_is_unreadable_not_gone(env, tmp_path):
    # macOS hides a drive's contents from a program it hasn't allowed in, with
    # no error: the folder just lists as empty. That must not mark the library
    # missing.
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    run_script("scan", env)
    shutil.move(env.footage / "a.mov", tmp_path / "a.mov")
    r = run_script("scan", env)
    assert r["unreadable_sources"] == [str(env.footage)] and r["missing"] == []
    assert rows(env, "SELECT status FROM file")[0]["status"] == "present"
    shutil.move(tmp_path / "a.mov", env.footage / "a.mov")
    r = run_script("scan", env)
    assert r["unreadable_sources"] == [] and r["unchanged"] == 1


def test_footage_marked_missing_comes_back_when_readable(env, tmp_path):
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    run_script("scan", env)
    with sqlite3.connect(env.db) as c:  # missing, the way last night's scan left it
        c.execute("UPDATE file SET status = 'missing'")
    r = run_script("scan", env)
    assert r["new"] == [] and r["missing"] == []
    assert rows(env, "SELECT status FROM file")[0]["status"] == "present"


def test_packages_and_hidden_folders_are_skipped(env):
    (env.footage / "Library.fcpbundle").mkdir()
    (env.footage / ".hidden").mkdir()
    make_clip(env.footage / "Library.fcpbundle" / "render.mov", duration=3, freq=440)
    make_clip(env.footage / ".hidden" / "x.mov", duration=3, freq=445)
    make_clip(env.footage / "real.mov", duration=3, freq=450)
    r = run_script("scan", env)
    assert [n["file"] for n in r["new"]] == [str(env.footage / "real.mov")]


def test_take_group_pairs_angles_in_the_same_folder(env):
    make_clip(env.footage / "08172025_130435_A.mov", duration=3, freq=440, creation_time=TS)
    make_clip(env.footage / "08172025_130435_B.mov", duration=3, freq=445, creation_time=TS)
    run_script("scan", env)
    cs = {c["source_name"]: c for c in rows(env, "SELECT * FROM clip")}
    a, b = cs["08172025_130435_A.mov"], cs["08172025_130435_B.mov"]
    assert a["take_group"] == b["take_group"] is not None
    assert a["is_canonical_audio"] == 1 and b["is_canonical_audio"] == 0
