# 17 — Making processing problems easy to read

Status: approved and built 2026-12-22.

## Why

- The latest run's only problems are two 0.58-second clips whose picture is
  black from start to finish. Describing frames calls that a failure, so the
  clips stay "waiting to be described" and fail again on every run.
- On the Processing page a step with problems shows an orange warning
  triangle next to its summary ("⚠ Describing frames — 2 described"). It
  doesn't say how many clips failed, and the problems themselves sit at the
  bottom of the page, below a "Worked through" list that can be hundreds of
  lines long.
- The Process button now opens the Processing page when clicked, so the
  quick look the old pop-up gave is gone.

## What changes

### Black clips are described as black

When every moment tried in a clip is near-black, describing frames records
one described frame, "The picture is black.", and the clip summary "The
picture is black throughout." The vision model isn't asked (it gives
nonsense on black frames). The clip is then done, not a problem, and a
search for black footage finds it. A clip where only some frames are black
works as today.

### Problems sit with their step

- A step that had problems says so in words, in orange: "Describing frames
  — 2 described · 2 couldn't be described". The triangle stays, with a
  tooltip ("2 problems in this step, listed below").
- The problems are listed right under that step's row, open by default, and
  can be folded.
- The separate Problems section moves above "Worked through" and only holds
  problems that don't belong to a step. "Copy All" moves to the Steps
  heading.
- In "Earlier runs", "3 problem(s)" stays in the line, and the triangle gets
  the same tooltip.

### Hovering the Process button shows a quick look

Clicking does what it does now. Resting the pointer on the button for half
a second shows a small panel under it, which stays open while the pointer is
on the button or the panel:

- **Running:** the current step, its progress bar, "5 of 14", time left and
  the clip it's on.
- **Finished:** "Finished" or "Finished with problems", then the problems,
  up to 5 ("and 3 more").
- **Idle:** what's waiting per step (what the tooltip says today), or
  "Everything is processed."

The panel ends with "Open the Processing page". When the last run had
problems, the button shows a small orange dot until the Processing page is
opened.

## Not changing

How processing works or when it runs; the rest of the Processing page.

## Build order

1. Engine: black clips in `scripts/caption`; a test.
2. App: problems under their step; the hover panel; the dot.
3. Update /Applications/Distaph and rebuild.
