import json
import os
import sqlite3
import subprocess
import sys
import tempfile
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


# Scripts that talk to the open app's engine instead of the database
# (specs/13-one-engine.md): they take no --db.
THROUGH_ENGINE = {"search", "video", "notes"}


@pytest.fixture(autouse=True)
def run_dir(monkeypatch):
    """Engine sockets go in a short folder of their own (socket paths are
    limited to 104 characters, and must not touch the real ~/.config)."""
    d = tempfile.mkdtemp(prefix="dr", dir="/tmp")
    monkeypatch.setenv("DISTAPH_RUN_DIR", d)
    yield Path(d)
    subprocess.run(["rm", "-rf", d])


class RunningEngine:
    """scripts/engine-server as the app runs it: requests on stdin, answers
    and events on stdout."""

    def __init__(self, e):
        self.proc = subprocess.Popen(
            [sys.executable, str(SCRIPTS / "engine-server"), "--config", str(e.cfg),
             "--db", str(e.db)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
            env=child_env({"DISTAPH_TRASH_DIR": str(e.trash)}))
        self.events: list[dict] = []
        self.next_id = 1
        first = json.loads(self.proc.stdout.readline() or "{}")
        assert first.get("event") == "ready", self.proc.stderr.read()

    def ask(self, cmd, **args):
        """A request from the app; events that arrive first are kept."""
        rid, self.next_id = self.next_id, self.next_id + 1
        self.proc.stdin.write(json.dumps({"id": rid, "cmd": cmd, "args": args}) + "\n")
        self.proc.stdin.flush()
        while True:
            msg = json.loads(self.proc.stdout.readline())
            if msg.get("id") == rid:
                return msg
            self.events.append(msg)

    def next_event(self):
        if self.events:
            return self.events.pop(0)
        return json.loads(self.proc.stdout.readline())

    def close(self):
        """Quit the app: its engine saves and stops."""
        if self.proc.poll() is None:
            self.proc.stdin.close()
            self.proc.wait(timeout=30)


@pytest.fixture
def engine(env):
    """Start the app's engine for `env`'s library: engine(env)."""
    started = []

    def start(e=env):
        r = RunningEngine(e)
        started.append(r)
        return r
    yield start
    for r in started:
        r.close()


def run_script(script, e, *extra, expect_ok=True, env_extra=None):
    """Invoke a scripts/ CLI with the stubs dir on PYTHONPATH (hermetic models).
    DISTAPH_CHILD_PYTHON keeps process's child stages on this interpreter + stubs."""
    env_vars = child_env({"DISTAPH_TRASH_DIR": str(e.trash), **(env_extra or {})})
    db = [] if script in THROUGH_ENGINE else ["--db", str(e.db)]
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / script), "--config", str(e.cfg),
         *db, "--json", *extra],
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
