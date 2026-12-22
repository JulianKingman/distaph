# Changelog

What changed in Distaph, newest first, in plain words: what you'll notice
when using it, not how it was built. Distaph has no version numbers yet, so
changes are grouped by the day they landed on `main`. Details live in the
specs (`specs/`) and the git history.

Each change is listed under one of these headings:

- **Added**: something new you can do.
- **Changed**: something that works differently now.
- **Fixed**: something that was broken and now works.
- **Removed**: something that's gone.

## 2026-12-22

### Added
- While Photos exports videos you dropped, a card in the middle of the
  window shows which video it's on, a progress bar, and a Cancel button.
  Before, nothing seemed to happen until the export finished.

## 2026-12-21

### Fixed
- Thumbnails, scrub strips and duplicate checks work for phone clips whose
  sound runs past the last frame of picture. Before, they could come back
  empty.
- Describing frames no longer skips clips shorter than a second.
- The duplicate check names a clip that fails once, not once per pair.

## 2026-12-19

### Added
- Dropping footage from outside the watched folders asks what to do: watch
  the folder it's in (footage stays where it is) or import a copy.
- Videos dragged from Photos can be imported. Copies go into a
  "Distaph Imports" folder inside the first watched folder, or a folder
  you choose in Settings › Footage sources.
- A Processing page in the sidebar: each step of the current run and how
  long it took, the clips it went through, problems grouped by step, what's
  still waiting, which drives are connected, and earlier runs.
- The Narratives page.
- AI assistants (Claude Code, Codex and others) can search your library,
  read transcripts and look at frames, once you turn them on in
  Settings › Assistants. They can't change footage.
- ⌘1–⌘6 open the sidebar sections. Holding ⌘ shows the shortcuts.

### Changed
- Filing uses one project field: type to search projects by name or path,
  create a new one in place, and see suggestions as tags. Return files the
  shoot.
- Dropping footage no longer starts watching a folder without asking.
- The Process button opens the Processing page instead of a pop-up.
- Assistants and the command line work through the open app, so they see
  the same library and don't get in each other's way.

## 2026-12-18

### Added
- Undo and redo for changes made in the app.
- Deleting footage moves it to the Trash.

### Changed
- Smarter project suggestions. A project's notes keep the text you wrote.

## 2026-12-16

### Added
- Clip summaries, and a reel on each shoot card in the Inbox.
- Opening a clip in the Inbox shows its transcript, frame descriptions and
  details.

### Fixed
- A drive that macOS hides from Distaph is reported as unreadable, with a
  suggestion to reconnect it, instead of all its footage being marked
  missing.
- Project suggestions no longer stop when the model names the same project
  twice.

## 2026-12-15

### Added
- Hover over a thumbnail to scrub through frames from across the clip.

### Fixed
- Processing no longer stalls when one step has a very long report.

## 2026-12-14

### Added
- Videos can use moments from silent footage.

### Fixed
- The app shows the upgrade screen when an older library needs upgrading.

## 2026-12-13

### Added
- The native Mac app: Inbox, Library, Videos (with Claude), Projects and
  Settings. Footage is cataloged where it lives and never copied.
- Export a video's timeline to DaVinci Resolve.
- Upgrading a library from before the app, and bringing back original file
  names.

## 2026-11-23

### Added
- A review screen to see and play each clip before deciding about it.

## 2026-11-21

### Added
- First release as an open-source app, kept separate from your library.
- The distaph.com website and logo.
