# 12 — Narratives and stories

Status: approved 2026-12-19. Steps 1–2 built (see Build order).

## Three layers

| Layer | What it is | Shape |
|---|---|---|
| **Narrative** | A meaning running through events. "Building the charango", which later comes to mean something about mistakes and patience. No beginning, middle or end; it keeps growing. | A statement of what it means, plus the moments that are evidence for it. Unordered. |
| **Story** | A telling built from one or more narratives. | Ordered beats, each linked to the one before, with gaps where footage is missing. |
| **Video** | One specific cut of a story (or, as today, made straight from a prompt). | Exact moments with exact times, exported to Resolve. |

This follows how documentaries are made: footage gathered by theme (the
narrative), a paper edit laid out in text (the story), then the cut (the
video).

A **moment** is the same thing everywhere: something said (`seg_…`), the
picture around a described frame (`kf_…`), or a stretch of a clip
(`clip_…@12.5-20`), checked against the library as videos check them today
(`videos.normalize`). Made-up IDs and times outside the clip are refused.

A moment can sit in any number of narratives, across projects: a key thing
said can run through several of them.

Videos made straight from a prompt keep working. Narratives and stories are
optional.

## 1. Where everything is kept

In the library's SQLite database. No markdown files: the `vault/narratives/`
plan in `03-roadmap.md`, `04-summaries.md` and `06-skill.md` is dropped, and
those specs get updated to say so.

```sql
CREATE TABLE IF NOT EXISTS narrative (
    id            TEXT PRIMARY KEY,   -- narr_<n>
    title         TEXT NOT NULL,
    meaning       TEXT,               -- what it means, as of now
    status        TEXT NOT NULL DEFAULT 'kept', -- 'suggested' | 'kept' | 'dismissed'
    reason        TEXT,               -- for a suggestion: why the assistant sees it
    suggested_by  TEXT,               -- model or assistant name; empty when you made it
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

-- The moments that are evidence for a narrative. Unordered: shown in
-- filming order.
CREATE TABLE IF NOT EXISTS narrative_moment (
    narrative_id  TEXT NOT NULL REFERENCES narrative(id) ON DELETE CASCADE,
    n             INTEGER NOT NULL,   -- row number within the narrative
    segment_id    TEXT REFERENCES segment(id),
    clip_id       TEXT REFERENCES clip(id),
    t_in          REAL,
    t_out         REAL,
    role          TEXT NOT NULL DEFAULT 'event', -- 'event' | 'turn' | 'reflection'
    note          TEXT,               -- why it belongs
    PRIMARY KEY (narrative_id, n),
    CHECK ((segment_id IS NOT NULL AND clip_id IS NULL)
        OR (segment_id IS NULL AND clip_id IS NOT NULL AND t_out > t_in))
);

CREATE TABLE IF NOT EXISTS story (
    id            TEXT PRIMARY KEY,   -- story_<n>
    title         TEXT NOT NULL,
    description   TEXT,               -- what it's about; yours, never generated
    summary       TEXT,               -- generated: the arc so far (section 7)
    summary_input_hash TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS story_narrative (
    story_id      TEXT NOT NULL REFERENCES story(id) ON DELETE CASCADE,
    narrative_id  TEXT NOT NULL REFERENCES narrative(id) ON DELETE CASCADE,
    PRIMARY KEY (story_id, narrative_id)
);

CREATE TABLE IF NOT EXISTS beat (
    id            TEXT PRIMARY KEY,   -- beat_<n>, stable when beats are reordered
    story_id      TEXT NOT NULL REFERENCES story(id) ON DELETE CASCADE,
    idx           INTEGER NOT NULL,   -- order within the story
    text          TEXT NOT NULL,
    kind          TEXT NOT NULL DEFAULT 'event', -- 'event' | 'reflection' | 'recap'
    connection    TEXT,               -- how it follows from the beat before (section 3)
    connection_ok INTEGER NOT NULL DEFAULT 0, -- you accepted a plain "and then"
    to_record     TEXT,               -- what's missing and should be recorded
    to_record_kind TEXT,              -- 'footage' | 'voiceover'
    UNIQUE(story_id, idx)
);

-- Same moment rule as video_item.
CREATE TABLE IF NOT EXISTS beat_moment (
    beat_id       TEXT NOT NULL REFERENCES beat(id) ON DELETE CASCADE,
    idx           INTEGER NOT NULL,
    segment_id    TEXT REFERENCES segment(id),
    clip_id       TEXT REFERENCES clip(id),
    t_in          REAL,
    t_out         REAL,
    note          TEXT,
    PRIMARY KEY (beat_id, idx),
    CHECK ((segment_id IS NOT NULL AND clip_id IS NULL)
        OR (segment_id IS NULL AND clip_id IS NOT NULL AND t_out > t_in))
);

CREATE TABLE IF NOT EXISTS editorial_notes (
    id            INTEGER PRIMARY KEY CHECK (id = 1),  -- one set of notes
    text          TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
```

New columns, so a video remembers where it came from: `video.story_id` and
`video_item.beat_id` (both may be empty).

Every kind of data is treated the same: all new tables, suggested narratives
included, join the list written out to `facts/` and committed to git
(`EXPORT_TABLES` in `scripts/common.py`), and the list undo watches
(`TABLES` in `scripts/engine/undo.py`), so ⌘Z works from day one. Project
suggestions (the `proposal` table), which are left out today, are added to
the backup too. The one exception is the search index (`embedding`): it's
large, grows quickly, and rebuilds from the backed-up text in minutes.

## 2. Narratives

**Made two ways:**
- **By you:** New Narrative, write what it means, add moments to it from the
  Library player, search results, a story's beats, or a video's cards ("Add
  to Narrative").
- **Found by AI** (section 5): suggested narratives appear in the Inbox, each
  with its meaning, the reason it was suggested and its evidence. Keep it,
  edit it, or dismiss it. Kept, it's yours like any other. Dismissed, it's
  remembered, so the same thing isn't suggested again.

**A narrative's page:** title, what it means, then its moments in filming
order, across projects. Each moment shows its role:
- **event**: something that happened ("glued the neck on").
- **turn**: where the meaning shifts ("the neck cracks; three weeks of work
  gone"). Turns are what make a series of events mean something.
- **reflection**: you saying what it meant ("I think I was rushing because…").

Below that, the stories that use it.

**The meaning can change** as new footage comes in. When you keep a new turn,
the page offers to revisit the meaning; an assistant can suggest new wording
but asks before changing it. Earlier wording is in git history.

## 3. Stories

A story's page: title, description, the narratives it draws on, then the
beats in order as cards.

**A beat card** shows its text, its moments as small thumbnails, and two
checks:
- **Said / seen:** whether the beat has something said, something seen, or
  both. All talk and nothing to show is flagged, as a gap is, because it's
  much easier to fix before the timeline than in Resolve.
- **Gap:** no moments yet. The "to record" note says what's missing, and
  whether it's **footage** to film or a **voiceover** line to record (with
  the line written out).

**Connections between beats.** Between each pair of cards is the connection:
a short line saying how the next beat follows ("but the glue doesn't hold",
"so I start again, slower"). Good connections are cause or a turn ("but",
"so"), not just sequence ("and then"). A missing connection, or one that is
only "and then", is highlighted the same way a gap is. Claude can propose the
wording; you can accept a plain "and then" when that's what you want, and the
highlight goes away.

It's cheap (one text field and a highlight). If the highlights get noisy,
they can be switched off in Settings.

**Editing:** add, edit, delete and drag beats; drag moments between beats;
add moments by searching inside a beat, from the Library player (Mark
Start / Mark End gets **Add to Story** next to **Add to Video**), or from a
narrative's moments.

**Stories list:** each story with beats, gaps, missing connections, and the
videos made from it.

**To Record:** one list across every story of what's missing: footage to film
and voiceover lines to record, grouped by story. When the recording comes in
as a new clip, attach it to the beat from the list.

## 4. Making a video from a story

A **Make Video** button on the story page:
1. Pick the beats (default: the beats not in any video yet, up to the first
   gap).
2. Order: **as the beats are ordered** (default) or **in filming order within
   each beat**.
3. **Recap** (for Part 2 and later): add a recap beat at the start, built for
   this video: Claude picks the moments from earlier parts that the chosen
   beats depend on, and can write a voiceover line to go with them. You can
   edit it before making the video.
4. Name it (default "<story title>, Part <n>").

Gaps and missing connections in the chosen beats are listed first and
skipped if you go ahead. The video gets a copy of the moments, each
remembering its beat; after that it's edited on its own. Later story edits
don't rewrite videos already made. The video page links back to its story.

**Endings:** when the last chosen beat isn't the story's last, Make Video
points out whether the ending leaves something open to pull toward the next
part, as a suggestion, not a rule.

**Chapters:** each beat becomes a chapter. Open in Resolve adds a chapter
marker at each beat's start, and the video page has **Copy Chapters**, a list
of times and beat titles ready to paste into a YouTube description. Whether
Resolve reads chapter markers from FCPXML is checked first the way the
original timeline format was: make one by hand in Resolve, export it, and
copy Resolve's own shape.

## 5. The narrative and story skill

How Claude finds narratives and shapes stories. Written down once, checked
into the repo, and used by both the Claude panel in the app and any assistant
through the MCP server (as MCP prompts: ready-made instructions the server
offers, alongside its tools).

**Prior art.** Nobody has built this for a personal footage archive. What
exists, and what we borrow:
- Transcript tools (Sonix, Cutsio) detect themes across many interviews.
  Borrowed: work across the whole library, not one shoot.
- Research on extracting narratives from conversation (podcast transcripts,
  online discussion) gets the model to state candidate narratives piece by
  piece, then groups similar ones into larger ones. Borrowed: the two-step
  method below.
- Practitioners find a bare "what are the themes?" prompt gives vague
  answers, and do better by giving the model real quotes as examples.
  Borrowed: every suggestion must come with evidence IDs, and your kept
  narratives are the examples for the next search.
- Story-structure skills for documentaries and fiction exist (three acts,
  emotion curves, scene arrangement). They plan; they don't work from real
  footage. Borrowed: the shapes, as guidance only.

**Finding narratives:**
1. For each clip, the meanings it could carry, stated in a line each with the
   moments behind them (reusing clip summaries, transcripts and frame
   descriptions; never the footage itself).
2. Group similar meanings across clips and projects, using the search index
   (embeddings, the numbers search uses to compare meanings).
3. For each group, state the narrative, pick the strongest evidence, mark
   turns and reflections, and give the reason.
4. Leave out anything matching a narrative you already have or dismissed;
   suggest new evidence for kept ones instead.

**Shaping a story** (guidance Claude follows, never enforced):
- Connect beats with "but" and "so", not "and then".
- Alternate action and reflection: a sequence of events, then a moment of
  what it means.
- Starting shapes: three acts; the "story spine" ("Once… every day… until one
  day… because of that… until finally…"); kishōtenketsu, a four-part shape
  that turns on a twist rather than a conflict, which often suits personal
  footage better.
- Walter Murch's order of priorities for a cut: emotion first, then story,
  then rhythm.
- Read your editorial notes first; they win over all of the above.

**Running it:** on request (a button on the Narratives page, or asking an
assistant), not as an automatic processing step, because it needs Claude's
judgment. The local model can do step 1 during processing later if it proves
good enough.

## 6. Searching

Already true: moments come from any clip, and search filters by project,
date and clip before ranking. Added:
- Search limited to a narrative or a story.
- Results show which narratives and stories a moment is already in.

## 7. Story summaries

A few sentences on the arc so far, written by the local model from the beats
and the summaries of the clips their moments come from. Remade only when its
inputs change (`summary_input_hash`), the way clip summaries work
(`engine/summaries.py`), in the existing Summaries processing step. A
summary of the whole library stays out of scope.

## 8. Editorial notes

Leave `editorial-notes.md` for the `editorial_notes` table. On first open
after the upgrade, an existing file is read in once and moved to the Trash.
`get_editorial_notes` reads the table; the Editorial Notes page from
`11-mcp-server.md` section 4 edits it.

## 9. Deleting

Narratives and stories are deleted like videos: in the app only, undoable
with ⌘Z. Deleting a narrative leaves the stories that drew on it; deleting a
story leaves the videos made from it, which lose the link.

## 10. Your writing and Claude's

- A story's **description** is yours; Claude never changes it.
- A narrative's **meaning**, once kept, is yours; Claude suggests and asks.
- The story **summary** is generated; nobody edits it.
- **Beats and connections** are shared: Claude adds freely, and asks before
  rewriting or deleting what's there.
- Everything can be undone with ⌘Z.

## 11. The MCP server

| Tool | What it does |
|---|---|
| `list_narratives` | Kept and suggested narratives, with meaning and moment counts |
| `get_narrative` | Meaning and moments (with role, note, what's said or seen) and the stories using it |
| `suggest_narrative` | Adds a suggested narrative with reason and evidence, for you to keep in the Inbox |
| `add_to_narrative` | Adds moments to a kept narrative, with role and note |
| `set_narrative_meaning` | Changes a kept narrative's meaning (ask first) |
| `list_stories` | Stories with summary, beat, gap and missing-connection counts, and their videos |
| `get_story` | Description, summary, narratives, and beats in order with connections, moments, said/seen, to-record notes, and which videos use them |
| `create_story` | A new story from a title, description and narratives |
| `update_story` | Rename it, change which narratives it draws on |
| `add_beats` | Add beats (with moments, connection, to-record note) at the end or after a given beat |
| `update_beat` | Change a beat's text, kind, connection or to-record note, or replace its moments |
| `move_beat` | Move a beat |
| `remove_beat` | Delete a beat (ask first) |
| `make_video_from_story` | Same as Make Video, including recap |
| `get_to_record` | The To Record list |

Prompts: `find_narratives` and `shape_story` (section 5).

`search_footage` gets the narrative and story filters; `get_video` says which
story and beat each moment came from; `get_editorial_notes` reads the table.
No tool deletes a narrative or story.

The read tools ship with the tables. Tools that change things wait for the
server's shared undo (step 2 of `11-mcp-server.md`).

## 12. Build order

1. **Built 2026-12-19:** tables, `scripts/engine/narratives.py`,
   `scripts/engine/stories.py`, `scripts/engine/notes.py`, engine server
   commands with undo, `facts/` backup (now including project suggestions),
   editorial notes moved into the database (with `distaph notes` for the
   in-app Claude), tests.
2. **Built 2026-12-19:** Narratives page (suggested, kept and dismissed;
   meaning; moments in filming order with their roles; "does the meaning
   still hold?" after marking a turn) and Add to Narrative from the
   Library's transcript, pictures and marked stretches, and from video
   cards. Suggestions show in the Inbox with step 6, when they can first
   arrive.
3. Stories page: beats, connections, said/seen, gaps, Add to Story; the To
   Record list.
4. Make Video from a story, with chapters and Copy Chapters (after the Resolve
   chapter-marker check).
5. MCP read tools.
6. The skill: finding narratives (suggestions in the Inbox) and shaping
   stories, in the app's Claude panel and as MCP prompts; recaps and endings
   in Make Video.
7. MCP tools that change things, once shared undo exists.
8. Story summaries; search limited to a narrative or story.
9. Update `03-roadmap.md`, `04-summaries.md`, `06-skill.md`,
   `08-library-and-launcher.md` and `11-mcp-server.md` to match.

Done when: "make a video of the 'building the charango' story, in filming
order within each beat, with a recap" gives a valid timeline in Resolve with
a chapter at each beat.
