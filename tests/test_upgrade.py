"""upgrade-library and restore-names: moving a library made before the app
(spec 09, "Starting fresh")."""

import json
import sqlite3
import subprocess
import sys

from conftest import SCRIPTS


def old_library(tmp_path):
    """A library in the old layout: [media]/[vault] settings, an archive of
    files renamed to content codes, and an old-schema catalog."""
    lib = tmp_path / "lib"
    archive = tmp_path / "archive"
    (archive / "3f").mkdir(parents=True)
    (archive / "a1").mkdir()
    (archive / "3f" / "3fa9.mov").write_bytes(b"one")
    (archive / "a1" / "a1b2.mov").write_bytes(b"two")
    (lib / "db").mkdir(parents=True)
    (lib / "vault" / "projects" / "crafts").mkdir(parents=True)
    (lib / "vault" / "projects" / "crafts.md").write_text("# Crafts\n")
    (lib / "vault" / "projects" / "crafts" / "charango.md").write_text(
        '---\nslug: crafts/charango\naliases: ["the charango"]\n---\n# Charango Restoration\n')
    (lib / "facts").mkdir()
    (lib / "facts" / "clip.jsonl").write_text('{"old": true}\n')
    (lib / "distaph.toml").write_text(
        '# my library\n\n[db]\npath = "db/archive.sqlite"\n\n'
        f'[media]\narchive = "{archive}"\nintake = "/nowhere"\n\n'
        '[vault]\npath = "vault"\n\n[models]\nwhisper = "x/y"\n')
    c = sqlite3.connect(lib / "db" / "archive.sqlite")
    c.execute("CREATE TABLE clip (id TEXT PRIMARY KEY, path TEXT, source_name TEXT, "
              "capture_date TEXT)")
    c.executemany("INSERT INTO clip VALUES (?,?,?,?)", [
        # Filmed 9 pm on 3 May in UTC-5: the folder is 3 May, not 4 May.
        ("c1", str(archive / "3f" / "3fa9.mov"), "IMG_1001.MOV", "2019-05-03T21:00:00-05:00"),
        ("c2", str(archive / "a1" / "a1b2.mov"), "IMG_1001.MOV", "2019-05-03T22:00:00-05:00"),
        ("c3", str(archive / "zz" / "gone.mov"), "lost.mov", None),
    ])
    c.commit()
    c.close()
    subprocess.run(["git", "init", "-q", "-b", "main", str(lib)], check=True)
    return lib, archive


def run(script, lib, *args):
    return subprocess.run([sys.executable, str(SCRIPTS / script), "--config",
                           str(lib / "distaph.toml"), *args],
                          capture_output=True, text=True)


def test_upgrade_preview_changes_nothing(tmp_path):
    lib, archive = old_library(tmp_path)
    before = (lib / "distaph.toml").read_text()
    r = run("upgrade-library", lib, "--json")
    assert r.returncode == 0, r.stderr
    plan = json.loads(r.stdout)
    assert plan["needed"] and plan["old_clips"] == 3 and plan["projects_to_import"] == 2
    assert plan["archive_source"] == str(archive) and plan["archive_connected"]
    assert (lib / "distaph.toml").read_text() == before
    assert (lib / "db" / "archive.sqlite").exists()


def test_upgrade_apply_then_restore_names(tmp_path):
    lib, archive = old_library(tmp_path)
    r = run("upgrade-library", lib, "--apply", "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["projects_imported"] == 2

    text = (lib / "distaph.toml").read_text()
    assert "[media]" not in text and "[vault]" not in text
    assert "# my library" in text and "[models]" in text
    assert f'path = "{archive}"' in text and 'name = "Archive"' in text
    kept = list((lib / "db").glob("before-app-*.sqlite"))
    assert len(kept) == 1
    assert not (lib / "facts" / "clip.jsonl").exists() or \
        '"old"' not in (lib / "facts" / "clip.jsonl").read_text()

    c = sqlite3.connect(lib / "db" / "archive.sqlite")
    projects = dict(c.execute("SELECT slug, title FROM project"))
    assert projects == {"crafts": "Crafts", "crafts/charango": "Charango Restoration"}
    assert run("upgrade-library", lib, "--json").stdout.strip() == '{"needed": false}'

    # restore-names finds the old catalog and the Archive source by itself.
    r = run("restore-names", lib, "--json")
    assert r.returncode == 0, r.stderr
    preview = json.loads(r.stdout)
    assert preview["renames"] == 2 and len(preview["missing"]) == 1
    assert (archive / "3f" / "3fa9.mov").exists()

    r = run("restore-names", lib, "--apply", "--json")
    assert r.returncode == 0, r.stderr
    day = archive / "2019" / "2019-05-03"
    assert sorted(p.name for p in day.iterdir()) == ["IMG_1001 (2).MOV", "IMG_1001.MOV"]
    assert sorted(p.name for p in archive.iterdir()) == ["2019"]  # empty code folders removed


def test_restore_names_without_upgrade_says_why(tmp_path, env):
    r = subprocess.run([sys.executable, str(SCRIPTS / "restore-names"), "--config", str(env.cfg)],
                       capture_output=True, text=True)
    assert r.returncode != 0
    assert "no old catalog" in r.stderr


def test_local_day(monkeypatch):
    import time
    sys.path.insert(0, str(SCRIPTS))
    from engine.media import local_day
    monkeypatch.setenv("TZ", "America/Chicago")
    time.tzset()
    try:
        assert local_day("2026-01-25T03:41:46+00:00") == "2026-01-24"   # UTC: this Mac's day
        assert local_day("2026-01-24T21:41:46-06:00") == "2026-01-24"   # the camera's own zone
        assert local_day(None) is None
    finally:
        monkeypatch.undo()
        time.tzset()
