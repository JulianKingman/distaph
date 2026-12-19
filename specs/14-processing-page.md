# 14 — The Processing page

Status: approved and built 2026-12-19.

## Why

Processing shows up today only as the Process button in the toolbar and a
small pop-up under it: the current step, a progress bar, and a list of
problems. There's no room to see which clips went through, how long each
step took, what's still waiting, or how earlier runs went. Processing can
run for hours, so it deserves its own page.

## What changes

**A "Processing" item in the sidebar**, between Projects and Settings. Its
badge is the number of things waiting to be processed (the same number the
Process button shows now). While a run is going, the item shows a small
spinner in place of the badge.

**The Process button stays in the toolbar.** It still starts a run and still
shows the current step and "3/14" while running. Clicking it while a run is
going (or just finished) opens the Processing page instead of the pop-up.
The pop-up goes away.

## The page, top to bottom

1. **Header.** "Processing", "Finished", "Finished with problems",
   "Stopped" or "Nothing running". When the run started and how long it has
   been going. Buttons: **Process** (when idle and something is waiting),
   **Stop** (while running).

2. **Steps.** Every step of the run in order (Finding footage, Making
   thumbnails, Transcribing, Describing frames, Summarizing clips,
   Suggesting projects, Looking for duplicates, Indexing for search):
   - finished steps: a check (or a warning sign), the summary ("12
     transcribed") and how long the step took;
   - the current step: progress bar, "5 of 14", time left, and the clip it's
     working on now;
   - steps not reached yet: greyed, with how many are waiting for them.

   When nothing is running, this list shows what's waiting per step instead
   ("14 need thumbnails, 9 to transcribe…").

3. **Worked through.** The clips the run has gone through, newest first,
   with the step that handled them ("Transcribed IMG_2041.MOV"). Live while
   it runs. Kept to the last few hundred.

4. **Problems.** Every problem from the run, grouped by step, selectable,
   with a **Copy all** button.

5. **Waiting on a drive.** How many clips have work waiting but can't be
   processed because their drive isn't connected, and which drives are
   connected.

6. **Earlier runs.** A list of past runs beside the page: date, how long it
   took, result, and a one-line summary. Selecting one shows its steps, the
   clips it went through and its problems (read-only, read again from its
   log), with a "Back to the current run" link.

## Engine changes

- `scripts/process` adds the time (`"at"`, seconds since 1970) to every
  event it writes, so the page can show how long each step took. Older logs
  don't have it; for those, step times are just left out.
- A new command, `jobs.history`, lists past processing runs (and footage
  scans) from the logs in `.distaph/jobs`, newest first: start time, end
  time if known, result, and the per-step summaries. Built from the same
  reading of the log that `last_run` does now in `engine/library.py`, which
  becomes a shared function both use.
- The app uses the existing `processing.status` command (what the
  assistants' `processing_status` gives) for clips waiting on a drive.

## Not changing

- How processing works, what it does, or when it runs (still only when you
  press Process).
- Model downloads keep showing their progress in Settings, and the Resolve
  import keeps its own notice.

## Build order

1. Engine: timestamps in `scripts/process`, `jobs.history`; tests.
2. App: the sidebar item and page; the Process button opens the page.
3. Update the installed copy in /Applications/Distaph and rebuild.
