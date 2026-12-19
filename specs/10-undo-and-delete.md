# 10 — Undo, deleting footage, and project descriptions

Status: approved 2026-12-18 and built.

## 1. Undo (⌘Z) and Redo (⇧⌘Z)

Every change you make in the app can be undone with ⌘Z, in the order you made
it, as in any Mac app. Edit › Undo names what it will undo ("Undo Filing in
Hex Game").

**What can be undone:**

| You did | Undo does |
|---|---|
| Filed clips in projects (Inbox or Library) | Takes them out of the projects that were *added*, and puts the clips back in the Inbox if they were there before |
| Took a clip out of a project | Puts it back |
| "None of these fit" | Puts the shoot back in the Inbox |
| Set a date | Puts the old date back (or none) |
| "These are different" (duplicates) | Asks about the pair again |
| "Keep every copy" | Asks about the copies again |
| Removed a duplicate, or kept one copy and binned the rest | Takes the files back out of the Trash to where they were, and restores the clip's record and projects |
| Deleted footage (section 2) | Same as above |
| Project renamed, moved, created, deleted, notes changed | The reverse |

**How it works:** each change the engine makes returns, along with its result,
the change that reverses it, worked out from what was there *before* (so
filing a clip that was already in Hex Game doesn't take it out on undo). The
app keeps these in the standard Mac undo list. Undo is itself a change, so
Redo works the same way.

The undo list lasts until you quit. It isn't saved.

**Getting a file back from the Trash:** macOS's `trash` tool says where it put
each file (it may rename it, e.g. "clip 2.mov"). Distaph remembers that and
the file's quick fingerprint; undo checks the file there is the same one and
moves it back. Distaph can't look around inside the Trash (macOS keeps it
private), so it relies on that remembered spot. If the Trash was emptied, or
the drive isn't connected, undo says so and changes nothing.

**How changes are recorded:** the method from sqlite.org's "Automatic
Undo/Redo Using SQLite": temporary triggers on the app's own database
connection write the SQL that puts each changed row back. Only the columns a
command changed are put back, so work a background job did meanwhile is
kept.

## 2. Deleting footage

A **Delete** button (and the ⌫ key) on a clip in the Library, in the clip
panel, and on Inbox cards (for a whole shoot, or one clip).

- It moves the clip's files to the macOS Trash, and asks first: "Move 3 clips
  (2.1 GB) to the Trash? You can undo this, or put them back from the Trash."
- The clip leaves the Library, search, and the Inbox. Its transcript and
  captions are kept in the library, marked as deleted, so undo is instant and
  a re-scan doesn't bring it back as new.
- A clip used in a video can't be deleted. The message names the video.
- The drive must be connected (the files have to actually go to the Trash).
  If it isn't, the message says which drive to plug in.
- If you put a file back from the Trash yourself in Finder, what happens
  doesn't matter (your call): it stays hidden. No "Deleted" view.

This reuses the code that already bins duplicates.

## 3. Project descriptions

The descriptions matter: the "suggest projects" step reads them to decide
where a clip belongs, so empty ones mean worse suggestions.

What there is to go on:

- **Your old project notes** had a line or two each ("Cardboard prototype
  exists.", "Dad's art projects.") that the import dropped; only the
  "also called" names came across. I'll bring those in. No guessing.
- **Your footage** mentions some projects by name: Looking Glass (16 clips),
  Charango (10), Pirate Ship (2), Nightmare Fuel (2). Most projects aren't
  mentioned at all, and only 7 clips are filed so far.

Proposal:

1. Bring in the old notes now (a fix to the import; one-time).
2. I draft a description for the projects that the footage mentions, from
   those transcripts, and show you the drafts before saving any.
3. Later, once more clips are filed: a "Draft description" button on a
   project, which has the local model write one from the summaries of the
   clips in it, for you to edit and save. Never saved without you seeing it.

## 4. Smarter suggestions

Asked for on 2026-12-18: suggestions weren't matching well, and should take
nearby footage into account. What was wrong: the model was given only project
names (most descriptions were empty), was told folder names were strong clues
(in your archive they're storage folders like `0a`), was asked for one to
three projects (so it padded the list with broad areas like Personal and
Crypto), and never looked again once a clip had a suggestion.

Now (engine/suggestions.py):

- **Nearby in time.** Projects that footage filmed within 3 days of a shoot
  is in. Shown in the Inbox at once (with a calendar mark, "2 clips filmed
  within 1 day of this are here"), and told to the model.
- **Mentioned by name.** A project's name, the names it's also called, and
  any word of its name that isn't an ordinary English word (checked against
  the Mac's dictionary), e.g. "charango", "Lucidbox". Shown in the Inbox at
  once and told to the model.
- **Learning from filing.** Each project in the list comes with the titles of
  up to 3 clips already filed in it.
- **Summaries first.** The model reads the clips' summaries (about / said /
  shows), then transcript excerpts and frame descriptions.
- **Fewer, better picks.** Asked for projects that clearly fit, usually one;
  to prefer the most specific project over a broad area; that dormant
  projects rarely get footage.
- **Asked again when the question changes.** A fingerprint of what the model
  was asked is kept per clip. Filing something nearby, a new summary, or a
  changed description makes those shoots wait for the next Process. Examples
  of filed clips are left out of the fingerprint, so one filing doesn't
  re-ask about everything.

Tried on your library (a copy): the photo booth clips went from "Lucid Box,
Personal, Crypto" and "Music, Personal, Misc" to just "Lucid Box"; the
charango clips to just "Charango Restoration".
