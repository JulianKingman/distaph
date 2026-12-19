"""Projects: what footage is from or about. They nest like folders; the slug
is the path ("kingman-studios/mask-projections") and is how clips refer to
a project. Renaming changes the title only; moving changes the slug, and
clip memberships follow (ON UPDATE CASCADE)."""

import re
import unicodedata
from pathlib import Path

from common import now_iso, transaction


class ProjectError(ValueError):
    pass


def slugify(title: str) -> str:
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    if not s:
        raise ProjectError(f"can't make a project name from {title!r}")
    return s


def slug_for(title: str, parent: str | None) -> str:
    return f"{parent}/{slugify(title)}" if parent else slugify(title)


def list_all(conn) -> list[dict]:
    counts = {r["project"]: r["n"] for r in conn.execute(
        "SELECT cp.project, count(*) AS n FROM clip_project cp "
        "JOIN clip c ON c.id = cp.clip_id WHERE c.removed_at IS NULL "
        "GROUP BY cp.project")}
    out = []
    for r in conn.execute("SELECT slug, title, notes FROM project ORDER BY slug"):
        slug = r["slug"]
        out.append({"slug": slug, "title": r["title"], "notes": r["notes"],
                    "parent": slug.rsplit("/", 1)[0] if "/" in slug else None,
                    "depth": slug.count("/"),
                    "clips": counts.get(slug, 0),
                    "clips_including_children": sum(
                        n for s, n in counts.items()
                        if s == slug or s.startswith(slug + "/"))})
    return out


def create(conn, title: str, parent: str | None = None, notes: str | None = None) -> dict:
    title = title.strip()
    if not title:
        raise ProjectError("a project needs a name")
    if parent and not conn.execute("SELECT 1 FROM project WHERE slug = ?", (parent,)).fetchone():
        raise ProjectError(f"no project {parent!r} to put it in")
    slug = slug_for(title, parent)
    if conn.execute("SELECT 1 FROM project WHERE slug = ?", (slug,)).fetchone():
        raise ProjectError(f"there's already a project called {title!r} here")
    conn.execute("INSERT INTO project (slug, title, notes, created_at) VALUES (?,?,?,?)",
                 (slug, title, notes, now_iso()))
    return {"slug": slug, "title": title}


def ensure(conn, slug: str, title: str) -> None:
    """Create a project (and any missing parents) by slug, if it isn't there."""
    parts = slug.split("/")
    for i in range(1, len(parts) + 1):
        s = "/".join(parts[:i])
        t = title if i == len(parts) else parts[i - 1].replace("-", " ").title()
        conn.execute("INSERT OR IGNORE INTO project (slug, title, created_at) "
                     "VALUES (?,?,?)", (s, t, now_iso()))


def rename(conn, slug: str, title: str) -> None:
    if not title.strip():
        raise ProjectError("a project needs a name")
    if conn.execute("UPDATE project SET title = ? WHERE slug = ?",
                    (title.strip(), slug)).rowcount == 0:
        raise ProjectError(f"no project {slug!r}")


def set_notes(conn, slug: str, notes: str) -> None:
    conn.execute("UPDATE project SET notes = ? WHERE slug = ?", (notes or None, slug))


def move(conn, slug: str, new_parent: str | None) -> str:
    """Put a project (and everything inside it) under another one."""
    leaf = slug.rsplit("/", 1)[-1]
    new_slug = f"{new_parent}/{leaf}" if new_parent else leaf
    if new_slug == slug:
        return slug
    if new_parent and (new_parent == slug or new_parent.startswith(slug + "/")):
        raise ProjectError("a project can't go inside itself")
    if new_parent and not conn.execute("SELECT 1 FROM project WHERE slug = ?",
                                       (new_parent,)).fetchone():
        raise ProjectError(f"no project {new_parent!r}")
    if conn.execute("SELECT 1 FROM project WHERE slug = ?", (new_slug,)).fetchone():
        raise ProjectError(f"there's already a project at {new_slug!r}")
    with transaction(conn):
        rows = conn.execute("SELECT slug FROM project WHERE slug = ? OR slug LIKE ? "
                            "ORDER BY length(slug)", (slug, slug + "/%")).fetchall()
        for r in rows:
            conn.execute("UPDATE project SET slug = ? WHERE slug = ?",
                         (new_slug + r["slug"][len(slug):], r["slug"]))
    return new_slug


def delete(conn, slug: str) -> None:
    """Only empty projects with no projects inside them can be deleted."""
    if conn.execute("SELECT 1 FROM clip_project WHERE project = ? LIMIT 1", (slug,)).fetchone():
        raise ProjectError("this project still has clips; move them first")
    if conn.execute("SELECT 1 FROM project WHERE slug LIKE ? LIMIT 1", (slug + "/%",)).fetchone():
        raise ProjectError("this project has projects inside it")
    conn.execute("DELETE FROM project WHERE slug = ?", (slug,))


FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.S)


def vault_notes(text: str, aliases: str) -> str | None:
    """A project note's own words (everything but the frontmatter and the
    heading), plus the names it's also called."""
    body = FRONTMATTER_RE.sub("", text, count=1)
    lines = [l.strip() for l in body.splitlines()
             if l.strip() and not l.startswith("# ")]
    parts = [" ".join(lines)] if lines else []
    if aliases:
        parts.append(f"Also called: {aliases}")
    return "\n".join(parts) or None


def import_vault(conn, vault: Path) -> list[str]:
    """Bring in the old vault's project notes (vault/projects/**.md): slug from
    frontmatter, title from the first heading, the note's text and aliases as
    the description. A description already written in the app is kept; one
    that's only the aliases (from an earlier import) is filled in."""
    added = []
    for f in sorted((vault / "projects").rglob("*.md"),
                    key=lambda f: (len(f.relative_to(vault / "projects").parts), str(f))):
        text = f.read_text(encoding="utf-8")
        m = FRONTMATTER_RE.match(text)
        meta = {}
        if m:
            for line in m.group(1).splitlines():
                k, _, v = line.partition(":")
                meta[k.strip()] = v.strip()
        slug = meta.get("slug") or f.relative_to(vault / "projects").with_suffix("").as_posix()
        h1 = re.search(r"^# (.+)$", text, re.M)
        title = h1.group(1).strip() if h1 else slug.rsplit("/", 1)[-1].replace("-", " ").title()
        aliases = meta.get("aliases", "").strip("[]").replace('"', "").strip()
        before = conn.execute("SELECT 1 FROM project WHERE slug = ?", (slug,)).fetchone()
        ensure(conn, slug, title)
        notes = vault_notes(text, aliases)
        if notes:
            conn.execute("UPDATE project SET notes = ? WHERE slug = ? AND "
                         "(notes IS NULL OR notes = '' OR notes = ?)",
                         (notes, slug, f"Also called: {aliases}"))
        if not before:
            added.append(slug)
    return added
