# 16 — Dropping footage: watch the folder, or import a copy

Status: approved and built 2026-12-19. Not yet tried with a real drag from Photos.

## Why

Dropping footage on the window does one thing today: anything outside the
watched folders makes **its folder** a new watched folder, without asking.
That's surprising for a single file, and it breaks for Photos:

- Photos doesn't hand over a file. It offers to write one out when asked.
  Distaph asks only for a file location, so Photos writes a **still image**
  of each video instead and says "Videos Exported as Images". Nothing useful
  arrives.
- Even if a video did arrive, the folder Photos writes it to is a temporary
  one. Watching that folder would be wrong.

## What changes

### 1. Distaph asks for the video itself

The drop accepts video content as well as file locations. When the dragged
item is a real file on disk (Finder, a drive), Distaph uses its location as
today. When it isn't (Photos, and other apps that write the file out only when
asked), Distaph asks for the **video**, not an image, so Photos writes the
original movie file. Distaph copies it out of the temporary spot straight away,
because the system deletes that spot once the drop is done.

While the app is exporting (Photos can take a minute or more for a long
video), a card in the middle of the window says so: "Waiting for Photos to
export 3 videos…", which one it's on, a progress bar (an exact one when
Photos reports how far along it is), then "Saving a copy to the imports
folder…". Its **Cancel** button stops the export and throws away whatever
already arrived.

### 2. Files already in a watched folder: no question

Scanned where they are, as today.

### 3. Anything else: a short sheet asks what to do

"3 clips aren't in a watched folder." Then, per group:

- **Watch the folder.** The folder they're in becomes a watched folder and
  is scanned, as today. Footage stays where it is. Offered only for real
  files on disk.
- **Import a copy.** Distaph copies them into the imports folder (below) and
  scans them there. The originals aren't touched.
- **Cancel.**

Videos from Photos (or any app that only writes a copy) can only be
imported, so for them the sheet shows **Import** and **Cancel** only. If a
drop mixes both kinds, the sheet shows the two groups separately.

The sheet lists the folders that would be watched and how many files would
be copied, with their total size, before anything happens.

### 4. The imports folder

Imported copies need a home, and it can't be the library: the library is a
git repository of judgments and never holds footage (spec 08).

- A new row in Settings › Footage sources: **Imports folder**. Until you pick
  one, it is a `Distaph Imports` folder inside the **first watched folder**,
  so imports land on the same drive as the rest of your footage. Created the
  first time something is imported.
- Imported clips are ordinary clips: processed, searched and filed like any
  other. If the imports folder you pick is outside every watched folder, it
  becomes a watched folder automatically.
- Copies are sorted into a folder per day of import
  (`Distaph Imports/2026-12-19/IMG_2041.MOV`) and keep the original file name.
  A name that's taken gets " 2" added, never overwritten.
- If the folder sits on a drive that isn't connected, the sheet says so
  and Import is turned off.

### 5. Dates and duplicates

- A clip's date comes from the date recorded inside the video, which a copy
  keeps, not from the copy's file date.
- If the same video is already in the library (for example because the
  Photos library folder is also watched), the existing "Looking for
  duplicates" step marks it as a duplicate. Deciding what to keep stays
  with you, as today.

## Engine changes

- `sources.drop` only reports what a drop means and changes nothing: paths
  already inside a watched folder, groups of dropped files per folder outside
  them (how many videos, how big, whether the folder can be watched; folders
  in the system's temporary area can't), items that aren't video, and where
  imports would go.
- `sources.take_drop` carries out the answer: adds the folders to watch, and
  starts one job that imports (a new first step of `scripts/process`,
  `import`, run by `scripts/import-files`) and then scans.
- `imports.folder`, `imports.set` (the `[imports] path` setting in
  `distaph.toml`; unset means `Distaph Imports` inside the first watched
  folder), `imports.incoming` (a hidden `.incoming` folder inside the imports
  folder, where the app writes videos an app hands over) and
  `imports.discard` (throws those away when the user skips or cancels).
- Copies are written under a hidden name and renamed when complete, so a scan
  never picks up half a file.

## How the app tells files from app copies

Each dragged item lists what it can provide. Items that mention Photos or a
"promised" file are treated as app copies, and Distaph asks them for the
movie. Everything else with a file location is a file on disk. The app logs
what each dragged item offers (Console, subsystem "Distaph", category
"drop"), so this can be checked against a real Photos drag.

## Not changing

- Every drop of footage outside the watched folders asks first; nothing is
  added silently any more.

- Nothing is ever moved or deleted from where it came from.
- Finder drops of folders or files that are already watched work as today,
  with no sheet.
- Processing still only runs when you press Process.

## Build order

1. App: log what a Photos drag offers; ask for video content when there's no
   real file; copy it out of the temporary spot.
2. Engine: `sources.drop` plan without side effects, `sources.watch`,
   `sources.import`, `imports.path`; tests.
3. App: the sheet, and the Imports folder setting.
4. Update the installed copy in /Applications/Distaph and rebuild.
