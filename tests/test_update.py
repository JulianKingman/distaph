"""Updating an install (specs/23-updating.md), on throwaway git repositories
whose build-app is a stand-in."""

import json
import os
import shutil
import subprocess
import sys
import time

import pytest
from conftest import SCRIPTS

BUILD_OK = """#!/bin/bash
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ "$1" = "--no-link" ] || exit 9
mkdir -p "$ROOT/Distaph.app/Contents/MacOS"
cp "$ROOT/version" "$ROOT/Distaph.app/version"
"""
BUILD_FAILS = "#!/bin/bash\necho 'error: no licence'\nexit 65\n"


class Setup:
    def __init__(self, tmp):
        self.home, self.dev, self.root = tmp / "home", tmp / "dev", tmp / "install"
        self.origin, bin_ = tmp / "origin.git", tmp / "bin"
        self.opened = tmp / "opened"
        self.home.mkdir()
        bin_.mkdir()
        (bin_ / "open").write_text(f'#!/bin/bash\necho "$1" >> "{self.opened}"\n')
        (bin_ / "open").chmod(0o755)
        self.env = {**os.environ, "HOME": str(self.home), "PATH": f"{bin_}:{os.environ['PATH']}",
                    "GIT_CONFIG_NOSYSTEM": "1", "PYTHONDONTWRITEBYTECODE": "1",
                    **{f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER")
                       for k, v in (("NAME", "T"), ("EMAIL", "t@example.com"))}}
        self.git(tmp, "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.git(tmp, "init", "-q", "-b", "main", str(self.dev))
        self.git(self.dev, "remote", "add", "origin", str(self.origin))
        (self.dev / "scripts").mkdir()
        (self.dev / "macos").mkdir()
        for name in ("update", "changelog"):
            shutil.copy2(SCRIPTS / name, self.dev / "scripts" / name)
        (self.dev / ".gitignore").write_text("Distaph.app/\n")
        self.publish("one", "First\n\nChangelog: Added")
        self.git(tmp, "clone", "-q", str(self.origin), str(self.root))
        (self.root / "Distaph.app").mkdir()
        (self.root / "Distaph.app/version").write_text("one")

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def publish(self, version, message, build=BUILD_OK):
        (self.dev / "version").write_text(version)
        (self.dev / "macos/build-app").write_text(build)
        (self.dev / "macos/build-app").chmod(0o755)
        self.git(self.dev, "add", "-A")
        self.git(self.dev, "commit", "-q", "-m", message)
        self.git(self.dev, "push", "-q", "origin", "main")

    def run(self, *args):
        return subprocess.run([sys.executable, str(self.root / "scripts/update"), *args],
                              env=self.env, capture_output=True, text=True)

    def ask(self, *args):
        p = self.run(*args)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)

    def install_now(self, *args):
        """The installer, waited for. Pid of a process that has already ended."""
        gone = subprocess.Popen(["true"])
        gone.wait()
        return self.run("install-now", "--pid", str(gone.pid), *args)

    def versions(self):
        return (self.root / "version").read_text(), (self.root / "Distaph.app/version").read_text()


@pytest.fixture
def s(tmp_path):
    return Setup(tmp_path.resolve())


def two(s, **kw):
    s.publish("two", "Second\n\nChangelog: Fixed: A thing works", **kw)


def test_up_to_date(s):
    assert s.ask("check")["state"] == "up_to_date"
    assert s.ask("prepare")["state"] == "up_to_date"


def test_finds_builds_and_installs(s):
    two(s)
    assert s.ask("status")["state"] == "up_to_date"  # hasn't asked yet
    r = s.ask("check")
    assert r["state"] == "available"
    assert [(c["kind"], c["text"]) for c in r["changes"]] == [("Fixed", "A thing works")]
    assert s.ask("prepare")["state"] == "ready"
    assert s.versions() == ("one", "one")  # nothing installed yet
    assert s.ask("status")["state"] == "ready"
    p = s.install_now("--reopen")
    assert p.returncode == 0, p.stderr
    assert s.versions() == ("two", "two")
    assert s.opened.read_text().strip() == str(s.root / "Distaph.app")
    assert s.ask("result")["ok"] is True
    assert s.ask("result")["ok"] is None
    assert s.ask("check")["state"] == "up_to_date"
    assert s.git(s.root, "status", "--porcelain") == ""


def test_install_hands_over_and_waits_for_the_app(s):
    two(s)
    s.ask("prepare")
    app = subprocess.Popen(["sleep", "2"])
    s.ask("install", "--pid", str(app.pid))
    time.sleep(1)
    assert s.versions() == ("one", "one")
    app.wait()
    for _ in range(100):
        if s.versions() == ("two", "two"):
            break
        time.sleep(0.1)
    assert s.versions() == ("two", "two")
    assert not s.opened.exists()  # quit, not restart


def test_a_newer_version_replaces_a_prepared_one(s):
    two(s)
    s.ask("prepare")
    s.publish("three", "Third")
    assert s.ask("check")["state"] == "available"
    assert s.ask("prepare")["state"] == "ready"
    s.install_now()
    assert s.versions() == ("three", "three")


@pytest.mark.parametrize("case,words", [
    ("edited", "edited"), ("commit", "commits of its own"), ("branch", "not main"),
    ("in the way", "overwrite")])
def test_leaves_a_checkout_in_use_alone(s, case, words):
    (s.dev / "new-file").write_text("theirs")
    two(s)
    if case == "edited":
        (s.root / "version").write_text("mine")
    elif case == "commit":
        s.git(s.root, "commit", "-q", "--allow-empty", "-m", "mine")
    elif case == "branch":
        s.git(s.root, "switch", "-q", "-c", "mine")
    else:
        (s.root / "new-file").write_text("mine")
    r = s.ask("prepare")
    assert r["state"] == "blocked" and words in r["reason"]


def test_other_untracked_files_are_fine(s):
    (s.root / "notes.txt").write_text("mine")
    two(s)
    s.ask("prepare")
    s.install_now()
    assert s.versions() == ("two", "two")
    assert (s.root / "notes.txt").read_text() == "mine"


def test_offline(s):
    s.origin.rename(s.origin.with_name("gone"))
    p = s.run("check")
    assert p.returncode == 1 and "Couldn't reach GitHub" in p.stderr
    assert s.ask("status")["state"] == "up_to_date"


def test_failed_build_is_reported_and_remembered(s):
    two(s, build=BUILD_FAILS)
    r = s.ask("prepare")
    assert r["state"] == "failed" and "no licence" in r["reason"]
    assert s.ask("check")["state"] == "failed"
    assert s.versions() == ("one", "one")
    s.publish("three", "Works again")
    assert s.ask("check")["state"] == "available"


def test_waits_for_running_scripts(s):
    two(s)
    s.ask("prepare")
    script = s.root / "scripts/process"
    script.write_text("import time; time.sleep(3)")
    job = subprocess.Popen([sys.executable, str(script)])
    start = time.monotonic()
    s.install_now()
    assert job.poll() is not None
    assert time.monotonic() - start > 2
    assert s.versions() == ("two", "two")


def test_gives_way_when_the_app_is_open_again(s):
    two(s)
    s.ask("prepare")
    exe = s.root / "Distaph.app/Contents/MacOS/Distaph"
    app = subprocess.Popen([str(exe), "30"], executable="/bin/sleep")  # as ps shows it
    try:
        s.install_now()
        assert s.versions() == ("one", "one")
        assert s.ask("status")["state"] == "ready"
    finally:
        app.kill()
        app.wait()


def test_failure_halfway_puts_everything_back(s):
    two(s)
    s.ask("prepare")
    head = s.git(s.root, "rev-parse", "HEAD")
    (s.root / ".git/index.lock").touch()  # git refuses to move the checkout
    p = s.install_now("--reopen")
    assert p.returncode != 0
    assert s.versions() == ("one", "one")
    assert s.git(s.root, "rev-parse", "HEAD") == head
    r = s.ask("result")
    assert r["ok"] is False and "put back" in r["message"]
    assert s.opened.exists()  # Distaph still comes back
    (s.root / ".git/index.lock").unlink()
    assert s.ask("prepare")["state"] == "ready"
    s.install_now()
    assert s.versions() == ("two", "two")
