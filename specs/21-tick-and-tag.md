# 21 — The Inbox: tick clips, tag them in one place

Status: approved 2026-12-25; grouping by subject dropped after testing (below).

## Why

- A shoot card shows three thumbnails; the rest are reached by scrolling
  sideways, and nothing says so.
- A shoot is "same folder, same day". Everything dropped on the app lands in
  one imports folder, so unrelated things filmed that day share a card.
- Every card has its own project field and buttons, and files all its clips
  or none, so a wrong group can't be put right.

## What changes

### New footage is a list of clips you tick

```
 Thu, Dec 24
 [✓] Designing a seat            11:14 · 2 clips
     [✓ thumb ] [✓ thumb ]       what's said and shown
 [ ] Models of houses            11:36 · 2 clips
     [  thumb ] [  thumb ]       what's said and shown
─────────────────────────────────────────────────────────────
 2 clips ticked   [ Furniture ✕ ][ Add another…      ]
 🗑                Suggested: + Workshop   [ No Project ] [ File ↩ ]
```

- Every clip is visible: thumbnails wrap onto more rows, never scroll
  sideways. Each has a tick box; clicking the picture still opens the clip.
- A group is only a heading with a tick box for all its clips, and Distaph's
  guess at the project. Tick across groups, or only part of one. The day has
  a tick box too, for everything filmed then.
- **One tagging bar** stays at the bottom of the window: how many clips are
  ticked, the project field, suggestions for the ticked clips, Trash, No
  Project and File. They act on the ticked clips only. With nothing ticked
  they're disabled.
- The first group starts ticked with its top suggestion in the field. After
  File or No Project the next group is ticked and scrolled to, and the cursor
  stays in the field, so Return, Return, Return still works down the list.
  If part of a group was filed, the rest of that group is next.
- The bar's guess is filled in only when every ticked group has the same
  best guess; otherwise each group's is offered as a link.
- Changing ticks updates the guess, but never replaces a project you chose
  yourself, or brings back one you took out.
- Opening the Inbox doesn't put the cursor in the field, so a stray Return
  files nothing.
- Duplicates, identical copies and undated clips keep their own cards.

### A group is one take

Clips from one folder and day whose recordings overlap are a group: a screen
recording and the camera filming the person using it look nothing alike but
are one take. Every other clip is a group of its own. Clips with only a date,
or none, can't be compared, so each stands alone.

**Tried and dropped: joining takes about the same subject.** On a real
library with the answers hidden, averaging the stored search embeddings
scored unrelated takes as 96% alike. Joining takes given the same project
guess looked right on real days, but those mostly hold one project; on
made-up days mixing three, every join put a clip in the wrong group. A wrong
group is worse than two groups, which are one more tick (or the day's box).

**What it costs.** Guesses made per take are right less often than guesses for
a whole day at once (36 of 49 clips against 47, hiding one day's answers at a
time), because that library's days mostly hold one project. Telling the model
what else was filmed that day didn't help (38, and no better on mixed days).

## How it's built

- `engine/inbox.py` `takes()` is used by the Inbox and by `suggest`, which
  now asks about each take instead of the whole day.
- Filing part of a group needs no engine change: `inbox.assign`,
  `inbox.no_project` and `inbox.delete_plan` already take a list of clips.
- `InboxView` holds the ticked clips and the projects for the bar;
  `ShootCard` loses its field and buttons. This replaces "The buttons" in
  spec 15. The list under the project field opens upwards in the bar, and
  only when typing or pressing ↓.
- Tests: overlapping recordings, clips without a time, filing part of a group.

## Not in this spec

- Saving groups you make by hand: filing them is what matters.
