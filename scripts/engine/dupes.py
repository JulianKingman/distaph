"""Possible duplicates (specs/09-native-app.md, Inbox).

A pair is proposed only when the two clips' lengths match AND their frames
look alike. Frame hashes are computed lazily, only for clips that have a
length match, so a library of unrelated clips costs almost nothing.

Identical files (same fingerprint, two paths) aren't pairs: they're one clip
with two copies, handled by `inbox.copies`.
"""

from pathlib import Path

from common import now_iso, playable_path
from engine.media import signature, signature_distance

DURATION_TOL_S = 0.5
MAX_DISTANCE = 10.0  # mean differing bits per 64-bit frame hash


def candidate_pairs(conn) -> list[tuple[dict, dict]]:
    clips = [dict(r) for r in conn.execute(
        "SELECT id, duration_s, take_group, signature FROM clip "
        "WHERE removed_at IS NULL AND duration_s IS NOT NULL ORDER BY duration_s")]
    decided = {(r["a"], r["b"]) for r in conn.execute("SELECT a, b FROM dupe_pair")}
    pairs = []
    for i, a in enumerate(clips):
        for b in clips[i + 1:]:
            if b["duration_s"] - a["duration_s"] > DURATION_TOL_S:
                break
            if a["take_group"] and a["take_group"] == b["take_group"]:
                continue  # two angles of one take share a length by design
            key = tuple(sorted((a["id"], b["id"])))
            if key not in decided:
                pairs.append((a, b))
    return pairs


def ensure_signature(conn, clip: dict) -> str | None:
    if clip["signature"]:
        return clip["signature"]
    path = playable_path(conn, clip["id"])
    if path is None:
        return None  # offline: try again next time
    sig = signature(Path(path), clip["duration_s"])
    conn.execute("UPDATE clip SET signature = ? WHERE id = ?", (sig, clip["id"]))
    clip["signature"] = sig
    return sig


def find(conn, progress=None) -> dict:
    report = {"pairs": [], "checked": 0, "waiting_for_offline": 0, "errors": []}
    pairs = candidate_pairs(conn)
    failed: set[str] = set()  # reported once, not once per pair it's in
    for i, (a, b) in enumerate(pairs):
        if progress:
            progress(i, len(pairs), f"{a['id']} / {b['id']}")
        if a["id"] in failed or b["id"] in failed:
            continue
        sigs = []
        for c in (a, b):
            try:
                sigs.append(ensure_signature(conn, c))
            except RuntimeError as e:
                failed.add(c["id"])
                report["errors"].append({"clip_id": c["id"], "error": str(e)})
        if len(sigs) < 2:
            continue
        sa, sb = sigs
        if sa is None or sb is None:
            report["waiting_for_offline"] += 1
            continue
        report["checked"] += 1
        d = signature_distance(sa, sb)
        if d <= MAX_DISTANCE:
            x, y = sorted((a["id"], b["id"]))
            conn.execute(
                "INSERT OR IGNORE INTO dupe_pair (a, b, distance, found_at) "
                "VALUES (?,?,?,?)", (x, y, round(d, 2), now_iso()))
            report["pairs"].append({"a": x, "b": y, "distance": round(d, 2)})
    return report
