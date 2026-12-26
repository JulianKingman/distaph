"""Inbox: shoots, project decisions, dates, duplicates and copies
(specs/09-native-app.md, "Inbox")."""

import shutil
import subprocess
import sys

import pytest

from conftest import make_clip, rows, run_script, SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from common import load_config, open_db  # noqa: E402
from engine import dupes, inbox, projects  # noqa: E402


@pytest.fixture
def lib(env, monkeypatch):
    monkeypatch.setenv("DISTAPH_TRASH_DIR", str(env.trash))
    cfg = load_config(str(env.cfg))
    conn = open_db(cfg, str(env.db))
    return env, cfg, conn


def reencode(src, dst, size="160x120"):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-s", size,
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(dst)],
                   check=True, capture_output=True)


def clip(cid, date, duration=60.0, folder="/f"):
    return {"id": cid, "path": f"{folder}/{cid}.mov", "capture_date": date,
            "duration_s": duration}


def groups(clips):
    """Clip ids per group."""
    return [[c["id"] for c in t["members"]] for t in inbox.takes(clips)]


def test_recordings_that_overlap_are_one_take():
    camera = clip("camera", "2019-05-03T10:00:00Z", 60)
    screen = clip("screen", "2019-05-03T10:00:59Z", 60)      # starts before the camera stops
    after = clip("after", "2019-05-03T10:01:59Z", 60)        # starts as the screen stops
    other = clip("other", "2019-05-03T10:00:10Z", 60, "/g")  # another folder
    assert groups([camera, screen, after, other]) == [["camera", "screen"], ["after"], ["other"]]


def test_a_long_recording_holds_every_short_one_inside_it():
    clips = [clip("long", "2019-05-03T10:00:00Z", 600), clip("a", "2019-05-03T10:01:00Z", 10),
             clip("b", "2019-05-03T10:05:00Z", 10)]
    assert groups(clips) == [["long", "a", "b"]]


def test_clips_without_a_time_of_day_stay_apart():
    assert groups([clip("a", "2019-05-03"), clip("b", "2019-05-03"),
                   clip("c", None), clip("d", None)]) == [["a"], ["b"], ["c"], ["d"]]


def test_filing_part_of_a_group_leaves_the_rest(lib):
    env, cfg, conn = lib
    (env.footage / "peru").mkdir()
    for i, name in enumerate(("a", "b", "c")):
        make_clip(env.footage / "peru" / f"{name}.mov", duration=3 + i, freq=440 + 5 * i,
                  creation_time=f"2019-05-03T10:00:0{i}Z")
    run_script("scan", env)
    (group,) = inbox.shoots(conn, cfg)
    assert (group["folder_label"], group["day"], len(group["clips"])) == ("peru", "2019-05-03", 3)
    first, *rest = [c["id"] for c in group["clips"]]
    inbox.assign(conn, [first], [], [{"title": "Peru"}])
    (left,) = inbox.shoots(conn, cfg)
    assert [c["id"] for c in left["clips"]] == rest


def test_assign_creates_project_on_the_spot_and_clears_the_inbox(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "a.mov", duration=3, freq=440, creation_time="2019-05-03T10:00:00Z")
    run_script("scan", env)
    cid = rows(env, "SELECT id FROM clip")[0]["id"]
    projects.create(conn, "Travel")
    r = inbox.assign(conn, [cid], [], [{"title": "Peru", "parent": "travel"}])
    assert r["projects"] == ["travel/peru"]
    assert inbox.shoots(conn, cfg) == []
    assert inbox.count(conn) == 0


def test_dates_suggested_from_names_and_set_by_you(lib):
    env, cfg, conn = lib
    (env.footage / "2019-05-03 market").mkdir()
    make_clip(env.footage / "2019-05-03 market" / "IMG_08172025.mov", duration=3, freq=440)
    run_script("scan", env)
    item = inbox.undated(conn, cfg)[0]
    dates = [s["date"] for s in item["suggestions"]]
    assert dates[:2] == ["2025-08-17", "2019-05-03"]  # file name first, then folder
    inbox.set_date(conn, [item["clip"]["id"]], "2019-05-03")
    c = rows(env, "SELECT * FROM clip")[0]
    assert c["capture_date"] == "2019-05-03" and c["capture_date_source"] == "manual"
    assert inbox.undated(conn, cfg) == []


def test_reencoded_copy_is_a_possible_duplicate_and_unrelated_is_not(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "orig.mov", duration=4, freq=440)
    reencode(env.footage / "orig.mov", env.footage / "small export.mov")
    # same length, different picture: must NOT pair
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "mandelbrot=size=320x240:rate=30", "-t", "4", "-c:v", "libx264",
                    "-preset", "ultrafast", str(env.footage / "other.mov")],
                   check=True, capture_output=True)
    run_script("scan", env)
    r = dupes.find(conn)
    names = {c["id"]: c["source_name"] for c in rows(env, "SELECT * FROM clip")}
    pairs = [{names[p["a"]], names[p["b"]]} for p in r["pairs"]]
    assert pairs == [{"orig.mov", "small export.mov"}]


def test_same_moves_the_other_file_to_trash_and_merges_projects(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "orig.mov", duration=4, freq=440)
    reencode(env.footage / "orig.mov", env.footage / "small.mov")
    run_script("scan", env)
    dupes.find(conn)
    item = inbox.dupes(conn, cfg)[0]
    by_name = {item["a"]["name"]: item["a"]["id"], item["b"]["name"]: item["b"]["id"]}
    keep, drop = by_name["orig.mov"], by_name["small.mov"]
    projects.create(conn, "Music")
    inbox.assign(conn, [drop], ["music"])
    r = inbox.dupe_same(conn, item["a"]["id"], item["b"]["id"], keep)
    assert r["removed"] == drop and not (env.footage / "small.mov").exists()
    assert (env.trash / "small.mov").exists()
    assert rows(env, f"SELECT project FROM clip_project WHERE clip_id = '{keep}'") == [
        {"project": "music"}]
    removed = rows(env, f"SELECT * FROM clip WHERE id = '{drop}'")[0]
    assert removed["removed_at"] and removed["merged_into"] == keep
    assert inbox.dupes(conn, cfg) == []


def test_different_is_remembered(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "orig.mov", duration=4, freq=440)
    reencode(env.footage / "orig.mov", env.footage / "small.mov")
    run_script("scan", env)
    dupes.find(conn)
    p = inbox.dupes(conn, cfg)[0]
    inbox.dupe_different(conn, p["a"]["id"], p["b"]["id"])
    assert dupes.find(conn)["pairs"] == []


def test_identical_copies_checked_in_full_then_trashed(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    shutil.copy2(env.footage / "a.mov", env.footage / "a copy.mov")
    run_script("scan", env)
    item = inbox.copies(conn, cfg)[0]
    r = inbox.copies_keep(conn, item["clip"]["id"], str(env.footage / "a.mov"))
    assert r["trashed"] == [str(env.footage / "a copy.mov")]
    assert (env.footage / "a.mov").exists() and not (env.footage / "a copy.mov").exists()
    assert inbox.copies(conn, cfg) == []


def test_keeping_every_copy_stops_asking(lib):
    env, cfg, conn = lib
    make_clip(env.footage / "a.mov", duration=3, freq=440)
    shutil.copy2(env.footage / "a.mov", env.footage / "backup.mov")
    run_script("scan", env)
    inbox.copies_keep_all(conn, inbox.copies(conn, cfg)[0]["clip"]["id"])
    assert inbox.copies(conn, cfg) == []
    assert (env.footage / "backup.mov").exists()


def test_clip_used_in_a_video_is_never_removed(lib):
    env, cfg, conn = lib
    from engine import videos
    make_clip(env.footage / "orig.mov", duration=4, freq=440)
    reencode(env.footage / "orig.mov", env.footage / "small.mov")
    run_script("scan", env)
    run_script("transcribe", env)
    dupes.find(conn)
    p = inbox.dupes(conn, cfg)[0]
    small = p["a"]["id"] if p["a"]["name"] == "small.mov" else p["b"]["id"]
    orig = p["b"]["id"] if small == p["a"]["id"] else p["a"]["id"]
    seg = rows(env, f"SELECT id FROM segment WHERE clip_id = '{small}'")[0]["id"]
    v = videos.create(conn, "Test")
    videos.set_items(conn, v["id"], [seg])
    with pytest.raises(inbox.InboxError, match="used in: Test"):
        inbox.dupe_same(conn, p["a"]["id"], p["b"]["id"], orig)
    assert (env.footage / "small.mov").exists()
