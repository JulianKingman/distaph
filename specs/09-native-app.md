# 09 — The native app

Decided 2026-12. Replaces the terminal menu as the way you use Distaph. The
Python scripts stay as the engine; the app is the interface on top of them.

## Why an app now

The terminal menu (`08-library-and-launcher.md`) solved recall: what Distaph
can do and what each command is called. It can't do the things that now
matter most: look at your footage, compare two clips side by side, watch a
clip while deciding its project, and arrange moments into a video. All of
those need a player and a picture.

## How it's built

- **A native Mac app in SwiftUI** (`macos/Distaph/`, growing out of today's
  wrapper). Native mainly because Apple's own player (AVKit) plays ProRes,
  HEVC and everything else the cameras produce with no conversion. A web app
  would need a preview copy of every clip.
- **The Python scripts are the engine.** The app runs `distaph <command>
  --json` and reads the result. Long jobs report progress as JSON lines. The
  app never writes the database or the library files itself: every change
  goes through a script, so the CLI, Claude and the app all agree.
- **Everything built so far stays**: database, `facts/`, ingest, transcribe,
  caption, embed, search, review logic (`scripts/review.py`), cuts and the
  ID validator.
- macOS 26 and up. Signing and distribution are out of scope for now.

## The five areas

### 1. Setup and settings

- **First run:** choose or create a library, add footage sources, put the
  library under git (as today).
- **Settings:** library location, sources.
- **Models:** which local models are installed, their size on disk, and a
  download button with progress for missing ones. Whether Claude Code is
  installed and signed in.

### 2. Getting footage in

**References only.** Distaph never copies, moves or renames footage. It
records where each file is and identifies it by its content, so your folders
and file names stay exactly as you organized them.

**Sources, not a drive.** The app knows about any number of footage
**sources**: folders anywhere. Some are on external drives, some aren't. Each
source shows as available (the folder exists) or offline (its drive isn't
plugged in). Clips from an offline source still appear everywhere, with their
thumbnails, transcripts and captions; they just can't play until the drive is
connected. A source can also be **unreadable**: the folder is there but
lists as empty when the library knows footage is in it (macOS does this,
silently, to a program it hasn't allowed onto a drive). Scanning reports it
and marks nothing missing.

Ways in:

- **Add a source:** choose a folder. Distaph catalogs everything inside it,
  and finds new files there the next time it looks.
- **Drag and drop** a folder or files onto the window: the same thing. A
  dropped folder becomes a source; dropped files are cataloged where they are.
- The same file found twice (two paths, same content) is cataloged once, and
  the second copy is offered as a duplicate.
- **Moved files are found again.** If a file disappears from its path and a
  file with the same content shows up elsewhere in a source, the clip follows
  it. Nothing you decided about the clip is lost.

**Recognizing a file quickly.** A clip's identity is a fingerprint made from
the file's size plus a few sampled chunks (start, middle, end), not a read of
every byte. That takes seconds per file even over USB, instead of hours for a
large collection. The clip ID comes from this fingerprint. Before a duplicate
is moved to the Trash, both files are read in full to confirm they really are
identical byte for byte, or the comparison is shown as "same footage, different
files" when they aren't.

**Your names are clues.** Because files keep their own names and folders,
the folder path and file name feed the project suggestion and the date
suggestion (a folder called `2019 Peru trip` says a lot).

**Processing is manual.** Transcribing, captioning, tagging and indexing for
search run when you press a button. A badge ("12 new clips") reminds you
there's work waiting. While it runs, the app shows progress per stage with a
time estimate, and errors appear as plain messages, not log lines.

### 3. Inbox (deciding things)

The review screen, done properly. Each item is a card:

- **New shoot:** new clips are grouped into **shoots**: clips from the same
  folder captured on the same day. The card shows the shoot's clips as a
  strip of thumbnails, with the **suggested project and the reason**, or
  several projects when it plausibly belongs to more than one. Accept the
  whole shoot in one click, pick another project, or type a new name to create
  a project on the spot. Any clip can be opened, played (with its metadata,
  transcript and keyframe captions) and tagged differently from the rest.
  It opens the same clip panel as the Library, in a window; with its drive
  unplugged it still shows everything but the video.
  Several shoots can be accepted at once.
- **The side of a shoot card** shows what the shoot is, so it can be filed
  without opening anything:
  - **A summary** in three parts, written by the local model in a Process
    step of its own ("Summarizing clips", `scripts/summarize`) from the
    transcript and frame descriptions already in the library, so it never
    needs the drive: **about** (a title of a few words), **said** (one or
    two sentences on what's talked about; `clip.clip_summary`, the clip
    gist `04-summaries.md` planned) and **shows** (one sentence on what's
    seen). A clip is summarized once it's transcribed, and redone when its
    transcript or frame descriptions change (their fingerprint is kept in
    `clip_summary_input_hash`). A clip with no talking shows "No talking"
    and what's seen. A one-clip shoot is titled by what it's about (the
    folder name moves to the line under it); a shoot of several lists each
    clip's title and what's said on one line, up to four, then "and N
    more". The Library grid labels clips by what they're about too, and the
    clip panel shows all three.
  - **A reel**: one row of frames across the whole width of the card, taken
    from the scrub strips, so it costs nothing new. For one clip it's that
    clip's frames start to end; for a shoot of several, an even share of
    frames from each, with a wider gap between clips. Hovering a frame shows
    the time and what's said there; clicking opens the clip there.
  - Summaries take about 5–10 seconds a clip; the first run for an
    archive of 341 clips is roughly 30–60 minutes.
- **Undated clip:** a date picker with suggestions: a date in the folder or
  file name, neighboring clips from the same shoot, a date mentioned in the
  transcript, the file's modified date (shown as a suggestion only, never
  applied silently).
- **Possible duplicate:** pairs are proposed only when the two clips' lengths
  match **and** their frames look alike (compared using the keyframes Distaph
  already extracts), so unrelated clips of similar length aren't paired.
  Identical files found at two paths are always paired. The card shows two
  players side by side, each playable on its own
  or both together, plus a comparison of resolution, codec, length, file size
  and date. **Same** asks which to keep, then moves the other file to the
  **macOS Trash** after a confirmation. **Different** dismisses the pair for
  good.

### 4. Library (seeing your footage)

- A thumbnail grid, filtered by project, date range, untagged or undated.
- **Hover to scrub.** Moving the mouse across any clip thumbnail (Library,
  Inbox, a video's cards) shows frames from across the clip: left edge is the
  start, right edge the end. A video's card scrubs only its own stretch.
  Clicking plays from the point under the mouse. The frames come from a
  strip made with the thumbnails (20 frames of 256×144 side by side, about
  50 KB per clip, in `.distaph/thumbs/<clip>.strip.jpg`, not versioned).
  It's loaded only on hover, so scrubbing never decodes video and works with
  the drive unplugged. Making a strip decodes only stored whole frames
  (keyframes) near each point: about 2–3 seconds of processor time for a
  4K HEVC clip.
- A clip page: player plus transcript. Clicking a line jumps the video there.
- Search across everything. Each result plays from the moment that matched.

### 5. Videos (making things)

- **Projects** are what footage is from or about. They nest like folders
  (Kingman Studios → Mask Projector). A clip belongs to one or more.
- **Video:** one specific edit, such as "Charango overview, Part 1". You write
  a prompt; Claude (or the local model) finds the moments that fit and returns
  their IDs. The video appears as **cards**, one per moment, each showing its
  description, its transcript, or both. Drag to reorder, play the whole thing
  straight through, and **Open in Resolve**.
- **Moment:** one card. Either something said (a transcript line, with its
  times) or a stretch of picture, so footage nobody talks over can be used.
  A picture moment comes from a described frame (the few seconds around it:
  halfway to the frames either side, at most 3 seconds each way, at least 2
  seconds long), or from any stretch marked by hand while watching a clip in
  the Library (Mark Start, Mark End, Add to Video). It's stored as the clip's
  ID and its start and end, checked against the clip's length. The local
  shortlist includes described frames where nobody is talking.
- **Story** (version 2): something you're telling over time. An ordered list
  of **beats**; each beat is a line of text and the moments that cover it, or
  a note saying "nothing yet: record this". A story can pull from any project
  and keeps growing. Videos are made from stories: Part 2 is another video
  from the same story. In version 1, videos are made straight from a prompt.

**Claude inside Distaph.** A chat panel beside the card editor. The app runs
the `claude` command in its structured streaming mode (the way T3 Code does),
in the library folder, with the Distaph skill. It uses your own Claude login;
Distaph holds no API keys. Claude searches with Distaph's commands, and the
cards fill in as it works. The ID rule (`01-architecture.md`, Principle 2)
carries straight over: only validated IDs of real moments reach the editor.

**Local intelligence.** The engine that picks moments is swappable. Finding
everything about a topic is already local (search). A local model makes a
rough shortlist; Claude, when connected, shapes it into a good sequence. Both
return the same list of IDs, so the editor doesn't care which one ran.

## Models

- **Whisper** (OpenAI's speech-to-text model, run locally via MLX) turns speech
  into text.
- **Qwen2.5-VL** (a local vision-and-language model) describes keyframes, and
  also **suggests projects**: it reads the transcript, the frame captions and
  your project list, and names a project with a reason. No third model for
  tagging.
- **The embedder** (bge-small) turns text into numbers for search, as today.
- **Claude Code** is the optional "superpower" switch for tagging and for
  building videos.

## Where your decisions live

Obsidian is no longer required. It was the free interface when there was no
app; the Inbox replaces the review notes, so "syncing the vault" stops being
a step.

**One working copy, written out as text.** Decisions (projects, which clips
are in them, dates you set, duplicate answers, videos) are treated like the
other facts: the database is the working copy and the only thing the app and
scripts edit. On every save they are written out as plain, sorted text files
in the library (alongside `facts/`) and committed to git. Nothing reads
markdown back in during normal use, so there's no two-way translation to keep
in step.

That keeps what the text files were for: the database can be rebuilt from
them, your choices have readable history in git, Claude can read them
directly, and they stay readable without Distaph. Obsidian, the review notes
and `apply-review` are no longer needed.

## Changes to earlier specs

These specs will be updated as each piece is built, not before:

- `08-library-and-launcher.md`: the terminal menu stays as a CLI fallback but
  is no longer the main interface. The single `[media]` drive/intake/archive
  setting becomes a list of sources.
- `07-operations.md` and `scripts/ingest`: ingest no longer moves files from
  intake into a hash-named archive. It catalogs files where they are.
- `02-data-model.md`: clip IDs come from the quick fingerprint, not a full
  SHA-256. Judgments move from markdown-read-back to database-written-out.
  The possible-duplicate rule changes as described under Inbox.
- `02-data-model.md` / the 2026-11-23 duplicates spec: "same" now ends in
  moving the extra file to the Trash after confirmation, instead of only
  hiding it. The clip's record and transcript stay, marked as removed. A copy
  used in a cut is never removed; the app says which and why.
- `01-architecture.md` Principle 1: the judgment layer is markdown-in-git,
  "surfaced through the app" rather than "through Obsidian".
- Review notes and `apply-review` are replaced by Inbox commands that write
  the decision directly.

**Starting fresh.** The existing database, cuts and review notes are not
carried over; the library is rebuilt by cataloging the sources again. Two
things are kept: the **project list** (the files under `vault/projects/`
become the starting projects), and, before the old database is thrown away,
a one-time **rename** of the files in the old hash-named archive back to their
original names, which the old database still records (`source_name`, all 301
clips). The rename needs the footage drive connected and is shown as a
preview before anything changes.

## Version 1, in build order

Each step ends with something usable.

0. **Rename the old archive back** (preview, then apply), then start the new
   library.
1. **Engine:** sources in `distaph.toml`; catalog in place with the quick
   fingerprint; finding moved files; shoots; the new duplicate rule;
   decisions in the database written out as text. Every command the app needs
   returns JSON, and long jobs stream progress.
2. **Setup:** first run, settings, sources, model downloads, Claude status.
3. **Getting footage in:** sources, drag and drop, finding moved files, the
   Process button with progress and the badge.
4. **Inbox:** project suggestions (Qwen), new projects, nested projects,
   dates, duplicates with Trash.
5. **Library:** grid, filters, clip page with transcript, search.
6. **Videos:** prompt to Claude or the local model, card editor, play-through,
   Open in Resolve.

Version 2: stories, and the rest of `03-roadmap.md` v2/v3.

Later: bundle the Python engine inside the app, so installing Distaph doesn't
need a code checkout in `/Applications/Distaph` or `uv`. Only needed once
someone other than the author installs it.

