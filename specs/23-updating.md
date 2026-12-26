# 23 — Updating from inside the app

Status: approved and built 2026-12-26.

## Why

Updating today means pulling with git, running `macos/build-app`, then
quitting and reopening Distaph. The app should do that itself.

## What it's like to use

1. When Distaph opens, and once a day while it stays open, it checks GitHub
   for a newer version.
2. If there is one, it downloads and builds it in the background. The version
   you're using isn't touched.
3. When it's ready, a small **Update ready** button appears at the bottom of
   the sidebar. It opens a list of what's new, with **Restart to Update** and
   **Later**.
4. Restarting takes a few seconds: Distaph closes, the new version goes in,
   Distaph opens again. If you choose Later, it goes in the next time you
   quit, and Distaph stays closed.

Also:

- **Distaph › Check for Updates…** checks right away, and says so when you're
  up to date.
- **Settings › Updates** shows the installed version (date and commit), when
  it last checked, and a switch, "Update automatically", on by default. With
  it off, Distaph only checks and builds when you ask.

"What's new" is the existing changelog (`scripts/changelog`), limited to the
commits between the installed version and the new one.

## How it works

Distaph is a git checkout with the app built inside it, so an update is new
commits plus a new build. A new script, `scripts/update`, does the work and
the app shows its progress.

**Check.** `git fetch`, then compare the installed commit with `origin/main`.

**Prepare.** Copy the new commit into a separate cache folder and build the app
there. A version that doesn't build never reaches
the installed copy.

**Install.** A small helper, run from a copy outside the checkout, waits for
Distaph and its engine to exit. It then moves the checkout forward, swaps in
the built app, and reopens Distaph if you chose Restart. The old app is kept
until the swap has succeeded; if any step fails, the helper puts back the old
app and the old commit, and Distaph says what went wrong when it next opens.

`macos/build-app` needs an option to skip linking the `distaph` command, or a
build in the temporary folder would point the command there.

## When it won't update

It says why, and changes nothing:

- **Processing or a scan is running.** Those jobs start scripts from the
  checkout as they go, so replacing the files would mix two versions. The
  update waits until they finish, even if you quit with "Keep Processing".
- **The checkout has edited files, its own commits, or a branch other than
  `main`.** It's being developed in, so it's left alone. Untracked files are
  fine unless the update would overwrite one.
- **Built from Xcode for debugging.** Update checks are off.
- **Offline.** The daily check stays quiet and tries again later; Settings
  shows the failure. Check for Updates… reports it straight away.
- **The build fails**, for instance because Xcode is missing or its licence
  needs accepting. The end of the build's output is shown.

## Things to know

- **Whatever is pushed to `main` is the release.** There are no version
  numbers to manage. A push reaches every install with automatic updates on.
- **No going back in the app.** Opening a library with a new version can add
  to its database, so returning to an older version isn't offered. The
  fallback above happens before the new version opens the library.
- Assistants already connected keep running the old connection code until
  they reconnect.
- The version that adds this has to be installed by hand.

## Considered instead: Sparkle

Sparkle is the usual updater for Mac apps sold or shared outside the App
Store. It replaces a finished app with a newer finished app. That would suit
Distaph if it were a normal download, with no Xcode needed. Getting there
means moving the scripts inside the app, a paid Apple developer membership
to sign and notarize it (Apple's malware check for downloads), and
publishing each release. Worth doing when Distaph is meant for people
without Xcode. The buttons and "what's new" list here would mostly carry over.

## Tests

Using throwaway git repositories and a stand-in for the build: up to date;
behind; edited files; own commits; another branch; offline; build fails; an
untracked file in the way; a job running; failure halfway through the install
puts everything back; the changelog between two commits. Then one real update
of an installed copy, by hand.
