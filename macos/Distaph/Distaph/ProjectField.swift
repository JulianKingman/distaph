// The project field (specs/15-choosing-projects.md): chosen projects as
// removable tags, plus a search box that finds projects by their full path
// and offers to make a new one. Used by the Inbox's tagging bar and
// the Library's clip panel.

import AppKit
import SwiftUI

/// A project chosen in a ProjectField: an existing one (`slug`), or one to
/// make (`title`, inside `parent` when given).
struct ProjectPick: Hashable, Identifiable {
    var slug: String?
    var title = ""
    var parent: String?

    static func existing(_ slug: String) -> ProjectPick { ProjectPick(slug: slug) }

    var isNew: Bool { slug == nil }
    var id: String { slug ?? "new:" + (parent.map { $0 + "/" } ?? "") + title.lowercased() }

    /// The engine's form for a project to make (inbox.assign's new_projects).
    var newSpec: [String: Any] {
        var d: [String: Any] = ["title": title]
        if let parent { d["parent"] = parent }
        return d
    }
}

extension AppModel {
    /// "Parent › Child", for a chosen project or one about to be made.
    func pickLabel(_ p: ProjectPick) -> String {
        if let slug = p.slug { return projectPath(slug) }
        return (p.parent.map { projectPath($0) + " › " } ?? "") + p.title
    }

    /// The project a slug sits inside, when that project exists.
    func existingParent(of slug: String) -> String? {
        guard let i = slug.lastIndex(of: "/") else { return nil }
        let p = String(slug[..<i])
        return projects.contains { $0.slug == p } ? p : nil
    }

    /// What typed text means: an existing project it names exactly (by
    /// title, full path or slug), or a new one. "Parent / Child" (or
    /// "Parent › Child") makes Child inside Parent when Parent exists.
    func resolveProject(_ text: String) -> ProjectPick {
        let t = text.trimmingCharacters(in: .whitespaces)
        if let p = projects.first(where: { names($0, t) }) { return .existing(p.slug) }
        let parts = Self.pieces(t)
        if parts.count >= 2 {
            let parentText = parts.dropLast().joined(separator: " › ")
            if let parent = projects.first(where: { names($0, parentText) }) {
                return ProjectPick(title: parts.last!, parent: parent.slug)
            }
        }
        return ProjectPick(title: t)
    }

    /// "a / b › c" → ["a", "b", "c"]
    static func pieces(_ text: String) -> [String] {
        text.split(whereSeparator: { $0 == "/" || $0 == "›" })
            .map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
    }

    private func names(_ p: Project, _ text: String) -> Bool {
        let t = Self.pieces(text).joined(separator: " › ")
        return [p.title, p.slug, projectPath(p.slug)].contains { $0.caseInsensitiveCompare(t) == .orderedSame }
    }
}

struct ProjectField: View {
    @Environment(AppModel.self) private var model
    @Binding var picks: [ProjectPick]
    /// Return with nothing typed (or ⌘Return): the Inbox files with it.
    var onCommit: (() -> Void)?
    /// True while Return would call onCommit, so the button can show it.
    var commitReady: Binding<Bool> = .constant(false)
    /// Set to true to put the cursor in the field; goes back to false once it has.
    var takeFocus: Binding<Bool> = .constant(false)
    /// In the Inbox's bar at the bottom of the window: the list opens above
    /// the field, and only when you type or press ↓, since the cursor stays
    /// in the field from one group to the next.
    var inBar = false
    @State private var text = ""
    @State private var editing = false
    @State private var focusRequest = 0
    @State private var highlighted: Int?
    @State private var hoveringList = false
    @State private var listHidden = false

    private enum Row: Identifiable {
        case project(Project)
        case create(ProjectPick)
        var id: String {
            switch self {
            case .project(let p): p.slug
            case .create(let p): p.id
            }
        }
    }

    private var query: String { text.trimmingCharacters(in: .whitespaces) }

    private var rows: [Row] {
        let chosen = Set(picks.map(\.id))
        let pieces = AppModel.pieces(query)
        var found = model.projects.filter { p in
            !chosen.contains(p.slug)
                && pieces.allSatisfy { model.projectPath(p.slug).localizedCaseInsensitiveContains($0) }
        }
        if let last = pieces.last {
            // Titles that start with what was typed first; tree order otherwise.
            let starts = found.filter { $0.title.lowercased().hasPrefix(last.lowercased()) }
            found = starts + found.filter { !$0.title.lowercased().hasPrefix(last.lowercased()) }
        }
        var rows = found.map(Row.project)
        if !query.isEmpty {
            let pick = model.resolveProject(query)
            if pick.isNew, !chosen.contains(pick.id) { rows.append(.create(pick)) }
        }
        return rows
    }

    private var wouldCommit: Bool { onCommit != nil && editing && query.isEmpty && highlighted == nil }

    private var showList: Bool { (editing || hoveringList) && !listHidden && !rows.isEmpty }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if showList && inBar { list }
            FlowLayout(spacing: 4) {
                ForEach(picks) { p in tag(p) }
                KeyField(text: $text, editing: $editing, focusRequest: focusRequest,
                         placeholder: picks.isEmpty ? "Find or add a project…" : "Add another…",
                         onKey: key)
                    .frame(width: 200, height: 22)
            }
            .padding(.horizontal, 5).padding(.vertical, 4)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(nsColor: .textBackgroundColor), in: .rect(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6)
                .strokeBorder(editing ? Color.accentColor : Color.secondary.opacity(0.35), lineWidth: editing ? 2 : 1))
            .contentShape(Rectangle())
            .onTapGesture { focus() }
            if showList && !inBar { list }
        }
        .onChange(of: text) {
            listHidden = inBar && query.isEmpty
            highlighted = query.isEmpty ? nil : 0
        }
        .onChange(of: editing) { if editing { listHidden = inBar && query.isEmpty } }
        .onChange(of: takeFocus.wrappedValue, initial: true) {
            guard takeFocus.wrappedValue else { return }
            focus()
            takeFocus.wrappedValue = false
        }
        .onChange(of: wouldCommit, initial: true) { commitReady.wrappedValue = wouldCommit }
    }

    private func tag(_ p: ProjectPick) -> some View {
        HStack(spacing: 4) {
            if p.isNew { Image(systemName: "folder.badge.plus") }
            Text(model.pickLabel(p)).lineLimit(1)
            Button { picks.removeAll { $0.id == p.id } } label: {
                Image(systemName: "xmark").font(.caption2.bold())
            }
            .buttonStyle(.plain).foregroundStyle(.white.opacity(0.85))
            .help("Remove")
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 7).padding(.vertical, 3)
        .background(Color.accentColor, in: Capsule())
        .help(p.isNew ? "A new project" : "")
    }

    private var list: some View {
        let rows = rows
        return ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(rows.enumerated()), id: \.element.id) { i, row in
                        if case .create = row, i > 0 { Divider().padding(.vertical, 3) }
                        Button { add(row) } label: { label(row, highlighted: i == highlighted) }
                            .buttonStyle(.plain)
                            .id(row.id)
                    }
                }
                .padding(4)
            }
            .frame(maxHeight: min(CGFloat(rows.count) * 24 + 16, 170))
            .background(.background.secondary, in: .rect(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Color.secondary.opacity(0.25)))
            .onHover { hoveringList = $0 }
            .onChange(of: highlighted) { if let h = highlighted, h < rows.count { proxy.scrollTo(rows[h].id) } }
        }
    }

    private func label(_ row: Row, highlighted: Bool) -> some View {
        HStack(spacing: 6) {
            switch row {
            case .project(let p):
                let path = model.projectPath(p.slug)
                let parent = path.count > p.title.count ? String(path.dropLast(p.title.count)) : ""
                (Text(parent).foregroundStyle(highlighted ? .white.opacity(0.8) : .secondary) + Text(p.title))
                    .lineLimit(1)
                Spacer()
                if p.clipsIncludingChildren > 0 {
                    Text("\(p.clipsIncludingChildren)").monospacedDigit()
                        .foregroundStyle(highlighted ? .white.opacity(0.8) : .secondary)
                }
            case .create(let pick):
                Image(systemName: "plus")
                Text(pick.parent.map { "New project “\(pick.title)” inside \(model.projectPath($0))" }
                     ?? "New project “\(pick.title)”").lineLimit(1)
                Spacer()
            }
        }
        .padding(.horizontal, 6).padding(.vertical, 3)
        .frame(height: 24)
        .foregroundStyle(highlighted ? .white : .primary)
        .background(highlighted ? Color.accentColor : .clear, in: .rect(cornerRadius: 4))
        .contentShape(Rectangle())
    }

    private func focus() {
        focusRequest += 1
    }

    private func add(_ row: Row) {
        switch row {
        case .project(let p): picks.append(.existing(p.slug))
        case .create(let pick): picks.append(pick)
        }
        text = ""
        highlighted = nil
        focus()
    }

    private func key(_ k: KeyField.Key) -> Bool {
        let rows = rows
        switch k {
        case .down:
            listHidden = false
            guard !rows.isEmpty else { return true }
            highlighted = highlighted.map { min($0 + 1, rows.count - 1) } ?? 0
            return true
        case .up:
            guard let h = highlighted else { return true }
            highlighted = h > 0 ? h - 1 : nil
            return true
        case .enter:
            if !listHidden, let h = highlighted, h < rows.count { add(rows[h]) }
            else if query.isEmpty { onCommit?() }
            return true
        case .commandEnter:
            onCommit?()
            return onCommit != nil
        case .escape:
            if !text.isEmpty { text = "" } else { listHidden = true }
            return true
        case .deleteWhenEmpty:
            if !picks.isEmpty { picks.removeLast() }
            return true
        }
    }
}

/// A plain AppKit text field, so the arrow keys, Return, Escape and Delete
/// reach the project field before the text editing does.
private struct KeyField: NSViewRepresentable {
    @Binding var text: String
    @Binding var editing: Bool
    /// Bumped to put the cursor in the field.
    var focusRequest: Int
    var placeholder: String
    var onKey: (Key) -> Bool

    enum Key { case up, down, enter, commandEnter, escape, deleteWhenEmpty }

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> NSTextField {
        let f = NSTextField()
        f.isBordered = false
        f.drawsBackground = false
        f.focusRingType = .none
        f.font = .systemFont(ofSize: NSFont.systemFontSize)
        f.lineBreakMode = .byTruncatingTail
        f.cell?.usesSingleLineMode = true
        f.cell?.isScrollable = true
        f.delegate = context.coordinator
        return f
    }

    func updateNSView(_ f: NSTextField, context: Context) {
        context.coordinator.parent = self
        if f.stringValue != text { f.stringValue = text }
        f.placeholderString = placeholder
        if context.coordinator.focusRequest != focusRequest {
            context.coordinator.focusRequest = focusRequest
            DispatchQueue.main.async {
                if f.currentEditor() == nil { f.window?.makeFirstResponder(f) }
                // AppKit only reports editing from the first keystroke; show
                // the field as active as soon as it has the cursor.
                if f.currentEditor() != nil { context.coordinator.parent.editing = true }
            }
        }
    }

    final class Coordinator: NSObject, NSTextFieldDelegate {
        var parent: KeyField
        var focusRequest: Int

        init(_ parent: KeyField) {
            self.parent = parent
            focusRequest = parent.focusRequest
        }

        func controlTextDidChange(_ n: Notification) {
            guard let f = n.object as? NSTextField else { return }
            parent.text = f.stringValue
        }

        func controlTextDidBeginEditing(_ n: Notification) { parent.editing = true }
        func controlTextDidEndEditing(_ n: Notification) { parent.editing = false }

        func control(_ control: NSControl, textView: NSTextView, doCommandBy sel: Selector) -> Bool {
            let command = NSApp.currentEvent?.modifierFlags.contains(.command) == true
            switch sel {
            case #selector(NSResponder.moveUp(_:)): return parent.onKey(.up)
            case #selector(NSResponder.moveDown(_:)): return parent.onKey(.down)
            case #selector(NSResponder.insertNewline(_:)): return parent.onKey(command ? .commandEnter : .enter)
            case #selector(NSResponder.cancelOperation(_:)): return parent.onKey(.escape)
            case #selector(NSResponder.deleteBackward(_:)):
                return textView.string.isEmpty ? parent.onKey(.deleteWhenEmpty) : false
            case NSSelectorFromString("noop:"):
                // ⌘Return comes through as noop: in a text field.
                if command, NSApp.currentEvent?.keyCode == 36 { return parent.onKey(.commandEnter) }
                return false
            default: return false
            }
        }
    }
}

/// Suggested projects not chosen yet, as "+ name" links.
struct SuggestionLinks: View {
    struct Item: Identifiable {
        let pick: ProjectPick
        let label: String
        let reason: String
        var nearby = false
        var id: String { pick.id }
    }

    let items: [Item]
    let add: (ProjectPick) -> Void

    var body: some View {
        FlowLayout(spacing: 12) {
            Text("Suggested:").foregroundStyle(.secondary)
            ForEach(items) { s in
                Button { add(s.pick) } label: {
                    HStack(spacing: 3) {
                        Image(systemName: "plus")
                        if s.nearby { Image(systemName: "calendar") }
                        Text(s.label)
                        if s.pick.isNew { Text("(new)").foregroundStyle(.secondary) }
                    }
                }
                .buttonStyle(.link)
                .help(s.reason + (s.pick.isNew ? " (a new project)" : ""))
            }
        }
        .font(.callout)
    }
}
