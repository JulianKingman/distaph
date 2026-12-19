-- Schema for the app era (specs/09-native-app.md). Applied idempotently by
-- scripts/common.py on every DB open.
--
-- A clip is a piece of footage, identified by its content. A file is one place
-- that footage lives; a clip can have several (identical copies) and its
-- files can move. Distaph never copies, moves or renames footage.

CREATE TABLE IF NOT EXISTS clip (
    id            TEXT PRIMARY KEY,   -- clip_<fingerprint prefix>
    fingerprint   TEXT NOT NULL UNIQUE, -- size + sampled chunks (common.fingerprint)
    size_bytes    INTEGER NOT NULL,
    path          TEXT NOT NULL,      -- the file Distaph plays: first present copy
    source_name   TEXT,               -- file name (take-group pairing, display)
    duration_s    REAL,
    fps           REAL,
    start_tc      TEXT,
    capture_date  TEXT,               -- ISO8601; embedded metadata or set by you, never mtime
    capture_date_source TEXT,         -- 'embedded' | 'manual'
    codec         TEXT,
    width         INTEGER,
    height        INTEGER,
    signature     TEXT,               -- frame hashes for duplicate detection (dupes.py)
    clip_about    TEXT,               -- what it's about, a few words (scripts/summarize)
    clip_summary  TEXT,               -- what's said
    clip_shows    TEXT,               -- what's seen
    clip_summary_input_hash TEXT,     -- of the transcript + frame descriptions they came from
    visual_summary TEXT,
    visual_summary_input_hash TEXT,
    take_group    TEXT,
    is_canonical_audio INTEGER NOT NULL DEFAULT 1,
    ingested_at   TEXT NOT NULL,
    transcribed_at TEXT,
    transcribe_gen INTEGER NOT NULL DEFAULT 0,
    suggested_at  TEXT,               -- project suggestion attempted (scripts/suggest)
    suggest_input_hash TEXT,          -- fingerprint of what the suggester was asked (engine/suggestions.py)
    reviewed_at   TEXT,               -- project question answered in the Inbox
    removed_at    TEXT,               -- a duplicate you removed (files in the Trash)
    merged_into   TEXT                -- the clip you kept instead
);

CREATE TABLE IF NOT EXISTS file (
    path          TEXT PRIMARY KEY,
    clip_id       TEXT NOT NULL REFERENCES clip(id),
    size_bytes    INTEGER NOT NULL,
    mtime         REAL NOT NULL DEFAULT 0, -- not exported; 0 after a rebuild = re-check once
    status        TEXT NOT NULL DEFAULT 'present', -- 'present' | 'missing' | 'trashed'
    full_hash     TEXT,               -- sha256 of every byte; only when confirming a delete
    keep_copy     INTEGER NOT NULL DEFAULT 0, -- you chose to keep this copy (e.g. a backup)
    first_seen    TEXT NOT NULL,
    last_seen     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS file_clip ON file(clip_id);

CREATE TABLE IF NOT EXISTS segment (
    id            TEXT PRIMARY KEY,   -- seg_<clip>_r<gen>_<nnnn>
    clip_id       TEXT NOT NULL REFERENCES clip(id),
    gen           INTEGER NOT NULL,
    idx           INTEGER NOT NULL,
    t_in          REAL NOT NULL,
    t_out         REAL NOT NULL,
    text          TEXT NOT NULL,
    words_json    TEXT,
    UNIQUE(clip_id, gen, idx)
);

CREATE TABLE IF NOT EXISTS keyframe (
    id            TEXT PRIMARY KEY,   -- kf_<clip>_<nnnn>
    clip_id       TEXT NOT NULL REFERENCES clip(id),
    t             REAL NOT NULL,
    caption       TEXT NOT NULL,
    model         TEXT NOT NULL,
    UNIQUE(clip_id, t)
);

CREATE TABLE IF NOT EXISTS embedding (
    ref_type      TEXT NOT NULL,      -- 'segment' | 'keyframe' | 'visual_summary'
    ref_id        TEXT NOT NULL,
    model         TEXT NOT NULL,
    vec           BLOB NOT NULL,
    PRIMARY KEY (ref_type, ref_id, model)
);

CREATE TABLE IF NOT EXISTS project (
    slug          TEXT PRIMARY KEY,   -- path-like: kingman-studios/mask-projections
    title         TEXT NOT NULL,
    notes         TEXT,               -- what belongs here; also read by the tagger
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clip_project (
    clip_id       TEXT NOT NULL REFERENCES clip(id),
    project       TEXT NOT NULL REFERENCES project(slug) ON UPDATE CASCADE,
    decided_at    TEXT NOT NULL,
    PRIMARY KEY (clip_id, project)
);

-- Suggestions, not decisions: regenerable, so not exported.
CREATE TABLE IF NOT EXISTS proposal (
    clip_id       TEXT NOT NULL REFERENCES clip(id),
    project       TEXT NOT NULL,      -- an existing slug, or the slug a new project would get
    title         TEXT NOT NULL,      -- display name (the new project's name when is_new)
    is_new        INTEGER NOT NULL DEFAULT 0,
    reason        TEXT NOT NULL,
    model         TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (clip_id, project)
);

CREATE TABLE IF NOT EXISTS dupe_pair (
    a             TEXT NOT NULL REFERENCES clip(id),  -- a < b
    b             TEXT NOT NULL REFERENCES clip(id),
    distance      REAL NOT NULL,      -- mean frame-hash difference, 0 = identical frames
    status        TEXT NOT NULL DEFAULT 'open', -- 'open' | 'same' | 'different'
    kept          TEXT,
    found_at      TEXT NOT NULL,
    decided_at    TEXT,
    PRIMARY KEY (a, b)
);

CREATE TABLE IF NOT EXISTS video (
    id            TEXT PRIMARY KEY,   -- vid_<n>
    title         TEXT NOT NULL,
    prompt        TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

-- A moment is either something said (segment_id) or a stretch of picture
-- (clip_id + t_in/t_out: around a described frame, or picked by hand).
CREATE TABLE IF NOT EXISTS video_item (
    video_id      TEXT NOT NULL REFERENCES video(id) ON DELETE CASCADE,
    idx           INTEGER NOT NULL,
    segment_id    TEXT REFERENCES segment(id),
    clip_id       TEXT REFERENCES clip(id),
    t_in          REAL,
    t_out         REAL,
    note          TEXT,
    PRIMARY KEY (video_id, idx),
    CHECK ((segment_id IS NOT NULL AND clip_id IS NULL)
        OR (segment_id IS NULL AND clip_id IS NOT NULL AND t_out > t_in))
);
