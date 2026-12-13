# 09 — Open questions and decisions made while building the app

A running list kept during the build of `09-native-app.md`. **Questions** need
your answer. **Decisions** are calls I made so the build could keep going;
each can be reversed.

## Where the build stands

- **Engine (Python):** done and tested. It covers sources and quick
  fingerprints, the Inbox (shoots, dates, duplicates, identical copies, the
  Trash), projects, videos, jobs with progress, the engine server, the
  upgrade from the old layout, and restoring names. It ran end to end with
  the real local models (Whisper, Qwen) on test footage.
- **App (SwiftUI):** every screen in the spec is written and builds. It
  launches and starts its engine. Every engine answer decodes into the app's
  types, checked against a fresh library and an upgraded copy of yours.
  **Nobody has looked at the screens yet:** this build session couldn't take
  screenshots, so the first real look is yours.
- **Claude inside Distaph:** the chat panel's exact command was tried for real
  on a test library. Claude loaded the skill, searched, put the right moment
  into the video with `distaph video set`, and showed it.
- **Not done:** your real library hasn't been upgraded. The app offers that
  the first time it opens your library, and shows what it will do first.
  Original names come back once the Photos drive is connected (Settings ›
  Library › Original file names). Stories (version 2) and bundling the
  engine into the app are left for later, as planned.

## Questions

1. **B-roll with no speech can't go in a video yet.** A video's moments are
   transcript lines, so silent footage (a shot of the bridge drying, say)
   can't be a card. Should a moment also be able to be "this clip, from 0:12
   to 0:20", picked from the clip's frame descriptions or by hand? I think
   yes; it's the next thing I'd build in the video editor.
2. **Resolve import is one step short of automatic.** "Open in Resolve" writes
   the timeline, opens Resolve and shows the file in Finder; you still do
   File › Import › Timeline. Resolve **Studio** (the paid version) can be
   scripted to import it directly. Do you have Studio? If so I'll make it one
   click.
3. **Where should restored names go?** `restore-names` renames each archive
   file back to its original name *in the archive folder itself* (flat, no
   subfolders; clashes get " (2)"). Would you rather they go back into
   folders, by date for example? Folders by date would also make Inbox
   "shoots" more meaningful for that old footage.
4. **Backup drives.** If you keep the same footage on two drives on purpose,
   the Inbox asks about every file as "identical copies" until you click
   "Keep every copy". Should a source be markable as a backup, so its copies
   are never asked about?
5. **The terminal menu is gone.** The app replaces it. `distaph <command>` still
   runs every script, and `distaph claude` still opens Claude in the library.
   OK to drop the menu for good? (Your `/Applications/Distaph` install is the
   old version and is still running the old menu right now. Nothing here
   touches it.)
6. **A file put back from the Trash stays hidden.** After a duplicate is
   removed, its clip is marked removed. If you drag the file back out of the
   Trash, Distaph sees the same footage again and leaves it hidden. Should
   it come back to the Inbox instead?
7. **Search contacts Hugging Face when it starts.** Loading the search model
   checks online for updates even when the model is already downloaded (a
   warning appears in the log). Should everything run offline once models are
   downloaded? I'd set that by default and only go online for "Download" in
   Settings.
8. **Installing the app.** Right now the build copies `Distaph.app` into the
   checkout folder, signed only for this Mac. Your old install lives at
   `/Applications/Distaph`. Should the new app replace that install (the
   folder with `bin/` and `scripts/`, with the app inside), or stay next to
   this checkout while it's being tried out?

## Decisions made during the build

- **Shoots are folder + day.** Clips with no date group by folder alone.
- **Duplicate check:** lengths within half a second, then five frames
  compared (at 10/30/50/70/90% of the clip). "Look alike" means an average
  difference of 10 or less on a 0–64 scale. These frames are separate from
  the captioned keyframes, so a duplicate check never waits on the vision
  model.
- **Missing footage while processing is "offline", not an error.** A clip
  whose drive isn't connected is skipped and listed. It's processed next
  time the drive is in.
- **"Keep every copy"** is an answer to identical copies, for backups kept
  on purpose. A copy found later is asked about again.
- **Removing copies reads every byte first.** "Keep this one" only works when
  every copy's drive is connected, and refuses anything that isn't truly
  identical.
- **Commits:** the app saves (writes the text files and commits) four
  seconds after the last change, and when it quits. A burst of Inbox clicks
  becomes one commit.
- **Up to three project suggestions per shoot.** The local model may also
  suggest a new project, shown with a "+". The top suggestion is preselected;
  one click files the whole shoot.
- **Upgrading keeps the old catalog** at `db/before-app-<date>.sqlite`, so
  restoring names can happen whenever the drive is connected. The old text
  exports (`facts/`) are removed from the folder but stay in git history.
- **`restore-names` finds its own inputs:** the newest kept catalog and the
  source the upgrade named "Archive".
- **Video moments are transcript lines** (see question 1).
- **Claude's permissions in the app:** it may run `distaph` commands and read
  files in the library, nothing else. It can't edit files, run other
  commands, or touch footage.
- **Claude's first message carries the video's ID, title and prompt.** Every
  chat after that continues the same Claude session until "New Chat".
- **Play-through skips moments whose drive isn't connected**, and says how
  many it skipped.
- **The bundle id changed** to `com.distaph.app`. macOS treats it as a new
  app, so it will ask for permissions again (for example, to reach external
  drives).
- **`DISTAPH_LIBRARY` overrides the saved library** in the app too, the same
  as on the command line. This is how it was tested without touching your
  library.
- **The app built into the checkout is signed for this Mac only** (Xcode signs
  after the copy step, so the copy step signs it itself). Without a
  signature, macOS on Apple Silicon refuses to run it.
- **Deleting a project** only works when it's empty and has nothing inside it.
- **Library sort options:** date filmed, recently added, name.
