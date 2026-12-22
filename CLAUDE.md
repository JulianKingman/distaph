# Distaph: notes for working in this repository

## Changelog

`CHANGELOG.md` lists what changed, for the person using the app. Keep it up
to date as part of the work, not as a separate chore afterwards.

**When to add an entry.** In the same commit as any change someone would
notice when using Distaph: a new feature, a change in how something works or
reads, a fix to something that was broken, something taken away. Skip
changes nobody would notice: refactors, tests, specs on their own, build
scripts, comments.

**Where.** At the top, under today's date (`## YYYY-MM-DD`, the day it lands
on `main`). If today's section already exists, add to it. Inside a day, use
only the headings that have entries, in this order: `### Added`,
`### Changed`, `### Fixed`, `### Removed`.

**How to write an entry.**
- One bullet per change, written for someone using the app, not someone
  reading the code. Say what they'll see or can now do, and where in the app
  ("in Settings › Footage sources"), not which file, command or function
  changed.
- Plain words, no jargon. For a fix, say what went wrong before, briefly.
- No personal details or the user's own projects, footage or names as
  examples. Keep it generic: the repository is public.
- Several commits that make up one feature are one entry. Refine an existing
  entry from the same day instead of adding a second one.
- If a spec in `specs/` covers the change, entries don't need to repeat it.

**Before you commit,** check the diff of `CHANGELOG.md` reads well next to
the entries around it.
