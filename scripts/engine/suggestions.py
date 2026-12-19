"""What the project suggester is told about a shoot, and when to ask it again
(specs/10-undo-and-delete.md, "Smarter suggestions").

For each shoot waiting in the Inbox the local model reads:
  - your projects, each with its description and the titles of a few clips
    already filed in it (so it learns from what you've filed);
  - the projects that footage filmed within a few days of this shoot is in
    ("nearby in time"): work comes in stretches, so this is a strong clue;
  - projects mentioned by name in what's said or in the clip's summary
    ("Lucidbox", "the charango"): a project's name, the names it's also
    called, and any word of its name that isn't an ordinary English word;
  - the clips' summaries (about / said / shows) when made, otherwise
    transcript excerpts and frame descriptions.

Projects nearby in time and projects mentioned by name are also offered in
the Inbox straight away, without the model (inbox.shoots), so filing one
clip helps its neighbours at once.

A shoot is asked about again when anything it was asked with changes (a
fingerprint of the whole question, in clip.suggest_input_hash): a new
summary, a project's description, or something filed nearby.
"""

import hashlib
import re
from collections import defaultdict
from datetime import date
from functools import cache
from pathlib import Path

from engine.inbox import shoot_key
from engine.media import local_day

NEARBY_DAYS = 3
EXAMPLES_PER_PROJECT = 3
MAX_SAID_CHARS = 2400
MAX_SEEN_LINES = 12

PROMPT = """You sort video footage into the owner's projects.

PROJECTS (slug — name — description — clips already filed there):
{projects}

A SHOOT (clips filmed together):
Folder: {folder}
Date: {day}
Files: {files}

FILED NEARBY IN TIME (projects that footage filmed within {nearby_days} days of this is in):
{nearby}

MENTIONED BY NAME in these clips:
{mentioned}

WHAT THE CLIPS ARE ABOUT:
{about}

What is SAID in the clips:
{said}

What is SEEN in the clips:
{seen}

Which projects does this footage belong to? What's said and shown matters
most. A project mentioned by name is a strong clue. Footage filmed nearby in
time often belongs to the same project, but not always. Folder and file names are a strong clue when they're words, but
are often just camera or storage names. Prefer the most
specific project: a project with projects inside it is a broad area, so
choose it only when none of the projects inside it fits. Projects marked
dormant rarely get new footage.

Answer with JSON only, no other text, in this shape:
{{"projects": [{{"slug": "<a slug from the list>", "reason": "<one short sentence>"}}],
  "new_project": null}}
List only projects that clearly fit, best first: usually one, at most
three. Don't add a project just to fill the list. If none of the projects fits, leave
"projects" empty and set "new_project" to {{"name": "<short name>",
"parent": "<a slug from the list, or null>", "reason": "<one short sentence>"}}.
"""


def _day(d: str | None) -> date | None:
    try:
        return date.fromisoformat(d) if d else None
    except ValueError:
        return None


def filed_days(conn) -> list[tuple[date, str]]:
    """(day filmed, project) for every filed clip with a date."""
    out = []
    for r in conn.execute(
            "SELECT c.capture_date, cp.project FROM clip_project cp "
            "JOIN clip c ON c.id = cp.clip_id WHERE c.removed_at IS NULL "
            "AND c.capture_date IS NOT NULL"):
        d = _day(local_day(r["capture_date"]))
        if d:
            out.append((d, r["project"]))
    return out


def nearby(filed: list[tuple[date, str]], day: str | None,
           exclude: set[str] = frozenset()) -> list[dict]:
    """Projects with filed footage within NEARBY_DAYS of this day, closest
    first: [{"project", "clips", "days_away"}]."""
    d = _day(day)
    if d is None:
        return []
    found: dict[str, dict] = {}
    for fd, project in filed:
        away = abs((fd - d).days)
        if away > NEARBY_DAYS or project in exclude:
            continue
        f = found.setdefault(project, {"project": project, "clips": 0, "days_away": away})
        f["clips"] += 1
        f["days_away"] = min(f["days_away"], away)
    return sorted(found.values(), key=lambda f: (f["days_away"], -f["clips"], f["project"]))


def nearby_reason(n: dict) -> str:
    when = ("the same day" if n["days_away"] == 0 else
            f"within {n['days_away']} day{'s' if n['days_away'] > 1 else ''}")
    clips = "1 clip" if n["clips"] == 1 else f"{n['clips']} clips"
    return f"{clips} filmed {when} of this {'is' if n['clips'] == 1 else 'are'} here"


DICTIONARY = Path("/usr/share/dict/words")


@cache
def _ordinary_words() -> frozenset[str]:
    return frozenset(w.strip().lower() for w in DICTIONARY.read_text().splitlines())


def ordinary(word: str) -> bool:
    """An everyday English word, counting simple plurals and -ing forms."""
    w, words = word.lower(), _ordinary_words()
    forms = {w, w[:-1] if w.endswith("s") else w, w[:-2] if w.endswith("es") else w,
             w[:-3] + "y" if w.endswith("ies") else w,
             w[:-3] if w.endswith("ing") else w, w[:-3] + "e" if w.endswith("ing") else w}
    return any(f in words for f in forms)


def name_terms(conn) -> dict[str, list[str]]:
    """For each project, the names that count as mentioning it: its name,
    the names it's also called (from its description), and any single word
    of its name that isn't an ordinary English word ("charango")."""
    out = {}
    for p in conn.execute("SELECT slug, title, notes FROM project"):
        title = re.sub(r"\(.*?\)", "", p["title"]).strip()
        names = [title]
        for line in (p["notes"] or "").splitlines():
            if line.startswith("Also called:"):
                names += [a.strip() for a in line[len("Also called:"):].split(",")]
        terms = set()
        for n in names:
            words = re.findall(r"[\w.']+", n.lower())
            if not words:
                continue
            if len(words) > 1:
                terms.add(" ".join(words))
                terms.add("".join(words))
            elif not ordinary(words[0]):
                terms.add(words[0])
            terms.update(w for w in words if len(w) > 3 and not ordinary(w))
        out[p["slug"]] = sorted(terms)
    return out


def mentioned(terms: dict[str, list[str]], text: str) -> list[dict]:
    """Projects named in the text: [{"project", "term"}]."""
    low = text.lower()
    found = []
    for slug, ts in terms.items():
        for t in ts:
            if re.search(r"(?<![\w])" + re.escape(t) + r"(?![\w])", low):
                found.append({"project": slug, "term": t})
                break
    return found


def shoot_text(conn, members: list[dict]) -> str:
    parts = []
    for c in members:
        parts += [c["clip_about"] or "", c["clip_summary"] or ""]
        parts += [r["text"] for r in conn.execute(
            "SELECT text FROM segment WHERE clip_id = ? ORDER BY idx", (c["id"],))]
    return "\n".join(parts)


def project_lines(conn, with_examples: bool = True) -> str:
    examples = defaultdict(list)
    for r in ([] if not with_examples else conn.execute(
            "SELECT cp.project, c.clip_about FROM clip_project cp JOIN clip c ON c.id = cp.clip_id "
            "WHERE c.removed_at IS NULL AND c.clip_about IS NOT NULL "
            "ORDER BY cp.decided_at DESC")):
        if len(examples[r["project"]]) < EXAMPLES_PER_PROJECT:
            examples[r["project"]].append(r["clip_about"])
    lines = []
    for p in conn.execute("SELECT slug, title, notes FROM project ORDER BY slug"):
        line = f"- {p['slug']} — {p['title']}"
        if p["notes"]:
            line += " — " + " ".join(p["notes"].split())
        if examples[p["slug"]]:
            line += " — filed: " + "; ".join(examples[p["slug"]])
        lines.append(line)
    return "\n".join(lines) or "(no projects yet)"


def _context(conn, members: list[dict]) -> dict:
    about, said, seen = [], [], []
    budget = MAX_SAID_CHARS
    for c in members:
        name = c["source_name"]
        if c["clip_about"]:
            parts = [c["clip_about"]] + [x for x in (c["clip_summary"], c["clip_shows"]) if x]
            about.append(f"- {name}: " + " — ".join(parts))
        text = " ".join(r["text"] for r in conn.execute(
            "SELECT text FROM segment WHERE clip_id = ? ORDER BY idx", (c["id"],)))
        if text and budget > 0:
            excerpt = text[: max(200, budget // max(1, len(members)))]
            said.append(f"- {name}: {excerpt}")
            budget -= len(excerpt)
        if len(seen) < MAX_SEEN_LINES:
            if c["visual_summary"]:
                seen.append(f"- {name}: {c['visual_summary']}")
            else:
                kf = conn.execute("SELECT caption FROM keyframe WHERE clip_id = ? "
                                  "ORDER BY t LIMIT 1", (c["id"],)).fetchone()
                if kf:
                    seen.append(f"- {name}: {kf['caption']}")
    return {"about": "\n".join(about) or "(no summaries yet)",
            "said": "\n".join(said) or "(nothing transcribed)",
            "seen": "\n".join(seen) or "(no frame descriptions yet)"}


def waiting_shoots(conn) -> dict[str, list[dict]]:
    """Shoots in the Inbox: clips not filed and not answered "no project"."""
    shoots = defaultdict(list)
    for r in conn.execute(
            "SELECT * FROM clip WHERE removed_at IS NULL AND reviewed_at IS NULL "
            "AND id NOT IN (SELECT clip_id FROM clip_project) "
            "ORDER BY capture_date, source_name"):
        c = dict(r)
        shoots[shoot_key(c)].append(c)
    return shoots


def questions(conn) -> list[dict]:
    """Every waiting shoot with the question for the model, its fingerprint,
    and whether it needs asking (never asked, or asked something else)."""
    projects = project_lines(conn)
    # Examples of filed clips change with every filing; leaving them out of
    # the fingerprint keeps one filing from re-asking about every shoot.
    projects_plain = project_lines(conn, with_examples=False)
    filed = filed_days(conn)
    titles = {r["slug"]: r["title"] for r in conn.execute("SELECT slug, title FROM project")}
    terms = name_terms(conn)
    out = []
    for key, members in waiting_shoots(conn).items():
        folder, day = key.split("|")
        near = nearby(filed, None if day == "undated" else day)
        fill = dict(
            folder=folder, day=day, nearby_days=NEARBY_DAYS,
            files=", ".join(c["source_name"] for c in members[:15])
                  + (f" and {len(members) - 15} more" if len(members) > 15 else ""),
            nearby="\n".join(f"- {n['project']} — {titles.get(n['project'], '')}: "
                             f"{nearby_reason(n)}" for n in near) or "(nothing filed nearby yet)",
            mentioned="\n".join(f"- {m['project']} — {titles.get(m['project'], '')} "
                                 f"(“{m['term']}”)" for m in mentioned(terms, shoot_text(conn, members)))
                      or "(no project named)",
            **_context(conn, members))
        prompt = PROMPT.format(projects=projects, **fill)
        h = hashlib.sha256(PROMPT.format(projects=projects_plain, **fill).encode()).hexdigest()
        out.append({"key": key, "members": members, "prompt": prompt, "hash": h,
                    "stale": any(c["suggest_input_hash"] != h for c in members)})
    return out


def stale_count(conn) -> int:
    return sum(len(q["members"]) for q in questions(conn) if q["stale"])
