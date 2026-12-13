import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
STUBS = Path(__file__).resolve().parent / "stubs"
STUB_WHISPER = "stub-org/stub-whisper"
STUB_VLM = "stub-org/stub-vlm"
STUB_EMBEDDER = "stub-org/stub-embedder"


def make_clip(path, *, duration, freq, creation_time=None):
    """Tiny synthetic clip: test pattern + tone. Distinct freq => distinct hash."""
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "lavfi", "-i", f"testsrc=duration={duration}:size=320x240:rate=30",
           "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}",
           "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest"]
    if creation_time:
        cmd += ["-metadata", f"creation_time={creation_time}"]
    subprocess.run(cmd + [str(path)], check=True, capture_output=True)


@pytest.fixture
def env(tmp_path):
    """An isolated library: one footage source, a db, a config with stub
    models. `intake` is an alias for the source folder (older tests)."""
    footage = tmp_path / "footage"
    footage.mkdir()
    trash = tmp_path / "trash"
    trash.mkdir()
    cfg = tmp_path / "library" / "distaph.toml"
    cfg.parent.mkdir()
    cfg.write_text(
        '# test library\n\n[db]\npath = "db/archive.sqlite"\n'
        f'\n[models]\nwhisper = "{STUB_WHISPER}"\nvlm = "{STUB_VLM}"\n'
        f'embedder = "{STUB_EMBEDDER}"\n'
        f'\n[[sources]]\npath = "{footage}"\nname = "Footage"\n')
    return SimpleNamespace(footage=footage, intake=footage, trash=trash, cfg=cfg,
                           library=cfg.parent, db=tmp_path / "db.sqlite")


def child_env(env_extra=None):
    return dict(os.environ, PYTHONPATH=str(STUBS),
                DISTAPH_CHILD_PYTHON=sys.executable, **(env_extra or {}))


def run_script(script, e, *extra, expect_ok=True, env_extra=None):
    """Invoke a scripts/ CLI with the stubs dir on PYTHONPATH (hermetic models).
    DISTAPH_CHILD_PYTHON keeps process's child stages on this interpreter + stubs."""
    env_vars = child_env({"DISTAPH_TRASH_DIR": str(e.trash), **(env_extra or {})})
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / script), "--config", str(e.cfg),
         "--db", str(e.db), "--json", *extra],
        capture_output=True, text=True, env=env_vars)
    if expect_ok:
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)
    return r


def rows(e, sql):
    conn = sqlite3.connect(e.db)
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute(sql)]


def ingest_pair(e):
    make_clip(e.intake / "01012026_120000_A.mov", duration=3, freq=440,
              creation_time="2026-01-01T12:00:00.000000Z")
    make_clip(e.intake / "01012026_120000_B.mov", duration=3, freq=445,
              creation_time="2026-01-01T12:00:00.000000Z")
    return run_script("scan", e)


def run_process(e, *extra):
    """Run scripts/process; returns its events (JSON Lines)."""
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "process"), "--config", str(e.cfg),
         "--db", str(e.db), *extra],
        capture_output=True, text=True,
        env=child_env({"DISTAPH_TRASH_DIR": str(e.trash)}))
    events = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
    assert events and events[-1]["event"] == "done", r.stdout + r.stderr
    return events
