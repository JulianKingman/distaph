# 10 — Undo, deleting footage, and project descriptions

Status: proposed, waiting for your OK.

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

**Getting a file back from the Trash:** Distaph remembers each binned file's
quick fingerprint. On undo it looks in the Trash of the drive the file came
from, finds the file with that fingerprint (macOS may have renamed it, e.g.
"clip 2.mov"), and moves it back. If the Trash was emptied, or the drive isn't
connected, undo says so and changes nothing.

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
- If you later put a file back from the Trash yourself in Finder, it stays
  hidden (same as duplicates today). Undo in Distaph is the way to bring it
  back. *Question: do you want a "Deleted" view to bring clips back after
  quitting, or is that overkill?*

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
