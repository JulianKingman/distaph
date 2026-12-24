"""Dropping footage from outside the watched folders: the plan, watching,
importing a copy, the imports folder setting (specs/16-drop-and-import.md)."""

import json
import sqlite3
import sys
import time
import tomllib
from pathlib import Path

import pytest

from conftest import SCRIPTS, make_clip, rows, run_process

sys.path.insert(0, str(SCRIPTS))
from common import load_config, open_db  # noqa: E402
from engine import imports  # noqa: E402


@pytest.fixture(autouse=True)
def tmp_is_not_temporary(monkeypatch):
    """Test folders live in the system's temporary folder; only the ones a
    test names stand for an app's drag copies."""
    monkeypatch.setenv("DISTAPH_TEMP_ROOTS", "/nowhere")


def cfg_of(env):
    return load_config(str(env.cfg))


def db_of(env):
    return open_db(cfg_of(env), str(env.db))


def test_drop_plan_groups_by_folder_and_changes_nothing(env, tmp_path):
    outside = tmp_path / "elsewhere"
    (outside / "sub").mkdir(parents=True)
    (outside / "x.mov").write_bytes(b"12345")
    (outside / "sub" / "y.mp4").write_bytes(b"123")
    (outside / "notes.txt").write_text("not video")
    before = env.cfg.read_text()
    plan = imports.plan_drop(cfg_of(env), db_of(env), [
        str(env.footage / "a.mov"), str(outside / "x.mov"), str(outside / "sub"),
        str(outside / "notes.txt")])
    assert plan["scan"] == [str(env.footage / "a.mov")]
    assert plan["skipped"] == [str(outside / "notes.txt")]
    assert plan["outside"] == [
        {"folder": str(outside), "dropped": [str(outside / "x.mov")], "videos": 1,
         "bytes": 5, "can_watch": True, "known": [], "deleted": []},
        {"folder": str(outside / "sub"), "dropped": [str(outside / "sub")], "videos": 1,
         "bytes": 3, "can_watch": True, "known": [], "deleted": []}]
    assert plan["imports"]["path"] == str(env.footage / "Distaph Imports")
    assert plan["received"] == {"videos": 0, "bytes": 0, "known": [], "deleted": []}
    assert env.cfg.read_text() == before


def test_temporary_folders_can_only_be_imported(env, tmp_path, monkeypatch):
    drag = tmp_path / "drag"
    drag.mkdir()
    (drag / "IMG_1.MOV").write_bytes(b"1")
    monkeypatch.setenv("DISTAPH_TEMP_ROOTS", str(drag))
    plan = imports.plan_drop(cfg_of(env), db_of(env), [str(drag / "IMG_1.MOV")])
    assert plan["outside"][0]["can_watch"] is False


def test_imports_folder_defaults_to_first_watched_folder_and_can_be_chosen(env, tmp_path):
    f = imports.folder(cfg_of(env))
    assert f == {"path": str(env.footage / "Distaph Imports"), "chosen": False,
                 "available": True, "inside_source": "Footage"}
    elsewhere = tmp_path / "Imports"
    elsewhere.mkdir()
    imports.set_folder(cfg_of(env), str(elsewhere))
    text = env.cfg.read_text()
    assert text.startswith("# test library")
    data = tomllib.loads(text)
    assert data["imports"]["path"] == str(elsewhere)
    assert data["sources"][0]["name"] == "Footage"  # sources kept, and still last
    assert text.rstrip().endswith('name = "Footage"')
    f = imports.folder(cfg_of(env))
    assert f["chosen"] and f["path"] == str(elsewhere) and f["inside_source"] is None
    imports.set_folder(cfg_of(env), str(elsewhere))  # again: replaced, not added
    assert env.cfg.read_text().count("[imports]") == 1
    imports.set_folder(cfg_of(env), None)
    assert "imports" not in tomllib.loads(env.cfg.read_text())
    assert imports.folder(cfg_of(env))["path"] == str(env.footage / "Distaph Imports")


def test_default_imports_folder_follows_an_unplugged_drive(env, tmp_path):
    text = env.cfg.read_text().replace(str(env.footage), str(tmp_path / "gone"))
    env.cfg.write_text(text)
    f = imports.folder(cfg_of(env))
    assert f["available"] is False and "isn't connected" in f["problem"]


def test_import_copies_into_a_day_folder_and_never_overwrites(env, tmp_path):
    src = tmp_path / "card"
    (src / "DCIM").mkdir(parents=True)
    (src / "DCIM" / "C1.MP4").write_bytes(b"one")
    loose = tmp_path / "loose"
    loose.mkdir()
    (loose / "C1.MP4").write_bytes(b"two")
    r = imports.import_files(cfg_of(env), db_of(env), [str(src), str(loose / "C1.MP4")])
    day = env.footage / "Distaph Imports" / time.strftime("%Y-%m-%d")
    assert [x["to"] for x in r["imported"]] == [str(day / "card" / "DCIM" / "C1.MP4"),
                                                str(day / "C1.MP4")]
    (loose / "C1.MP4").write_bytes(b"three")  # same name, other footage
    r = imports.import_files(cfg_of(env), db_of(env), [str(loose / "C1.MP4")])
    assert r["imported"][0]["to"] == str(day / "C1 2.MP4")
    assert (loose / "C1.MP4").read_bytes() == b"three"  # original untouched
    assert not list(day.rglob(".*"))  # no half-copied files left


def test_staged_files_are_moved_and_discarding_cleans_up(env):
    cfg = cfg_of(env)
    d = imports.incoming_dir(cfg)
    (d / "IMG_9.MOV").write_bytes(b"x")
    r = imports.import_files(cfg, db_of(env), [str(d / "IMG_9.MOV")])
    assert Path(r["imported"][0]["to"]).name == "IMG_9.MOV"
    assert not d.exists()
    d = imports.incoming_dir(cfg)
    (d / "IMG_8.MOV").write_bytes(b"x")
    imports.discard_incoming(cfg, [str(d / "IMG_8.MOV")])
    assert not d.exists()
    with pytest.raises(ValueError, match="staged"):
        imports.discard_incoming(cfg, [str(env.footage / "a.mov")])


def test_process_imports_then_scans(env, tmp_path):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    make_clip(outside / "clip.mov", duration=2, freq=330)
    lst = tmp_path / "list.json"
    lst.write_text(json.dumps({"paths": [str(outside / "clip.mov")]}))
    events = run_process(env, "--stages", "import,scan", "--import-list", str(lst))
    done = [e for e in events if e["event"] == "stage_done"]
    assert [e["stage"] for e in done] == ["import", "scan"]
    assert done[0]["summary"] == "1 imported"
    assert events[-1]["ok"] is True, events
    paths = [r["path"] for r in rows(env, "SELECT path FROM file")]
    assert len(paths) == 1 and "/Distaph Imports/" in paths[0]
    assert (outside / "clip.mov").exists()


def test_process_wont_import_without_a_list(env):
    events = run_process(env, "--stages", "import,scan")
    assert events[-1]["ok"] is False


def test_engine_take_drop_watches_and_imports(env, engine, tmp_path):
    keep = tmp_path / "Old Drive"
    keep.mkdir()
    make_clip(keep / "k.mov", duration=2, freq=550)
    copy = tmp_path / "copy-me"
    copy.mkdir()
    make_clip(copy / "c.mov", duration=2, freq=660)
    e = engine()
    plan = e.ask("sources.drop", paths=[str(keep / "k.mov"), str(copy / "c.mov")])["result"]
    assert [g["folder"] for g in plan["outside"]] == [str(keep), str(copy)]
    progress = [m for m in e.events if m.get("event") == "progress"]
    assert progress and progress[-1] == {"event": "progress", "cmd": "sources.drop",
                                         "done": 2, "total": 2, "item": ""}
    r = e.ask("sources.take_drop", watch=[str(keep)], **{"import": [str(copy / "c.mov")]})
    assert r.get("error") is None, r
    assert r["result"]["new_sources"] == [str(keep)]
    log = Path(r["result"]["job"]["log"])
    for _ in range(300):
        if log.exists() and '"event": "done"' in log.read_text():
            break
        time.sleep(0.1)
    events = [json.loads(l) for l in log.read_text().splitlines() if l.strip()]
    assert events[-1]["ok"] is True, events
    # The job uses the library's own database, as in the app.
    conn = sqlite3.connect(env.library / "db" / "archive.sqlite")
    paths = sorted(r[0] for r in conn.execute("SELECT path FROM file"))
    assert len(paths) == 2 and str(keep / "k.mov") in paths
    assert any(p.startswith(str(env.footage / "Distaph Imports")) for p in paths)


def scanned_twin(env, tmp_path, name="twin.mov", freq=440):
    """A clip in the library, and an identical copy outside it."""
    make_clip(env.footage / name, duration=2, freq=freq)
    run_process(env, "--stages", "scan")
    outside = tmp_path / f"card-{freq}"
    outside.mkdir()
    (outside / name).write_bytes((env.footage / name).read_bytes())
    clip_id = rows(env, f"SELECT clip_id FROM file WHERE path LIKE '%{name}'")[0]["clip_id"]
    return outside / name, clip_id


def test_plan_lists_videos_already_in_the_library(env, tmp_path):
    copy, clip_id = scanned_twin(env, tmp_path)
    (copy.parent / "new.mov").write_bytes(b"brand new")
    seen = []
    plan = imports.plan_drop(cfg_of(env), db_of(env), [str(copy.parent)],
                             progress=lambda d, t, i: seen.append((d, t)))
    g = plan["outside"][0]
    assert g["videos"] == 1 and g["bytes"] == len(b"brand new")
    assert g["known"] == [{"path": str(copy), "clip_id": clip_id, "name": "twin.mov"}]
    assert g["deleted"] == []
    assert seen[-1] == (2, 2)


def test_plan_checks_videos_an_app_handed_over(env, tmp_path):
    copy, clip_id = scanned_twin(env, tmp_path)
    cfg = cfg_of(env)
    d = imports.incoming_dir(cfg)
    (d / "IMG_1.MOV").write_bytes(copy.read_bytes())
    (d / "IMG_2.MOV").write_bytes(b"new")
    plan = imports.plan_drop(cfg, db_of(env), [],
                             received=[str(d / "IMG_1.MOV"), str(d / "IMG_2.MOV")])
    assert plan["outside"] == []
    assert plan["received"] == {"videos": 1, "bytes": 3, "deleted": [], "known": [
        {"path": str(d / "IMG_1.MOV"), "clip_id": clip_id, "name": "twin.mov"}]}
    with pytest.raises(ValueError, match="staged"):
        imports.plan_drop(cfg, db_of(env), [], received=[str(copy)])


def test_import_leaves_out_known_videos_and_throws_away_staged_ones(env, tmp_path):
    copy, clip_id = scanned_twin(env, tmp_path)
    cfg = cfg_of(env)
    d = imports.incoming_dir(cfg)
    staged = d / "IMG_1.MOV"
    staged.write_bytes(copy.read_bytes())
    r = imports.import_files(cfg, db_of(env), [str(copy), str(staged)])
    assert r["imported"] == []
    assert [a["clip_id"] for a in r["already"]] == [clip_id, clip_id]
    assert copy.exists()  # the original stays where it was
    assert not d.exists()  # the app's own received copy is gone
    assert not (env.footage / "Distaph Imports" / time.strftime("%Y-%m-%d")).exists()


def test_a_deleted_clip_comes_back_only_when_asked(env, tmp_path):
    copy, clip_id = scanned_twin(env, tmp_path)
    conn = db_of(env)
    conn.execute("UPDATE clip SET removed_at = '2026-01-01' WHERE id = ?", (clip_id,))
    plan = imports.plan_drop(cfg_of(env), conn, [str(copy)])
    g = plan["outside"][0]
    assert g["known"] == [] and g["videos"] == 0
    assert g["deleted"] == [{"path": str(copy), "clip_id": clip_id, "name": "twin.mov"}]
    r = imports.import_files(cfg_of(env), conn, [str(copy)])
    assert r["imported"] == [] and len(r["already"]) == 1
    r = imports.import_files(cfg_of(env), conn, [str(copy)], bring_back=[clip_id])
    assert r["imported"][0]["brought_back"] == clip_id
    assert conn.execute("SELECT removed_at FROM clip WHERE id = ?",
                        (clip_id,)).fetchone()[0] is None


def test_a_removed_duplicate_answers_with_the_clip_that_was_kept(env, tmp_path):
    copy, gone = scanned_twin(env, tmp_path)
    make_clip(env.footage / "kept.mov", duration=2, freq=880)
    run_process(env, "--stages", "scan")
    kept = rows(env, "SELECT clip_id FROM file WHERE path LIKE '%kept.mov'")[0]["clip_id"]
    conn = db_of(env)
    conn.execute("UPDATE clip SET removed_at = '2026-01-01', merged_into = ? WHERE id = ?",
                 (kept, gone))
    g = imports.plan_drop(cfg_of(env), conn, [str(copy)])["outside"][0]
    assert g["known"] == [{"path": str(copy), "clip_id": kept, "name": "kept.mov"}]


def test_process_reports_what_was_already_there(env, tmp_path):
    copy, _ = scanned_twin(env, tmp_path)
    lst = tmp_path / "list.json"
    lst.write_text(json.dumps({"paths": [str(copy)]}))
    events = run_process(env, "--stages", "import", "--import-list", str(lst))
    done = [e for e in events if e["event"] == "stage_done"]
    assert done[0]["summary"] == "0 imported, 1 already in the library"


def test_photos_videos_already_in_the_library_are_recognised_before_export(env, tmp_path):
    copy, clip_id = scanned_twin(env, tmp_path, name="IMG_0042.MOV")
    conn = db_of(env)
    size = copy.stat().st_size
    conn.execute("UPDATE clip SET capture_date = '2026-03-01T10:00:00+00:00' WHERE id = ?",
                 (clip_id,))
    got = imports.match_photos(conn, [
        {"key": "a", "name": "img_0042", "bytes": size, "recorded": "2026-03-01T10:00:03Z"},
        {"key": "b", "name": "IMG_0042", "bytes": size + 1, "recorded": None},
        {"key": "c", "name": "IMG_0043", "bytes": size, "recorded": None},
        {"key": "d", "name": "IMG_0042", "bytes": size, "recorded": "2026-03-02T10:00:00Z"},
        {"key": "e", "name": "IMG_0042", "bytes": size, "recorded": None}])
    assert got["a"] == {"clip_id": clip_id, "name": "IMG_0042.MOV"}
    assert got["e"] == got["a"]
    assert got["b"] is None and got["c"] is None and got["d"] is None


def test_photos_match_allows_the_clash_suffix_and_skips_deleted_clips(env, tmp_path):
    copy, clip_id = scanned_twin(env, tmp_path, name="IMG_0050 2.MOV")
    conn = db_of(env)
    item = {"key": "k", "name": "IMG_0050", "bytes": copy.stat().st_size, "recorded": None}
    assert imports.match_photos(conn, [item])["k"]["clip_id"] == clip_id
    conn.execute("UPDATE clip SET removed_at = '2026-01-01' WHERE id = ?", (clip_id,))
    assert imports.match_photos(conn, [item])["k"] is None


# ---------------------------------------------------------------- moving (specs/20)

def day_dir(env):
    return env.footage / "Distaph Imports" / time.strftime("%Y-%m-%d")


def test_moving_on_the_same_disk_renames_and_removes_the_emptied_folder(env, tmp_path):
    card = tmp_path / "card"
    (card / "sub").mkdir(parents=True)
    (card / "a.mov").write_bytes(b"aaa")
    (card / "sub" / "b.mp4").write_bytes(b"bbb")
    (card / ".DS_Store").write_bytes(b"x")
    other = tmp_path / "other"
    other.mkdir()
    (other / "c.mov").write_bytes(b"ccc")
    (other / "notes.txt").write_text("stays")
    r = imports.import_files(cfg_of(env), db_of(env), [str(card), str(other / "c.mov")],
                             move=[str(card), str(other / "c.mov")])
    assert r["errors"] == []
    assert all(x["moved"] for x in r["imported"])
    assert (day_dir(env) / "card" / "sub" / "b.mp4").read_bytes() == b"bbb"
    assert (day_dir(env) / "c.mov").read_bytes() == b"ccc"
    assert not card.exists()  # nothing left in it
    assert (other / "notes.txt").exists() and not (other / "c.mov").exists()


def test_a_folder_with_other_files_stays_when_its_videos_move(env, tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    (card / "a.mov").write_bytes(b"aaa")
    (card / "photo.jpg").write_bytes(b"jpg")
    imports.import_files(cfg_of(env), db_of(env), [str(card)], move=[str(card)])
    assert (card / "photo.jpg").exists() and not (card / "a.mov").exists()


def test_moving_from_another_disk_checks_the_copy_then_trashes_the_original(
        env, tmp_path, monkeypatch):
    trash = tmp_path / "my-trash"
    trash.mkdir()
    monkeypatch.setenv("DISTAPH_TRASH_DIR", str(trash))
    monkeypatch.setattr(imports, "_same_disk", lambda a, b: False)
    src = tmp_path / "card" / "a.mov"
    src.parent.mkdir()
    src.write_bytes(b"original")
    r = imports.import_files(cfg_of(env), db_of(env), [str(src)], move=[str(src)])
    assert r["errors"] == [] and r["imported"][0]["moved"]
    assert (day_dir(env) / "a.mov").read_bytes() == b"original"
    assert not src.exists() and (trash / "a.mov").read_bytes() == b"original"


def test_a_copy_that_doesnt_match_leaves_the_original(env, tmp_path, monkeypatch):
    monkeypatch.setattr(imports, "_same_disk", lambda a, b: False)
    monkeypatch.setattr(imports.shutil, "copy2",
                        lambda a, b: Path(b).write_bytes(b"garbled!"))
    src = tmp_path / "card" / "a.mov"
    src.parent.mkdir()
    src.write_bytes(b"original")
    r = imports.import_files(cfg_of(env), db_of(env), [str(src)], move=[str(src)])
    assert r["imported"] == [] and "didn't match" in r["errors"][0]["error"]
    assert src.read_bytes() == b"original"
    assert list(day_dir(env).iterdir()) == []


def test_a_locked_folder_is_not_moved_from(env, tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    (card / "a.mov").write_bytes(b"aaa")
    card.chmod(0o555)
    try:
        r = imports.import_files(cfg_of(env), db_of(env), [str(card)], move=[str(card)])
    finally:
        card.chmod(0o755)
    assert r["imported"] == [] and "can't be moved" in r["errors"][0]["error"]
    assert (card / "a.mov").exists()


def test_moving_leaves_videos_already_in_the_library_alone(env, tmp_path):
    copy, clip_id = scanned_twin(env, tmp_path)
    r = imports.import_files(cfg_of(env), db_of(env), [str(copy)], move=[str(copy)])
    assert r["imported"] == [] and r["already"][0]["clip_id"] == clip_id
    assert copy.exists()


def test_process_reports_moves(env, tmp_path):
    card = tmp_path / "card"
    card.mkdir()
    make_clip(card / "m.mov", duration=1, freq=660)
    lst = tmp_path / "list.json"
    lst.write_text(json.dumps({"paths": [str(card)], "move": [str(card)]}))
    events = run_process(env, "--stages", "import", "--import-list", str(lst))
    done = [e for e in events if e["event"] == "stage_done"]
    assert done[0]["summary"] == "1 moved"
