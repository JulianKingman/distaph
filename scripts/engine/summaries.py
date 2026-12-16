"""Clip summaries for people (specs/09-native-app.md, "the side of a shoot
card"; specs/04-summaries.md, "clip").

Three short texts per clip, written by the local model from what's already in
the library, so making them never needs the footage:
  about  — what the clip is about, as a title of a few words
  said   — what's talked about (clip.clip_summary), empty when nobody talks
  shows  — what's seen, in one short sentence
They're remade only when what they were made from changes: the transcript and
the frame descriptions, recorded as a fingerprint in clip_summary_input_hash.
"""

import hashlib
import re
from collections import defaultdict

MAX_SAID_CHARS = 6000   # a long clip's transcript is sampled: start, middle, end
MAX_SEEN_LINES = 16


def inputs(conn, clip_ids: list[str] | None = None) -> dict[str, dict]:
    """For each clip ready to summarize: its transcript and frame
    descriptions, and the fingerprint of both. A clip is ready once it's
    transcribed (or is a take's second angle, whose sound lives on the
    first) and has something to summarize."""
    where, params = "removed_at IS NULL AND (transcribed_at IS NOT NULL OR is_canonical_audio = 0)", []
    if clip_ids is not None:
        where += f" AND id IN ({','.join('?' * len(clip_ids))})"
        params = list(clip_ids)
    clips = {r["id"]: r["clip_summary_input_hash"] for r in conn.execute(
        f"SELECT id, clip_summary_input_hash FROM clip WHERE {where}", params)}
    said, seen = defaultdict(list), defaultdict(list)
    for r in conn.execute("SELECT clip_id, text FROM segment ORDER BY clip_id, idx"):
        if r["clip_id"] in clips:
            said[r["clip_id"]].append(r["text"].strip())
    for r in conn.execute("SELECT clip_id, caption FROM keyframe ORDER BY clip_id, t"):
        if r["clip_id"] in clips:
            seen[r["clip_id"]].append(r["caption"].strip())
    out = {}
    for cid, stored in clips.items():
        s, v = " ".join(t for t in said[cid] if t), seen[cid]
        if not s and not v:
            continue
        h = hashlib.sha256(("said:" + s + "\nseen:" + "\n".join(v)).encode()).hexdigest()
        out[cid] = {"said": s, "seen": v, "hash": h, "stale": h != stored}
    return out


def stale(conn) -> list[str]:
    return [cid for cid, i in inputs(conn).items() if i["stale"]]


def said_excerpt(text: str) -> str:
    if len(text) <= MAX_SAID_CHARS:
        return text
    third = MAX_SAID_CHARS // 3
    mid = len(text) // 2 - third // 2
    return " … ".join([text[:third], text[mid:mid + third], text[-third:]])


def seen_lines(captions: list[str]) -> list[str]:
    # First sentence of each: whole paragraphs from a long clip swamp the model.
    gist = [re.split(r"(?<=[.!?])\s", c.replace("\n", " "))[0] for c in captions]
    if len(gist) > MAX_SEEN_LINES:
        step = len(gist) / MAX_SEEN_LINES
        gist = [gist[int(i * step)] for i in range(MAX_SEEN_LINES)]
    return gist


PROMPT = """You write short labels for one clip in someone's video archive.

What is SAID in the clip (transcript{excerpt_note}):
{said}

What is SEEN in the clip (descriptions of frames, in order):
{seen}

Answer with JSON only, no other text, in this shape:
{{"about": "...", "said": "...", "shows": "..."}}
- "about": what the clip is about, as a title of at most 8 words. Name the
  topic, not the format: not "a man talking to the camera". No quotes, no
  final period.
- "said": one or two plain sentences on what is talked about. {said_rule}
- "shows": one short sentence on what is seen. {shows_rule}
"""


def prompt(i: dict) -> str:
    excerpt = said_excerpt(i["said"])
    return PROMPT.format(
        excerpt_note=", excerpts" if excerpt != i["said"] else "",
        said=excerpt or "(nobody talks)",
        seen="\n".join(f"- {g}" for g in seen_lines(i["seen"])) or "(not described yet)",
        said_rule='Use "" because nobody talks.' if not i["said"] else "",
        shows_rule='Use "" because the frames are not described yet.' if not i["seen"] else "")


def check(i: dict, answer: dict) -> dict:
    """The model's answer, cleaned, or ValueError when it left something out."""
    got = {k: str(answer.get(k) or "").strip() for k in ("about", "said", "shows")}
    got["about"] = got["about"].strip('"“” ').rstrip(".")
    if not got["about"]:
        raise ValueError(f"the model gave no title: {answer!r}")
    if i["said"] and not got["said"]:
        raise ValueError(f"the model left out what's said: {answer!r}")
    if not i["said"]:
        got["said"] = ""
    if i["seen"] and not got["shows"]:
        raise ValueError(f"the model left out what's shown: {answer!r}")
    if not i["seen"]:
        got["shows"] = ""
    return got


def save(conn, clip_id: str, i: dict, got: dict) -> None:
    conn.execute("UPDATE clip SET clip_about = ?, clip_summary = ?, clip_shows = ?, "
                 "clip_summary_input_hash = ? WHERE id = ?",
                 (got["about"], got["said"] or None, got["shows"] or None, i["hash"], clip_id))
