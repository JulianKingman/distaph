"""Clips recorded at the same time are one take (specs/22-angles-together.md)."""

import sys

import pytest

from conftest import SCRIPTS, make_clip, rows, run_script

sys.path.insert(0, str(SCRIPTS))
from common import load_config, open_db  # noqa: E402
from engine import angles, inbox, library, timeline  # noqa: E402

T = "2026-03-01T10:00:%02d+00:00"
PLAIN, INVERSE = ",".join(["0" * 16] * 3), ",".join(["f" * 16] * 3)  # frame hashes


@pytest.fixture
def lib(env):
    cfg = load_config(str(env.cfg))
    conn = open_db(cfg, str(env.db))

    def add(cid, date=T % 0, length=60.0, look=None, folder="/f", source="embedded", **more):
        row = {"id": cid, "fingerprint": cid, "size_bytes": 1, "path": f"{folder}/{cid}.mov",
               "source_name": f"{cid}.mov", "duration_s": length, "fps": 30.0, "width": 320,
               "height": 240, "capture_date": date, "capture_date_source": source,
               "signature": look, "ingested_at": T % 0, **more}
        conn.execute(f"INSERT INTO clip ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                     list(row.values()))
    return cfg, conn, add


def together(conn):
    out = {}
    for r in conn.execute("SELECT id, take_group FROM clip WHERE take_group IS NOT NULL ORDER BY id"):
        out.setdefault(r["take_group"], []).append(r["id"])
    return sorted(out.values())


def shown(cfg, conn, **a):
    return [[c["id"] for c in t["clips"]] for t in library.takes(conn, cfg, **a)["takes"]]


def test_two_cameras_in_different_folders_a_second_apart(lib):
    cfg, conn, add = lib
    add("a", look=PLAIN)
    add("b", T % 1, 60.3, look=INVERSE, folder="/g")
    add("later", "2026-03-01T10:01:30+00:00")
    assert angles.link(conn) == 2
    assert together(conn) == [["a", "b"]]
    assert angles.link(conn) == 0  # nothing left to do


def test_a_resaved_copy_is_a_duplicate_not_an_angle(lib):
    cfg, conn, add = lib
    add("a", look=PLAIN)
    add("copy", look=PLAIN)
    add("unseen")  # pictures not compared yet
    angles.link(conn)
    assert together(conn) == []
    conn.execute("INSERT INTO dupe_pair (a, b, distance, status, found_at) "
                 "VALUES ('a', 'copy', 0, 'different', '')")  # you said they aren't
    angles.link(conn)
    assert together(conn) == [["a", "copy"]]


def test_a_screen_recording_and_the_camera_filming_it(lib):
    cfg, conn, add = lib
    add("camera")
    add("screen", T % 20, 30)
    add("brush", T % 55, 60)  # only 5 of 60 seconds shared
    angles.link(conn)
    assert together(conn) == [["camera", "screen"]]
    both = rows_by_id(conn)
    assert both["camera"]["is_canonical_audio"] == both["screen"]["is_canonical_audio"] == 1
    assert angles.offset(both["camera"], both["screen"]) == -20
    assert [(a["id"], a["offset"]) for a in library.clip(conn, cfg, "screen")["angles"]] == [("camera", 20)]


def rows_by_id(conn):
    return {r["id"]: dict(r) for r in conn.execute("SELECT * FROM clip")}


def test_times_set_by_hand_and_bare_days_never_link(lib):
    cfg, conn, add = lib
    add("a")
    add("hand", T % 5, 30, source="manual")
    add("day", "2026-03-01", 30)
    add("none", None, 30, source=None)
    assert angles.link(conn) == 0


def test_shared_sound_is_transcribed_once_and_someone_takes_over(lib):
    cfg, conn, add = lib
    add("a", look=PLAIN)
    add("b", look=INVERSE)
    add("c", "2026-03-02T10:00:00+00:00", look=PLAIN, transcribed_at=T % 0)
    add("d", "2026-03-02T10:00:00+00:00", look=INVERSE, transcribed_at=T % 0)
    angles.link(conn)
    sound = {k: v["is_canonical_audio"] for k, v in rows_by_id(conn).items()}
    assert sound == {"a": 1, "b": 0, "c": 1, "d": 1}  # existing transcripts are kept
    conn.execute("UPDATE clip SET removed_at = 'x' WHERE id = 'a'")
    angles.link(conn)
    assert rows_by_id(conn)["b"]["is_canonical_audio"] == 1


def test_corrections_stick(lib):
    cfg, conn, add = lib
    add("a", look=PLAIN)
    add("b", look=INVERSE)
    add("far", "2026-05-01T10:00:00+00:00")
    angles.link(conn)
    angles.separate(conn, "b")
    assert angles.link(conn) == 0 and together(conn) == []
    assert rows_by_id(conn)["b"]["is_canonical_audio"] == 1
    assert len(inbox.takes([dict(r) for r in conn.execute("SELECT * FROM clip")])) == 3
    angles.link_by_hand(conn, ["a", "far"])
    angles.link(conn)
    assert together(conn) == [["a", "far"]]
    with pytest.raises(angles.AngleError):
        angles.separate(conn, "b")


def test_the_library_never_splits_a_take(lib):
    cfg, conn, add = lib
    add("a", look=PLAIN)
    add("z", look=INVERSE, folder="/g")
    add("m", T % 10, 50)  # a third angle
    add("next", "2026-03-02T10:00:00+00:00")
    add("early", "2026-02-01T10:00:00+00:00")
    angles.link(conn)
    take = ["a", "z", "m"]
    assert shown(cfg, conn) == [["early"], take, ["next"]]
    assert shown(cfg, conn, sort="date_desc") == [["next"], take, ["early"]]
    assert shown(cfg, conn, sort="name") == [take, ["early"], ["next"]]
    assert shown(cfg, conn, limit=1, offset=1) == [take]
    page = library.takes(conn, cfg, limit=1)
    assert (page["total"], page["clips"]) == (3, 5)
    assert shown(cfg, conn, ids=["z"]) == [take]  # one matching angle shows them all
    assert len(library.clips(conn, cfg)["clips"]) == 5  # assistants still get a flat list


def test_the_inbox_groups_linked_angles_across_folders(lib):
    cfg, conn, add = lib
    add("a", look=PLAIN)
    add("b", look=INVERSE, folder="/g")
    angles.link(conn)
    (take,) = inbox.takes([dict(r) for r in conn.execute("SELECT * FROM clip")])
    assert [c["id"] for c in take["members"]] == ["a", "b"]


def test_picture_in_picture_lines_up_a_camera_that_started_later(lib):
    cfg, conn, add = lib
    add("camera")
    add("screen", T % 20, 40)
    angles.link(conn)
    conn.execute("INSERT INTO segment (id, clip_id, gen, idx, t_in, t_out, text) "
                 "VALUES ('early', 'camera', 1, 0, 5, 8, 'x'), ('seg', 'camera', 1, 1, 30, 33, 'x')")
    segs = timeline.resolve(conn, [{"id": "seg", "pip": True}])
    assert segs[0]["pip_clip"]["clip_id"] == "screen"
    assert 'start="300/30s"' in timeline.emit_fcpxml("t", segs)  # 10 s into the screen recording
    with pytest.raises(timeline.TimelineError, match="wasn't recording yet"):
        timeline.resolve(conn, [{"id": "early", "pip": True}])


def test_real_files_link_once_their_pictures_are_compared(env, engine):
    (env.footage / "x").mkdir()
    make_clip(env.footage / "one.mov", duration=3, freq=440, creation_time=T % 0)
    make_clip(env.footage / "x" / "two.mov", duration=3, freq=445, creation_time=T % 0)
    run_script("scan", env)
    run_script("dupes", env)
    # Both show the same test picture, so that's a possible duplicate.
    assert rows(env, "SELECT count(*) AS n FROM dupe_pair")[0]["n"] == 1
    assert all(c["take_group"] is None for c in rows(env, "SELECT * FROM clip"))
    e = engine()
    ids = [c["id"] for c in rows(env, "SELECT id FROM clip ORDER BY id")]
    linked = e.ask("angles.link", clip_ids=ids)
    assert linked["ok"] and linked["undo"]["label"] == "Link as Angles"
    assert e.ask("library.takes")["result"]["total"] == 1
    assert e.ask("undo.apply", step=linked["undo"]["step"], record_as="r1")["ok"]
    assert e.ask("library.takes")["result"]["total"] == 2
