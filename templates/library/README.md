# My Distaph library

This folder is mine, not the app's. It holds everything Distaph knows about my
footage. The footage itself stays where it is, in the folders listed as
sources in `distaph.toml`; Distaph never copies, moves or renames it.

- `distaph.toml` — my footage sources and which local models to use.
- `facts/` — everything Distaph knows and everything I decided, as text:
  clips and where their files are, transcripts, frame descriptions, projects
  and which clips are in them, duplicate answers, videos. Versioned.
- `cuts/` — each video's moments (`*.json`) and its Resolve timeline
  (`*.fcpxml`, rebuilt any time, not versioned).
- `editorial-notes.md` — my taste rules for cuts; Claude reads them.
- `db/` — the working database. Not versioned; rebuild it with
  `distaph import-facts && distaph embed`.

Distaph commits this repository as I work. It never pushes. If I add a
remote, it must be private: this is a record of my life.
