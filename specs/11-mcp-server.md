# 11 — The Distaph MCP server

Status: approved 2026-12-19. Step 1 built (see Build order).

## What it is

A way for any AI assistant on this Mac (Claude Code, Claude Desktop, Codex,
or anything else that speaks MCP, the standard way assistants connect to
outside tools) to read your library, look at your footage, file clips,
and build videos.

It isn't designed for one particular assistant. It is a program on your Mac
that the assistant starts and talks to. Every assistant that supports MCP
works with it the same way.

## Rules it follows

1. **Same engine as the app.** Every tool calls the same engine code the app
   uses (`scripts/engine/…`). The app, the command line and any assistant
   all see and change the same library in the same way.
2. **Everything it can do, the app can do.** No tool is assistant-only.
   Section 4 lists where each one lives in the app and what the app needs
   added.
3. **Its changes are ordinary changes.** Nothing is marked as coming from an
   assistant. They show up in the app straight away, are committed like any
   other change, and ⌘Z in the app undoes them in order alongside your own
   (section 5).
4. **IDs only.** Anything that points at footage (a moment in a video, a
   clip to file) is an ID taken from a tool's answer. A made-up ID is
   refused. This is the existing rule from `01-architecture.md`.
5. **Never touches the footage files.** No moving, renaming, deleting or
   changing footage, and no deciding dates or duplicates. Those stay yours,
   in the Inbox.

## 1. Switching it on

**Settings › Assistants** gets an on/off switch, "Let AI assistants use
this library". It is off until you turn it on.

When it's on:
- Distaph lists the assistants it finds installed (Claude Code, Codex,
  Claude Desktop) with a **Connect** button for each. Connect adds Distaph
  to that assistant's own MCP settings, and **Disconnect** removes it.
- For anything else, it shows the command to paste into that assistant's
  settings, with a Copy button.
- It shows whether an assistant is using the library right now.

When it's off, the server still starts if an assistant asks for it, but
answers every request with "Distaph has assistants switched off. Turn it on
in Distaph › Settings › Assistants." No data is shared.

**Which library:** the one the app last opened. The server re-reads this
each time it starts.

**How it runs:** the assistant launches `scripts/mcp` in the background and
talks to it through the program's input and output, which is MCP's usual
local setup. Nothing listens on the network. It is built with the official
MCP Python SDK (version 2). Connect registers it as `uv run --script
<install>/scripts/mcp`, with uv by its full path: an assistant may start it
with a bare search path (Claude Desktop does), where `python3` is macOS's
old one and `distaph mcp` would fail. `distaph mcp` still works from a
terminal.

## 2. The tools

Grouped by job. Each says which engine code it uses.

### Getting oriented
| Tool | What it gives | Engine |
|---|---|---|
| `library_overview` | Date range, clip and hour counts, projects with clip counts, drives connected or not, what's waiting to be processed, whether processing is running | `library.stats`, `library.pending`, `sources.list`, `jobs.running` |
| `list_projects` | Every project (nested), with its description and clip count | `projects.list` |

### Finding footage
| Tool | What it gives | Engine |
|---|---|---|
| `search_footage` | Lines said, frames seen, or clip summaries that match a query, filtered first by project, date range or clip, then ranked by meaning. Returns IDs with a short excerpt | `engine/search.py` |
| `list_clips` | Clips filtered by project, date range, shoot, source, "in no project" or "in the Inbox", with title, date, length and summary | `library.clips` |

### Looking at a clip
| Tool | What it gives | Engine |
|---|---|---|
| `get_clip` | Everything known: details (date, length, camera, file), summary, projects and suggested projects, what's still waiting to be processed, other angles of the same take, possible duplicates | `library.clip` |
| `get_transcript` | The lines with IDs and times. With `words: true`, word-by-word timings too, for exact start and end points | `segment` table, `words_json` |
| `get_frame_descriptions` | The described frames, with times and IDs | `keyframe` table |
| `get_frame` | A picture of the clip at a given second (an image the assistant can see) | new: ffmpeg, in `engine/media.py` |
| `get_frame_strip` | One picture made of several frames spread across a stretch of a clip, for seeing what happens over time | new, same place |
| `get_sound_levels` | How loud the clip is through time, and where the quiet stretches are, so cuts can land in pauses | new: ffmpeg's silence detection |

Pictures are kept small (about 640 pixels wide) so they don't fill the
assistant's memory.

### Filing clips in projects
| Tool | What it does | Engine |
|---|---|---|
| `suggest_projects` | Adds suggestions for clips, each with a reason. They appear in the Inbox and Library like the local model's suggestions, for you to accept or not | `proposal` table (new engine function) |
| `file_clips` | Files clips in projects straight away | `inbox.assign` |
| `unfile_clip` | Takes a clip out of a project | `inbox.unassign` |
| `create_project` | Makes a new project, with a description | `projects.create` |
| `set_project_description` | Changes a project's description | `projects.set_notes` |

This replaces LAW 2 in `skill/SKILL.md` for projects. Dates and duplicates
stay yours.

### Making videos
| Tool | What it does | Engine |
|---|---|---|
| `list_videos` | Your videos with titles and moment counts | `videos.list` |
| `get_video` | A video's moments in order, each with what's said or seen and its length, plus the total length | `videos.get` |
| `create_video` | A new video from a title and a description of what it's for | `videos.create` |
| `add_moments` / `set_moments` | Add moments, or replace them all. A moment is a line (`seg_…`), a described frame (`kf_…`) or a stretch of a clip (`clip_…@12.5-20`), with an optional note on why it's there. Bad IDs and times outside the clip are refused | `videos.add_items`, `videos.set_items` |
| `update_video` | Rename it or change its description | `videos.update` |
| `open_in_resolve` | Same as the app's Open in Resolve button | `videos.export` |

No tool deletes a video. You do that in the app.

### Editorial notes
Your rules of taste for editing, in `editorial-notes.md` in the library
("Rhythm beats completeness."). Assistants read them before choosing
moments.

| Tool | What it does |
|---|---|
| `get_editorial_notes` | The notes |
| `set_editorial_notes` | Replaces the notes (the assistant should ask you first; the server instructions say so) |

### Processing
| Tool | What it does | Engine |
|---|---|---|
| `processing_status` | How many clips are waiting for each step (thumbnails, transcribing, describing frames, summaries, project suggestions, search index), which drives are offline so their clips can't be done yet, and whether processing is running with its progress | `library.pending`, `jobs.running`, `jobs.read` |
| `start_processing` | Starts processing everything, or only chosen steps (e.g. just transcribing). Only one run at a time, which the engine already enforces | `jobs.start` with `process --stages` |
| `stop_processing` | Stops it | `jobs.stop` |

Processing runs in the background; the assistant checks back with
`processing_status`. Problems come back as plain sentences, as they do in
the app.

### Server instructions
The server sends assistants a short set of rules when they connect: IDs
only, never quote a transcript as proof, read editorial notes before
choosing moments, ask before changing editorial notes, don't touch dates
or duplicates. This takes over the job `skill/SKILL.md` does today, for any
assistant. The skill stays for the Claude panel inside the app until that
panel also uses the server.

## 3. Left out on purpose

- Deleting footage or videos, setting dates, answering duplicates.
- Running SQL directly. The tools cover what's needed; anything missing
  becomes a tool.
- Stories (narratives). Added when version 2 arrives.

## 4. What the app needs added

Most of this already exists in the app. The gaps:

| Server can | App today | To add |
|---|---|---|
| Read and change editorial notes | Nothing | An **Editorial Notes** page (sidebar, under Videos): a plain text editor that saves to `editorial-notes.md`, with undo |
| Process chosen steps only | Process does everything | A menu next to Process: "Process only › Thumbnails / Transcribe / …" |
| See what's waiting, per step | A count badge | Show the per-step breakdown when you click the badge |
| See sound levels | Nothing | A loudness line under the clip player, with quiet stretches shaded |
| Word-by-word timings | Transcript by line | Clicking a word in the transcript jumps the player to it |
| Suggest projects with a reason | Shows local suggestions | Nothing new; assistant suggestions appear the same way, with their reason on hover |
| Everything else (search, clips, frames, filing, projects, videos, Resolve) | Already there | — |

The app also needs to notice changes made while it's open (it polls every
few seconds already; it will also check whether the database changed and
refresh).

## 5. Undo for assistant changes

Today undo works by recording, on the app's own database connection, how to
put each changed row back. The server has its own connection, so its
changes would miss the app's undo list.

The plan is for the server to record the same undo information for each
change it makes, in a small shared table in the library database. The app
picks those up when it refreshes and adds them to its undo list in order.
⌘Z then undoes the last change, whoever made it. Like the app's own undo,
this lasts until you quit the app.

## 6. Build order

1. **Built 2026-12-19.** The server with the read-only tools (orientation,
   finding, looking, videos, editorial notes, processing status), the
   Settings switch, and Connect for Claude Code, Codex and Claude Desktop
   (Desktop was cheap to include). Search is named `search_footage`.
2. Filing, videos, editorial notes, processing, and shared undo.
3. The app additions in section 4.
4. The in-app Claude panel moves to the server.

Tests: each tool against the small test library, using the same stub
models as the existing tests, including that made-up IDs are refused and
that the off switch shares nothing.
