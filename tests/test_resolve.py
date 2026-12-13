"""Resolve import, against a stand-in for Resolve's scripting objects."""

import subprocess
import sys

import pytest

from conftest import SCRIPTS

sys.path.insert(0, str(SCRIPTS))
from engine import resolve as rv  # noqa: E402


class Timeline:
    def __init__(self, name): self.name = name
    def GetName(self): return self.name


class Project:
    def __init__(self, names, import_ok=True):
        self.timelines = [Timeline(n) for n in names]
        self.import_ok, self.current, self.imported = import_ok, None, None
    def GetName(self): return "Charango"
    def GetTimelineCount(self): return len(self.timelines)
    def GetTimelineByIndex(self, i): return self.timelines[i - 1]
    def GetMediaPool(self): return self
    def ImportTimelineFromFile(self, path, opts):
        self.imported = (path, opts)
        return Timeline(opts["timelineName"]) if self.import_ok else None
    def SetCurrentTimeline(self, t): self.current = t; return True


class Resolve:
    def __init__(self, project): self.project, self.page = project, None
    def GetProjectManager(self): return self
    def GetCurrentProject(self): return self.project
    def OpenPage(self, p): self.page = p; return True


def test_import_names_new_timeline_and_shows_edit_page(tmp_path):
    f = tmp_path / "cut.fcpxml"
    f.write_text("<fcpxml/>")
    proj = Project(["Overview", "Overview (2)"])
    r = Resolve(proj)
    where = rv.import_timeline(r, str(f), "Overview")
    assert where == "“Overview (3)” in the project “Charango”"
    assert proj.imported == (str(f), {"timelineName": "Overview (3)", "importSourceClips": True})
    assert proj.current.GetName() == "Overview (3)" and r.page == "edit"


def test_import_failures_say_why(tmp_path):
    f = tmp_path / "cut.fcpxml"
    f.write_text("<fcpxml/>")
    with pytest.raises(rv.ResolveError, match="open a project"):
        rv.import_timeline(Resolve(None), str(f), "X")
    with pytest.raises(rv.ResolveError, match="couldn't import"):
        rv.import_timeline(Resolve(Project([], import_ok=False)), str(f), "X")
    with pytest.raises(rv.ResolveError, match="gone"):
        rv.import_timeline(Resolve(Project([])), str(tmp_path / "nope.fcpxml"), "X")


def test_menu_script_imports_last_export(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rv, "LIB", str(tmp_path / "fusionscript.so"))
    (tmp_path / "fusionscript.so").write_text("")
    monkeypatch.setattr(rv, "MENU_SCRIPT", tmp_path / "Scripts/Utility/Import from Distaph.py")
    monkeypatch.setattr(rv, "LAST", tmp_path / "last.json")
    script = rv.install_menu_script(SCRIPTS.parent)
    assert str(SCRIPTS) in script.read_text()
    # Compiles on the Python Resolve might use (no 3.10+ syntax at run time).
    subprocess.run([sys.executable, "-m", "py_compile", str(script)], check=True)

    f = tmp_path / "cut.fcpxml"
    f.write_text("<fcpxml/>")
    rv.remember_last(str(f), "Overview")
    proj = Project([])
    rv.import_last(Resolve(proj))
    assert proj.current.GetName() == "Overview"
    assert "imported “Overview”" in capsys.readouterr().out
