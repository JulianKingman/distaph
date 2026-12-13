"""Filter-before-rank retrieval; returns IDs, never conjured text
(specs/05-retrieval.md). The embedding model is loaded once per process, so
the app's engine server answers searches without a start-up delay."""

import struct

LEVEL_SQL = {
    "segment": """
        SELECT s.id, s.clip_id, s.t_in, s.t_out, s.text AS echo, c.capture_date,
               c.source_name, e.vec
        FROM segment s
        JOIN embedding e ON e.ref_type='segment' AND e.ref_id = s.id AND e.model = ?
        JOIN clip c ON c.id = s.clip_id""",
    "keyframe": """
        SELECT k.id, k.clip_id, k.t AS t_in, k.caption AS echo, c.capture_date,
               c.source_name, e.vec
        FROM keyframe k
        JOIN embedding e ON e.ref_type='keyframe' AND e.ref_id = k.id AND e.model = ?
        JOIN clip c ON c.id = k.clip_id""",
    "visual_summary": """
        SELECT c.id, c.id AS clip_id, 0.0 AS t_in, c.visual_summary AS echo,
               c.capture_date, c.source_name, e.vec
        FROM clip c
        JOIN embedding e ON e.ref_type='visual_summary' AND e.ref_id = c.id
         AND e.model = ?""",
}

_models: dict = {}


def embedder(cfg) -> tuple[str, str]:
    models = cfg.get("models", {})
    name = models.get("embedder")
    if not name or name == "TBD":
        raise RuntimeError("no search model set ([models].embedder in distaph.toml)")
    return name, models.get("embedder_query_prefix", "")


def encode_query(name: str, text: str) -> list[float]:
    if name not in _models:
        from sentence_transformers import SentenceTransformer  # slow import
        _models[name] = SentenceTransformer(name)
    v = _models[name].encode([text], normalize_embeddings=True, show_progress_bar=False)[0]
    return list(map(float, v))


def search(conn, cfg, query: str, *, level: str = "segment", k: int = 12,
           after: str | None = None, before: str | None = None,
           clips: list[str] | None = None, projects: list[str] | None = None) -> dict:
    if level not in LEVEL_SQL:
        raise ValueError(f"unknown level {level!r}")
    name, prefix = embedder(cfg)
    sql, params = LEVEL_SQL[level], [name]
    where = ["c.removed_at IS NULL"]
    if after:
        where.append("c.capture_date >= ?"); params.append(after)
    if before:
        where.append("c.capture_date <= ?"); params.append(before + "￿")
    if clips:
        where.append(f"c.id IN ({','.join('?' * len(clips))})"); params += clips
    if projects:
        conds = " OR ".join("project = ? OR project LIKE ?" for _ in projects)
        where.append(f"c.id IN (SELECT clip_id FROM clip_project WHERE {conds})")
        for p in projects:
            params += [p, p + "/%"]
    sql += " WHERE " + " AND ".join(where)
    candidates = conn.execute(sql, params).fetchall()
    results = []
    if candidates:
        q = encode_query(name, prefix + query)
        fmt = f"{len(q)}f"
        scored = []
        for row in candidates:
            v = struct.unpack(fmt, row["vec"])
            scored.append((sum(a * b for a, b in zip(q, v)), row))
        scored.sort(key=lambda x: -x[0])
        for score, row in scored[:k]:
            r = {key: row[key] for key in row.keys() if key != "vec"}
            r["score"] = round(score, 4)
            results.append(r)
    return {"level": level, "query": query, "candidates": len(candidates),
            "results": results}
