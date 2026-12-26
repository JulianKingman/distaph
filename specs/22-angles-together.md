# 22 — Angles of one take stay together

Status: approved and built 2026-12-25. A screen recording and the camera
filming it share a card too (the open question, decided).

## Why

Some apps record the front and back cameras at once and save two videos. In
the Library they are two unrelated clips, which may not even be next to each
other.

Words, as used here and in the app:

- A **take** is one recording. Its **angles** are the clips filmed at the same
  time by different cameras.
- A **moment** is something else: a line said, or a stretch of picture, inside
  one clip. Videos, narratives and stories are made of moments.

## What exists already

Clips have a `take_group`. It is filled in only when two files are in the same
folder and named `…_A` and `…_B`. Videos from a Photos library have neither:
their names are random and they are spread over many folders. The Library page
doesn't use `take_group` at all.

On a real library of 392 clips, 25 pairs are linked. Another 155 pairs start
in the same second, nearly all with the same length, but aren't linked. In a sample of
10, every pair showed two different pictures, so they weren't copies.

## What changes

### 1. Finding angles

Clips are one take when they were recorded at the same time: the time they
share is at least half of the shorter one. That covers two cameras run by one
app, and a screen recording with the camera filming the person using it. They
end up on a video's timeline together, so they belong together here.

The folder and file name no longer matter. The `_A`/`_B` rule stays, for files
without a recorded time. Clips with only a day, or a date set by hand, are
never linked by time.

A re-saved copy of a video starts within a second of the original and has the
same length (within half a second). So for those the pictures are compared
first, the way duplicates are found now: if they match, it's a possible
duplicate and goes to the Inbox, not a take. Processing does this before
transcribing, so angles that share their sound are transcribed once.

This runs when the app opens, after looking for new footage, and after
looking for duplicates.

### 2. In the Library

A take is **one card with its angles side by side**, under one title and date.
Upright video fits two to a card. Clicking an angle opens that clip, and each
angle can still be moved to the Trash on its own.

- Four or more angles wrap onto more rows, three to a row.
- Sorting places the card by the angle that started first, then by file name.
  Angles are never split up, in any order or by "Show More".
- With a filter on, the card shows if any angle matches, with all its angles.
- The count reads "212 takes, 392 clips".

### 3. On a clip's page

"Other angles" shows the rest of the take as thumbnails; click to switch,
staying at the same instant, also when one started recording later.

### 4. Correcting it

- **Separate From Other Angles** in the right-click menu, when a link is
  wrong. Distaph remembers, and doesn't link that clip again.
- **Link as Angle of the Open Clip**, when you right-click another clip while
  one is open: for ones the rule misses, such as a camera with a wrong clock.

Edit › Undo takes back either.

### 5. In the Inbox

Linked angles are always one group, even from different folders. Today's rule
(same folder, any overlap) stays for the rest.

## What doesn't change

- No file is moved, renamed or changed.
- For new takes, angles that share their sound (same start and length) are
  transcribed once, as with `_A`/`_B` pairs now. A screen recording and a
  camera are both transcribed. Existing transcripts are kept, because videos
  and stories may point at their lines. A line said in an already transcribed
  pair can still come up twice in search.

## Tests

Same time in different folders; one second apart; same time but different
length; a re-saved copy; hand-set dates; three angles; a take at a page
boundary; both sort directions; separate, rescan, still separate; undo.

## Not in this spec

- Adding every angle to a video at once. "Add to Video" still adds the clip
  you're looking at.
