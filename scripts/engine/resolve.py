"""DaVinci Resolve: import a Distaph timeline into the open project.

Two ways in, both using Resolve's own scripting API:

- From Distaph ("Open in Resolve"): scripts/resolve-import connects to
  Resolve from outside, opening it first if needed. Resolve allows this when
  Preferences › System › General › "External scripting using" is set to
  Local.
- From inside Resolve: Workspace › Scripts › Import from Distaph imports
  the timeline Distaph exported last. This works whatever that preference
  says. Distaph installs the menu item when it exports.

Standard library only: the menu item runs on Resolve's own Python, which
may be older than Distaph's.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

API = "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting"
LIB = "/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Libraries/Fusion/fusionscript.so"
USER_SCRIPTS = Path.home() / "Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts"
MENU_SCRIPT = USER_SCRIPTS / "Utility" / "Import from Distaph.py"
LAST = Path.home() / ".config/distaph/last-timeline.json"


class ResolveError(Exception):
    pass


def installed() -> bool:
    return Path(LIB).exists()


def remember_last(path: str, title: str) -> None:
    LAST.parent.mkdir(parents=True, exist_ok=True)
    LAST.write_text(json.dumps({"path": path, "title": title}))


def install_menu_script(app_root: Path) -> Path | None:
    """Put "Import from Distaph" in Resolve's Workspace › Scripts menu
    (Resolve lists it after its next start). Kept pointing at this install."""
    if not installed():
        return None
    MENU_SCRIPT.parent.mkdir(parents=True, exist_ok=True)
    MENU_SCRIPT.write_text(
        "# Installed by Distaph: imports the timeline Distaph exported last\n"
        "# into the open project. Safe to delete; Distaph puts it back when\n"
        "# it next exports a video.\n"
        "import sys\n"
        f"sys.path.insert(0, {str(app_root / 'scripts')!r})\n"
        "from engine.resolve import import_last\n"
        "try:\n"
        "    resolve\n"
        "except NameError:\n"
        "    resolve = None\n"
        "import_last(resolve)\n")
    return MENU_SCRIPT


def connect():
    """The running Resolve, or None if it isn't running or won't accept
    outside scripts."""
    os.environ.setdefault("RESOLVE_SCRIPT_API", API)
    os.environ.setdefault("RESOLVE_SCRIPT_LIB", LIB)
    modules = API + "/Modules"
    if modules not in sys.path:
        sys.path.append(modules)
    import DaVinciResolveScript as dvr
    return dvr.scriptapp("Resolve")


def import_timeline(resolve, path: str, title: str) -> str:
    """Import into the current project as a new timeline and show it on the
    Edit page. Returns the timeline's name."""
    if not Path(path).exists():
        raise ResolveError(f"the timeline file is gone: {path}")
    project = resolve.GetProjectManager().GetCurrentProject()
    if not project:
        raise ResolveError("open a project in Resolve first")
    taken = {project.GetTimelineByIndex(i).GetName()
             for i in range(1, project.GetTimelineCount() + 1)}
    name, n = title, 2
    while name in taken:
        name, n = f"{title} ({n})", n + 1
    timeline = project.GetMediaPool().ImportTimelineFromFile(
        path, {"timelineName": name, "importSourceClips": True})
    if not timeline:
        raise ResolveError("Resolve couldn't import the timeline. Are its clips' "
                           "drives connected? (File › Import › Timeline shows why.)")
    project.SetCurrentTimeline(timeline)
    resolve.OpenPage("edit")
    return f"“{name}” in the project “{project.GetName()}”"


def import_last(resolve=None) -> None:
    """For the menu item inside Resolve."""
    try:
        resolve = resolve or connect()
        if not resolve:
            raise ResolveError("couldn't reach Resolve")
        if not LAST.exists():
            raise ResolveError("Distaph hasn't exported a video yet")
        last = json.loads(LAST.read_text())
        print("Distaph: imported " + import_timeline(resolve, last["path"], last["title"]))
    except ResolveError as e:
        print(f"Distaph: {e}")


def open_and_connect(wait_s: float, say=print):
    """Connect, opening Resolve first if it isn't running."""
    resolve = connect()
    if resolve:
        return resolve
    say("Opening DaVinci Resolve…")
    subprocess.run(["open", "-a", "DaVinci Resolve"], capture_output=True)
    deadline = time.time() + wait_s
    while time.time() < deadline:
        time.sleep(3)
        resolve = connect()
        if resolve and resolve.GetProjectManager():
            return resolve
    return None
