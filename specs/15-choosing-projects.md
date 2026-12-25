# 15 — Choosing projects: one field with search and create

Status: approved 2026-12-19.

## Why

Filing a shoot in the Inbox takes three different controls that don't look
related:

- **Suggested** projects are toggle buttons. Nothing says they're toggles:
  a selected one looks like a primary button, an unselected one looks like a
  plain button that might file straight away.
- **File in This Project** files whatever toggles happen to be on.
- **Choose Projects…** opens a separate sheet (search box, checkbox list,
  a second text field for a new project, then File). What you chose there
  and what was toggled on the card are two separate selections.

There's no way to look up a project or make a new one without leaving the
card. The clip panel in the Library uses the same sheet ("Projects for this
clip"), with the same problems.

## What changes

One control replaces all of it: a **project field** that holds the chosen
projects as removable tags, the way the To field in Mail holds addresses or
Finder holds tags.

```
 Projects  [ Buckwheat Flour and Coffee Alternative  ✕ ] [ Find or add a project…  ]
           Suggested:  + Crafts & DIY › Clothing    + Garden › Seeds

 🗑                                                    [ No Project ]  [ File ]
```

Typing in the field opens a list right under it:

```
           [ Buckwheat … ✕ ] [ clo|                   ]
                             ┌──────────────────────────────────┐
                             │ Crafts & DIY › Clothing        12 │  ← highlighted
                             │ Travel › Cloud Forest           4 │
                             │ ──────────────────────────────── │
                             │ ＋ New project "clo"              │
                             └──────────────────────────────────┘
```

### The field

- Chosen projects are tags with an ✕. A tag for a project that doesn't exist
  yet is marked as new (a folder-with-plus icon, and "A new project" on
  hover).
- Clicking into the field lists every project; typing filters every project by its full path ("Parent › Child"), so
  typing a parent's name also finds its children. Each row shows the path
  and how many clips it already has.
- **↑ ↓** move through the list, **Return** adds the highlighted row,
  **Escape** closes the list, **Delete** in an empty field removes the last
  tag. Clicking a row adds it too.
- The last row is always **New project "…"** while there's text. To make
  one inside another, type `Parent / Child` (as the current sheet already
  allows); the row then reads *New project "Child" inside Parent*. If the
  text exactly matches an existing project, no "new" row is offered.
- Projects already chosen are left out of the list.

### Suggestions

- The top suggestion starts out already in the field, as today, so a good
  suggestion is still one click (File).
- The other suggestions sit under the field as quiet links, "+ name" (with
  "(new)" after a project that doesn't exist yet). Clicking
  one moves it into the field. Removing a suggested tag puts it back in the
  row. The calendar mark ("filmed near other footage in this project") and
  the reason on hover stay.
- "Process to get project suggestions — or choose yourself" stays when
  there are none yet.

### The buttons

Following the usual Mac order — the main action on the right, the
destructive one off to the left:

- **File** (main button, right): files every clip in the shoot into every
  project in the field, making new ones first. Disabled while the field is
  empty. **Return** in the field does the same when nothing is typed and
  no row in the list is highlighted (⌘Return always does); while that's
  the case the button shows a ↩ mark, so it's clear what Return will do.
- **No Project** beside it, unchanged.
- After **File** or **No Project**, the cursor moves to the project field of
  the next shoot down, scrolled into view, so a run of footage can be filed
  from the keyboard. After the last one it stays put.
- **Trash** at the far left, unchanged.
- **Choose Projects…** and its sheet go away.

### The Library clip panel

"Projects for this clip" uses the same field inline in the panel instead of
the sheet. Changes save when a tag is added or removed (no Save button),
and Edit › Undo takes them back like other changes.

## Engine changes

None. Filing still calls `inbox.assign` with existing slugs plus
`new_projects`; the clip panel keeps the call it makes now.

## How it's built

- A new `ProjectField` view, used by `ShootCard` and
  the clip panel. It replaces `ProjectPicker`, which is deleted.
- New file `ProjectField.swift`. Built in SwiftUI from the existing
  `FlowLayout` (tags + text field) and a list that opens under the field,
  pushing what's below it down (a floating list would be drawn under the
  next Inbox card). The text box itself is a small AppKit text field, so the
  arrow keys, Return, Escape and Delete reach the list first. The Mac's built-in tag field (`NSTokenField`)
  was considered: its completion list can't show the "New project" row,
  paths with counts, or keep keyboard focus the way described above, so
  it would need as much custom work as building it.
- `newProjectSpec` is replaced by `AppModel.resolveProject`, which also
  accepts "Parent › Child" and a parent named by its full path.

## Not in this spec

- Renaming or moving projects from the field.
- Filing only some clips of a shoot (still all or nothing per card).
