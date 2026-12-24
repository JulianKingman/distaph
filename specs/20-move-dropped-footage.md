# 20 — Move dropped footage instead of copying it

Status: approved and built 2026-12-24. Originals on another disk go to the Trash (the open question, decided).

## Why

When footage dropped on the window isn't in a watched folder, Distaph asks,
per folder, whether to watch that folder or import a copy (spec 16). A
copy leaves the original where it was, which doubles the space used. You
often want the footage to live in the imports folder and nowhere else.

## What changes

### 1. A third choice: "Move into the imports folder"

Each folder in the question gets a third choice next to "Watch this folder"
and "Import a copy". The first choice in each list stays the default.

Videos from Photos don't get this choice. Photos only hands over a copy, and
that copy is already moved into place, not copied again. Photos itself is
never changed.

### 2. How a move works

- **Same disk as the imports folder:** the file is renamed into place. This
  is instant and uses no extra space.
- **Another disk:** the file is copied, and the copy is checked against the
  original (same size and same fingerprint, the check Distaph already uses
  to recognise footage). Only then is the original moved to the **Trash**,
  so a mistake can still be undone from there. If the check fails, the copy
  is removed, the original stays, and the video is listed as a problem.
- File dates are kept, as with a copy.
- **A dropped folder:** its videos are moved, keeping their layout inside
  the folder, as a copy does now. Other files (photos, documents) stay where
  they are. A folder left with nothing in it is removed.
- A file that can't be moved, because it's locked or the disk is read-only,
  stays where it is and is listed as a problem. Nothing is half-moved.

### 3. Videos already in the library

They are left out, as with a copy (spec 18). The original is **not** deleted
or moved: it may be the only copy you know about. The summary says how many
were already there, as it does now.

### 4. What you see afterwards

The summary reads "N moved, M already in the library". Problems are listed
per video, as they are for copies.

## Not changing

- Footage dropped from a folder that's already watched isn't asked about.
- Watching a folder never moves anything.
- Nothing is ever deleted without a checked copy in the imports folder.

## Decided

From another disk, the original goes to the Trash rather than being deleted
for good, so a mistake can still be undone. That space stays in use until
the Trash is emptied.

In the question the choice reads "Move into imports", with a line below it
saying what happens.
