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

1. **Search checks Hugging Face for updates when it loads** (later). That check
   only looks for newer files of the *same* model. It never finds new models:
   a better Whisper or Qwen is a different model, which someone has to choose.
   The proposal: run offline day to day (faster, works without internet, no
   surprise downloads mid-search), and add "Check for Updates" in Settings
   that does both checks: newer files of your models, and newer models Distaph
   recommends. You said maybe later; the current behaviour stays until then.

## Answered

- **Silent footage in videos:** yes, built. A moment can be a stretch of
  picture: the seconds around a described frame (added from a clip's "What's
  in the picture" list, or by Claude, or by the local shortlist where nobody
  is talking), or any stretch marked by hand while watching a clip
  (Mark Start, Mark End, Add to Video). These cards show what's on screen
  instead of a quote.

- **Resolve:** do both. *Open in Resolve* now imports the timeline straight
  into the open project, opening Resolve first if needed. It needs Resolve's
  Preferences › System › General › "External scripting using" set to Local.
  Distaph also installs **Workspace › Scripts › Import from Distaph** in
  Resolve, which imports the last exported video from inside Resolve
  whatever that setting says. The import step itself hasn't been tried
  against your real Resolve yet: from outside, Resolve refused the
  connection, most likely because that setting is off.
- **Restored names go into folders by date:** `archive/2026/2026-01-24/…`,
  using the day it was filmed in your time zone. Undated files go in
  `archive/Undated/`.
- **Backup drives:** no special setting. Distaph only looks at folders you
  add, so a backup drive you never add is never seen. "Keep every copy"
  covers copies inside your sources.
- **The terminal menu** is gone for good.
- **A file put back from the Trash** stays hidden. No change.
- **The new app replaces `/Applications/Distaph`.**

## Decisions made during the build

- **Shoots are folder + day**, the day counted in the time zone it was
  filmed in. A date stored in UTC uses this Mac's time zone, so 9 pm
  footage isn't filed under the next day. Clips with no date group by
  folder alone.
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
- **Picture moments from a described frame** run from halfway to the frame
  before to halfway to the frame after, at most 3 seconds each way and at
  least 2 seconds in all. Frames are 30 seconds apart in one continuous
  shot, so these are short cutaways; mark a longer stretch by hand.
- **Transcript lines can also be added from a clip** (right-click a line ›
  Add to Video).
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
- **The app is signed with your Apple Development team.** This was your
  uncommitted change in `/Applications/Distaph`, now in the project. The copy
  step signs with the same identity, because Xcode signs after the copy step.
  An unsigned app won't run on Apple Silicon.
- **Deleting a project** only works when it's empty and has nothing inside it.
- **Library sort options:** date filmed, recently added, name.
- **Hover-scrub strips have 20 frames,** and a click on a hovered thumbnail
  plays from that point (you didn't pick; both easy to change). A frame
  is the stored whole frame nearest before its point, so it can be up to a
  second or two off on phone footage; fine for finding a shot.
- **A library that needs upgrading** makes the engine stop on purpose; the
  app now shows the upgrade screen for that instead of "engine stopped".
- **A source that suddenly lists as empty is "unreadable", not "all
  missing".** macOS hides a drive from a program it hasn't allowed in, with
  no error, and a scan read that as all 341 clips gone. Now, if a source
  shows nothing but the library has footage recorded there (or the folder
  still counts subfolders it won't list), scanning says it can't see inside
  and how to allow it, and changes nothing. The cost: emptying a source on
  purpose shows that warning instead of marking clips missing.
- **The project suggester can name a project twice**; repeats are dropped.
- **Clip summaries are their own Process step**, after describing frames,
  rather than part of it: they need only text already in the library, so
  they run with the drive unplugged. Three parts (about, said, shows), from
  one model call per clip. The model starts most "said" lines with "The
  speaker discusses…"; asking it not to didn't help, so it's left as is.
