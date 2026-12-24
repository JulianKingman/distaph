# 19 — Skip exporting Photos videos that are already in the library

Status: approved and built 2026-12-24. Not yet tried with a real drag from Photos.

## Why

Dragging videos from Photos makes Photos export each one first, downloading
it from iCloud when it's stored there. For long videos that takes minutes.
Distaph only finds out afterwards that a video was already in the library
(spec 18), so the wait was for nothing.

The drag itself tells Distaph almost nothing: for each video, Photos offers
only "a movie" (checked in the log of a real drag). The one other clue is
probably the video's name, which apps usually give with a drag. That isn't
confirmed yet, so the first step records it.

## What changes

### 1. Distaph asks Photos about each dragged video before exporting it

The first time it's needed, macOS asks whether Distaph may read your Photos
library. If you allow it, for each video dragged from Photos, before asking
for the export, Distaph:

1. takes the name the drag gives (for example `IMG_1234`),
2. finds the videos in your Photos library with that original file name,
3. reads each one's exact file size and recording date. This needs no
   download.

Then it asks the engine whether a clip in the library has the **same name**
(allowing for a " 2" Distaph added to avoid a clash), the **exact same
size**, and, when both have one, a **recording date within a few seconds**.

### 2. Matches aren't exported

- A video that matches exactly one clip is not exported. The window lists it
  under "already in your library", as in spec 18, with **Show**.
- Everything else is exported as now, and the fingerprint check after it
  arrives still applies. Nothing is ever copied twice.
- If every dragged video matches, nothing is exported at all and the window
  just says they're already there.

While this runs, the card says "Checking Photos for videos already in your
library…". It's quick, because Photos answers from its own records.

### 3. When Distaph can't tell, it exports

It exports, as today, when:

- the drag gives no name, or the video isn't in your Photos library (it
  came from another app);
- several videos in Photos share that name and Distaph can't tell which one
  was dragged, unless they all match the same clip;
- the video was edited in Photos (trimmed, filtered): Photos would export
  the edited version, which is a different file;
- no clip matches.

### 4. It says so when the check can't run

- **Photos access not allowed:** every video is exported, and the window
  says "Allow Distaph to read your Photos library (System Settings ›
  Privacy & Security › Photos) to skip exporting videos already in your
  library", with a button that opens that page.
- **Sizes can't be read:** reading a video's size without downloading it
  uses a part of Photos that Apple doesn't document. If a macOS update
  changes it, every video is exported and the window says "Couldn't check
  Photos for videos already in your library, so every video was exported."
  It doesn't fall back to matching by name only.

### 5. The log records names

Each dragged item's name goes into the drop log along with what it offers
(Console, subsystem "Distaph", category "drop"), so a real drag confirms the
name is there.

## Engine changes

- `imports.match_photos {items: [{key, name, bytes, recorded}]}` returns, per
  key, the matching clip (`clip_id`, `name`) or nothing. It matches only clips
  that aren't deleted. A clip removed as a duplicate answers with the one
  that was kept, as in spec 18. Deleted clips don't count as a match, so they
  are exported and offered for import again as today.

## App changes

- The Photos library usage description, which macOS shows when asking for
  access.
- Ask for read access only once, and only for a drag that hands over videos
  rather than files. That is how a Photos drag arrives; the drag doesn't say
  which app it came from.
- The matches go into the drop window's "already in your library" list.

## Not changing

- Drags from Finder and drives: no Photos lookup. They're already quick.
- Nothing in Photos is changed. Distaph only reads names, sizes and dates.
