# 13 — One engine: assistants work through the app's engine

Status: approved 2026-12-19.

## Why

On 2026-12-19 Claude filed 314 clips by starting a second copy of the
engine. The changes were saved and committed, but the open app never heard
about them: the Inbox and Library kept showing the old state, and Edit ›
Undo couldn't take them back. The MCP server has the same problem built in:
it opens the database itself (`engine/mcp_server.py`, `Library.open`).

Spec 11 planned to patch around that: the app would watch for outside
database changes, and the server would write undo information into a shared
table for the app to pick up (spec 11, sections 4 and 5). This spec replaces
that plan with a simpler rule.

## The rule

**There is one engine: the one the app starts.** Everything that reads or
changes the library while the app is open goes through it, whether the
request comes from a click in the app or from an assistant.

- The MCP server stops opening the database. It becomes a messenger: it
  passes each tool call to the app's engine as an engine command and passes
  the answer back.
- An assistant's tool call runs the same engine command the app would run
  for the same job (`inbox.assign`, `projects.create`, `videos.add_items`,
  …). Same code, same checks, same error sentences.
- When the app isn't open, there is no engine, so assistants can't use the
  library. Every tool answers: "Distaph isn't open. Open the Distaph app to
  let assistants use your library."
- No background mode for now.

## What follows from it

| Situation | What happens |
|---|---|
| An assistant files clips | The Inbox and Library update straight away, and Edit › Undo says "Undo Filing", as if you'd clicked it yourself |
| An assistant's request fails | It gets the same sentence the app would show you |
| You quit while an assistant's request is running | Same as quitting while one of your own requests is running: the engine finishes what it's doing, saves, and stops. The assistant gets "Distaph was closed" for anything still waiting |
| Two requests at once (you and an assistant) | The engine does them one at a time, in the order they arrive, as it already does for the app |
| You switch libraries in the app | Assistants now see the new library, because it's the engine's library |
| Assistants are switched off in Settings | The engine refuses assistant requests with the existing "switched off" sentence. No data is shared |

## How it works

### 1. The engine takes requests from assistants

Today the app talks to `scripts/engine-server` through its input and
output, one JSON line per request. The engine gains a second way in: a
**local socket**, a connection point that only exists as a file on this
Mac, not on the network.

- Where: `~/.config/distaph/run/<library id>.sock`, next to the file that
  remembers which library the app last opened. The library id is a short
  fingerprint of the library's folder path, so two libraries never share
  one. It isn't inside the library folder because macOS limits a socket's
  path to 104 characters, and library folders can be deeper than that.
  Readable only by you (file permission 0600).
- When: the engine creates it once it's ready and removes it when it stops.
  A socket file left behind by a crash is detected (nothing answers) and
  replaced.
- Same messages as the app: `{"id", "cmd", "args"}` in,
  `{"id", "ok", "result" | "error"}` out. Requests from the socket go
  through the same `dispatch` as the app's, so they can't behave
  differently.
- The engine checks the Assistants switch on each socket request, not on
  the app's own requests.

### 2. The engine tells the app about every change

When a request from an assistant changes something, the engine sends the
app a message over the existing connection:

```
{"event": "changed", "what": "filed 49 clips in underdragon/nightmare-fuel",
 "undo": {"step": "e12", "label": "Filing"}}
```

The app adds the undo step to Edit › Undo and reloads its screens (raises
`revision`), exactly as it does after its own commands. Edit › Undo names
the change the usual way ("Undo Filing"). Nothing marks it as coming from
an assistant (spec 11, rule 3).

Commits stay as they are: the engine already commits a few seconds after
the last change, whoever made it.

### 3. The MCP server becomes a messenger

`scripts/mcp` keeps its tool list and descriptions, so assistants see no
difference. Each tool:

1. Finds the engine's socket for the library the app last opened. If it's not there or nothing answers, it says Distaph isn't open.
2. Sends one engine command and waits for the answer.
3. Shapes the answer for the assistant (dropping app-only details such as
   thumbnail paths), which `engine/mcp_server.py` already does.

The server no longer imports the database code or loads the search model.
It starts faster and holds no memory of its own.

### 4. Read tools move into the engine too

Some read tools work out their answer inside `mcp_server.py` with their own
database queries: transcripts with word timings, frame descriptions,
frames, frame strips, sound levels, and parts of `library_overview` and
`get_clip`. Each becomes an engine command (`clips.transcript`,
`clips.keyframes`, `media.frame`, `media.frame_strip`, `media.sound_levels`,
and fuller answers from `library.stats` and `library.clip`), so the app and
assistants share one version of each. Pictures come back as base64 text in
the answer.

A slow request, such as a long frame strip or a search, holds up other
requests until it's done, including the app's. That's how the engine works
today for the app's own searches. If it becomes noticeable, moving slow
reads to a separate worker is a later change and doesn't alter this design.

### 5. The command line goes through the engine too

`distaph search` and `distaph video` (which the Claude panel inside the app
uses today) send engine commands through the same socket, so their changes
show up in the app and can be undone like any other. When the app isn't
open they say "Distaph isn't open." and stop.

The Assistants switch doesn't apply to them: each request says where it
came from (`"from": "assistant"` or `"from": "command line"`), and only
assistant requests are checked against the switch.

Not changed by this spec, and noted for later: the cut-list tools (`distaph
build`, `distaph validate`) and the maintenance commands (`import-facts`,
`upgrade-library`, `restore-names`, `import-projects`) still open the
database themselves.

### 6. Processing that outlives the app

Processing jobs (`process`, `scan`, model downloads) already run as separate
programs started by the engine, which follows their progress and reloads the
app as each stage finishes. Who asked for the job doesn't matter.

They keep running after you quit, and the reopened app picks them up again.
Because that isn't obvious, quitting while processing runs asks:

> **Processing is still running.**
> It can keep going after Distaph closes, and Distaph will pick it up again
> when you reopen it.
> [Keep Processing] [Stop Processing] [Cancel]

Stop Processing stops the job (the same as the app's Stop button), then
quits.

## What this changes in spec 11

- Section 1, "When it's off" and "How it runs": the server still starts when
  an assistant asks, but every tool depends on the app being open.
- Section 4, the last paragraph (watching for outside database changes):
  dropped. The engine tells the app instead.
- Section 5 (a shared undo table): dropped. Assistant changes are the
  engine's own undo steps.
- Build order step 2 now starts with this spec.

## Build order

1. The engine's socket, the "changed" message, and the app handling it
   (registering undo, reloading), and the quit question (section 6). Tests: a socket client's change reaches
   the app's undo list; the Assistants switch blocks socket requests;
   quitting mid-request answers "Distaph was closed".
2. Move the read work in `mcp_server.py` into engine commands, and make the
   MCP server, `distaph search` and `distaph video` messengers. Tests: every existing MCP test passes against a
   running test engine, and every tool says "Distaph isn't open" without one.
3. Then spec 11's step 2 (filing, videos, editorial notes, processing),
   whose tools are now short: each one calls an engine command.

## Decisions (2026-12-19)

1. Processing keeps running after the app quits, but quitting asks whether
   to stop it (section 6).
2. The command line goes through the engine (section 5).
3. When the app isn't open, assistants are told so. The MCP server doesn't
   open the app.
