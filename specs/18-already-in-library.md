# 18 — Dropped footage that's already in the library

Status: approved and built 2026-12-22. Not yet tried with a real drag from Photos.

## Why

Dropping footage that is already in the library (dragging the same video from
Photos twice, or a card you already imported) copies it again. The scan then
recognises the copy by its fingerprint and the Inbox asks you to pick which
identical file to keep. You end up with an extra file on disk and a cleanup
task you didn't need.

The check can happen before anything is copied: by the time the question
window opens, Photos videos have already been received and Finder files are
on disk, so Distaph can check each one first.

## What changes

### 1. Every dropped video is checked before the question window

When working out what a drop means, Distaph fingerprints each video that
would be imported or watched. This is the same quick check the scan uses:
the file's size plus three short samples, about 3 MB read per file. It then
looks the fingerprint up in the library.

While this runs, the card in the middle of the window says "Checking for
footage already in your library…", with a count once there are more than a
few files. A large folder on a slow drive can take a little while, so the
card has **Cancel**, as it does while receiving from Photos.

### 2. Videos already in the library are left out

- The question window says so per group: "12 clips, 2 already in your
  library". The counts and total size it shows for copying are for the new
  clips only.
- Those videos are not copied. Videos from Photos that turn out to be already
  in the library are thrown away from the hidden receiving folder, as they
  are when you cancel.
- **Watch the folder** is not affected: watching copies nothing, and the scan
  already records a second location for footage it knows.
- If **every** dropped video is already in the library, there's no
  question to answer. Instead a short message says "Already in your library",
  lists the clips by name, and offers **Show** (selects them in the clip list)
  and **OK**.

### 3. Footage you deleted earlier

If a dropped video matches a clip you deleted from the library, it isn't
silently skipped. The window lists it separately: "1 clip you deleted
earlier", unticked by default, with a box to **import it again**. Importing
it again brings the clip back with its earlier projects and notes, instead of
starting over.

If a video matches a clip that was deleted as one of a duplicate pair, it
counts as already in the library: the copy you kept is the one that's
listed.

## What it can't catch

A video changed between the two drags (trimmed or edited in Photos, or
re-exported at another size) has different bytes, so its fingerprint doesn't
match. It's copied in as a new clip, and the "Looking for duplicates" step
during processing suggests it as a possible duplicate, as today.

## Engine changes

- `sources.drop` (`imports.plan_drop`) fingerprints each video and adds, per
  group: `known` (videos matching a clip in the library: path, clip id, clip
  name) and `deleted` (matching a deleted clip). `videos` and `bytes` count
  only the new ones.
- `sources.take_drop` takes an optional list of deleted clips to bring back.
  The import step leaves out every video whose fingerprint matches a clip
  that isn't on that list, so a plan that went stale while the window was
  open can't cause a second copy.
- Bringing a deleted clip back clears its "deleted" mark and links the new
  file to it.
- `sources.drop` reports progress while fingerprinting, so the card can
  count.

## Not changing

- Files already inside a watched folder are still scanned with no question.
- Nothing already on disk is moved or deleted. Only the app's own received
  Photos copies are thrown away.
- The Inbox's identical-copies check stays, for copies made outside Distaph.
