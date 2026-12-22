# Distaph: notes for working in this repository

## Changelog: the git history is the only source

There is no changelog file. What changed is recorded once, in commit
messages, and `distaph changelog` (scripts/changelog) presents it: as
Markdown, or with `--json` for anything else that shows it, such as an
in-app list. Never write changes down anywhere else.

**Which commits get an entry.** Any change someone would notice when using
Distaph: something new, something that works or reads differently, a fix to
something that was broken, something taken away. Not refactors, tests, specs
on their own, build scripts or comments.

**How.** End the commit message with a `Changelog:` line, in the same last
paragraph as the `Co-Authored-By:` line (git only reads these "trailers"
from the last paragraph):

```
Dropping footage asks: watch the folder or import a copy

Longer explanation for people reading the code, as usual.

Changelog: Added
Changelog: Changed: Dropping footage no longer starts watching a folder without asking
Co-Authored-By: ...
```

- The kind is one of `Added`, `Changed`, `Fixed`, `Removed`.
- `Changelog: Added` alone uses the commit's subject line as the entry, so
  write that subject for someone using the app. Add text after a second
  colon when the subject is written for developers, or when one commit makes
  several changes worth listing (one line each).
- Entries say what someone will see or can now do, and where in the app
  ("in Settings › Footage sources"), not which file or function changed.
  Plain words. For a fix, briefly say what went wrong before.
- No personal details, and none of the user's own projects, footage or names
  as examples: the repository is public.
- One feature built over several commits: mark the commit that makes it
  usable, not every step.
- Forgot one? Commits that are already pushed aren't rewritten. Mention it in
  the next commit's `Changelog:` line instead.

Check what the result looks like with `scripts/changelog --since <date>`
before committing.

Commits from before this convention have no `Changelog:` line; the command
lists them as they are, under "Earlier".
