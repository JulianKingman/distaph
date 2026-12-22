// Narratives (specs/12-stories.md): a meaning running through events, with
// the moments that are evidence for it. Unordered: shown in filming order.
// Each moment is an event, a turn (where the meaning shifts) or a reflection.

import SwiftUI

struct NarrativesView: View {
    @Environment(AppModel.self) private var model
    @State private var narratives: [NarrativeSummary] = []
    @State private var loaded = false
    @State private var selected: String?
    @State private var creating = false
    @State private var newTitle = ""
    @State private var confirmDelete: NarrativeSummary?
    @State private var showDismissed = false

    var body: some View {
        HSplitView {
            list
                .frame(minWidth: 220, idealWidth: 260, maxWidth: 360)
            Group {
                if let selected {
                    NarrativeEditor(narrativeID: selected).id(selected)
                } else if loaded {
                    ContentUnavailableView(narratives.isEmpty ? "No narratives yet" : "No narrative selected",
                                           systemImage: "point.3.connected.trianglepath.dotted",
                                           description: Text("A narrative is the meaning running through a series of events, which can change as more happens. Make one, then add moments to it from the Library or a video."))
                } else {
                    Color.clear
                }
            }
            // Small on purpose: the window counts the sidebar's width twice, so
            // in the smallest window this still gets about 540, and more would
            // push the page off both edges.
            .frame(minWidth: 320, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Narratives")
        .toolbar {
            ToolbarItem(placement: .automatic) {
                Button { creating = true } label: { Label("New Narrative", systemImage: "plus").labelStyle(.titleAndIcon) }
            }
        }
        .task(id: model.revision) { await load() }
        .alert("New narrative", isPresented: $creating) {
            TextField("Title", text: $newTitle)
            Button("Create") { Task { await create() } }
            Button("Cancel", role: .cancel) { newTitle = "" }
        }
        .confirmationDialog("Delete this narrative?", isPresented: Binding(
            get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } }), presenting: confirmDelete) { n in
            Button("Delete “\(n.title)”", role: .destructive) {
                Task {
                    guard await model.perform("narratives.delete", ["id": n.id], as: Nothing.self) != nil else { return }
                    narratives.removeAll { $0.id == n.id }
                    selectFirstIfNeeded()
                }
            }
        } message: { n in
            Text(n.stories > 0
                 ? "Its list of moments is deleted. The \(n.stories == 1 ? "story" : "\(n.stories) stories") that drew on it stay. No footage is touched."
                 : "Only its list of moments is deleted. No footage is touched.")
        }
    }

    private func with(_ status: String) -> [NarrativeSummary] { narratives.filter { $0.status == status } }

    private var list: some View {
        List(selection: $selected) {
            let kept = with("kept"), suggested = with("suggested"), dismissed = with("dismissed")
            Section("Yours") {
                if kept.isEmpty, loaded {
                    Text(suggested.isEmpty ? "Start one with New Narrative." : "Keep a suggestion, or start your own.")
                        .font(.callout).foregroundStyle(.secondary)
                        .selectionDisabled()
                }
                ForEach(kept) { row($0) }
            }
            if !suggested.isEmpty {
                Section("Suggested (\(suggested.count))") {
                    ForEach(suggested) { row($0) }
                }
            }
            if !dismissed.isEmpty {
                DisclosureGroup("Dismissed (\(dismissed.count))", isExpanded: $showDismissed) {
                    ForEach(dismissed) { row($0) }
                }
                .foregroundStyle(.secondary)
            }
        }
    }

    private func row(_ n: NarrativeSummary) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(n.title).fontWeight(.medium).foregroundStyle(n.status == "dismissed" ? .secondary : .primary)
            if let meaning = n.meaning, !meaning.isEmpty {
                Text(meaning).font(.callout).foregroundStyle(.secondary).lineLimit(2)
            }
            Text(summary(n)).font(.caption).foregroundStyle(.secondary)
        }
        .padding(.vertical, 3)
        .tag(n.id)
        .contextMenu { Button("Delete…", role: .destructive) { confirmDelete = n } }
    }

    private func summary(_ n: NarrativeSummary) -> String {
        var parts = ["\(n.moments) moment\(n.moments == 1 ? "" : "s")"]
        if n.turns > 0 { parts.append("\(n.turns) turn\(n.turns == 1 ? "" : "s")") }
        if n.stories > 0 { parts.append("in \(n.stories) stor\(n.stories == 1 ? "y" : "ies")") }
        return parts.joined(separator: " · ")
    }

    private func load() async {
        do {
            let fresh = try await model.engine.call("narratives.list", as: [NarrativeSummary].self)
            guard !Task.isCancelled else { return }
            narratives = fresh
            loaded = true
            selectFirstIfNeeded()
        } catch { model.alert = error.localizedDescription }
    }

    /// Open the first narrative when none is open, or the open one is gone.
    private func selectFirstIfNeeded() {
        if let selected, narratives.contains(where: { $0.id == selected }) { return }
        selected = (with("kept").first ?? with("suggested").first)?.id
    }

    private func create() async {
        let t = newTitle.trimmingCharacters(in: .whitespaces)
        newTitle = ""
        guard !t.isEmpty, let n = await model.perform("narratives.create", ["title": t], as: Created.self) else { return }
        selected = n.id
    }
}

struct NarrativeEditor: View {
    @Environment(AppModel.self) private var model
    let narrativeID: String
    @State private var narrative: Narrative?
    @State private var title = ""
    @State private var meaning = ""
    @State private var preview: PreviewClip?
    /// A turn was just marked: offer to revisit what it means.
    @State private var askRevisit = false
    @FocusState private var meaningFocused: Bool
    @State private var overMeaning = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let n = narrative {
                TextField("Title", text: $title).font(.title2.bold()).textFieldStyle(.plain)
                    .onSubmit { Task { await save() } }
                // Reads as a statement; the box appears when you point at it.
                TextField("What these events mean, as of now", text: $meaning, axis: .vertical)
                    .font(.title3).lineLimit(1...8).textFieldStyle(.plain)
                    .focused($meaningFocused)
                    .onSubmit { Task { await save() } }
                    .onChange(of: meaningFocused) { _, focused in if !focused { Task { await save() } } }
                    .padding(6)
                    .background(.quaternary.opacity(overMeaning || meaningFocused ? 0.6 : 0), in: .rect(cornerRadius: 6))
                    .padding(-6)
                    .onHover { overMeaning = $0 }
                    .help("What it means. Click to edit.")
                if n.status != "kept" { suggestionStrip(n).padding(.top, 4) }
                if askRevisit {
                    HStack {
                        Image(systemName: "arrow.turn.up.right")
                        Text("You marked a turn. Does what it means still hold?")
                        Spacer()
                        Button("Revisit") { askRevisit = false; meaningFocused = true }
                        Button("It Holds") { askRevisit = false }
                    }
                    .padding(8).background(.tint.opacity(0.08), in: .rect(cornerRadius: 8))
                }
                HStack {
                    Text(momentCount(n)).font(.caption).foregroundStyle(.secondary)
                    Spacer()
                    if !n.stories.isEmpty {
                        Text("In " + n.stories.map(\.title).joined(separator: ", "))
                            .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    }
                }
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        ForEach(n.moments) { m in
                            MomentCard(item: m, play: { from in
                                preview = PreviewClip(id: m.clipId, title: m.title, start: from)
                            }, remove: {
                                Task { await model.perform("narratives.remove_moment", ["id": narrativeID, "n": m.n], as: Nothing.self) }
                            }, removeHelp: "Take out of the narrative", extra: AnyView(rolePicker(m)))
                            .padding(.bottom, 10)
                            .padding(.leading, 26)
                            .background(alignment: .leading) {
                                TimelineMark(role: MomentRole(rawValue: m.role) ?? .event,
                                             first: m.id == n.moments.first?.id, last: m.id == n.moments.last?.id)
                            }
                        }
                    }
                }
                .frame(maxHeight: .infinity)
                .overlay {
                    if n.moments.isEmpty {
                        ContentUnavailableView("No moments yet", systemImage: "rectangle.stack",
                                               description: Text("Add the moments that show this: from a clip's transcript or pictures in the Library, a stretch you mark while watching, or a video's cards (right-click › Add to Narrative)."))
                    }
                }
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .padding(14)
        .task(id: model.revision) { await load() }
        .sheet(item: $preview) { PreviewSheet(clip: $0) }
    }

    private func suggestionStrip(_ n: Narrative) -> some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(n.status == "suggested"
                     ? "Suggested\(n.suggestedBy.map { " by \($0)" } ?? "")"
                     : "Dismissed. It's remembered so it isn't suggested again.").font(.callout.weight(.medium))
                if let reason = n.reason, !reason.isEmpty {
                    Text(reason).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 10)
            if n.status == "suggested" {
                Button("Dismiss") { Task { await model.perform("narratives.dismiss", ["id": narrativeID], as: Nothing.self) } }
            }
            // Not the Return key's action: a suggestion can be open without
            // anyone having chosen it.
            Button("Keep") { Task { await model.perform("narratives.keep", ["id": narrativeID], as: Nothing.self) } }
                .buttonStyle(.borderedProminent)
        }
        .padding(10)
        .background(.quaternary.opacity(0.5), in: .rect(cornerRadius: 8))
    }

    private func rolePicker(_ m: NarrativeMoment) -> some View {
        let role = MomentRole(rawValue: m.role) ?? .event
        return Menu {
            ForEach(MomentRole.allCases) { r in
                Button { Task { await setRole(m, r) } } label: {
                    Label("\(r.title): \(r.help.lowercased())", systemImage: r.icon)
                }
            }
        } label: {
            Text(role.title).font(.caption.weight(.semibold))
        }
        // The plain button style is what lets the label keep its color.
        .menuStyle(.button).buttonStyle(.plain).fixedSize()
        .foregroundStyle(role.color)
        .help(role.help)
    }

    private func momentCount(_ n: Narrative) -> String {
        let turns = n.moments.filter { $0.role == "turn" }.count
        return "\(n.moments.count) moment\(n.moments.count == 1 ? "" : "s"), in filming order"
            + (turns > 0 ? " · \(turns) turn\(turns == 1 ? "" : "s")" : "")
    }

    private func load() async {
        do {
            let n = try await model.engine.call("narratives.get", ["id": narrativeID], as: Narrative.self)
            if narrative == nil { title = n.title; meaning = n.meaning ?? "" }
            narrative = n
        } catch { model.alert = error.localizedDescription }
    }

    private func save() async {
        guard let n = narrative, title != n.title || meaning != (n.meaning ?? "") else { return }
        await model.perform("narratives.update", ["id": narrativeID, "title": title, "meaning": meaning], as: Nothing.self)
    }

    private func setRole(_ m: NarrativeMoment, _ r: MomentRole) async {
        guard r.rawValue != m.role else { return }
        if await model.perform("narratives.set_moment", ["id": narrativeID, "n": m.n, "role": r.rawValue], as: Nothing.self) != nil,
           r == .turn {
            askRevisit = true
        }
    }
}

private extension MomentRole {
    var color: Color {
        switch self {
        case .event: .secondary
        case .turn: .orange
        case .reflection: .accentColor
        }
    }
}

/// A moment's place on the line down the side of a narrative: a dot, larger
/// for a turn and hollow for a reflection, joined to the ones around it.
private struct TimelineMark: View {
    let role: MomentRole
    let first: Bool
    let last: Bool
    private let dotCenter: CGFloat = 12   // level with the role's name

    var body: some View {
        let size: CGFloat = role == .turn ? 13 : 9
        ZStack(alignment: .top) {
            VStack(spacing: 0) {
                Rectangle().fill(.tertiary).opacity(first ? 0 : 1).frame(width: 1, height: dotCenter)
                Rectangle().fill(.tertiary).opacity(last ? 0 : 1).frame(width: 1)
            }
            Circle().fill(role == .reflection ? AnyShapeStyle(.background) : AnyShapeStyle(role.color))
                .overlay { if role == .reflection { Circle().strokeBorder(role.color, lineWidth: 2) } }
                .frame(width: size, height: size)
                .offset(y: dotCenter - size / 2)
        }
        .frame(width: 14)
        .accessibilityHidden(true)
    }
}

/// "Add to Narrative" for anything that can be a moment (same forms as
/// AddToVideoMenu): a transcript line, a described frame, or a stretch.
struct AddToNarrativeMenu<Label: View>: View {
    @Environment(AppModel.self) private var model
    let items: () -> [Any]
    @ViewBuilder let label: () -> Label
    @State private var narratives: [NarrativeSummary] = []

    var body: some View {
        Menu {
            let kept = narratives.filter { $0.status == "kept" }
            if kept.isEmpty {
                Text("No narratives yet — make one in Narratives")
            }
            ForEach(kept) { n in
                Button(n.title) { Task { await add(to: n) } }
            }
        } label: { label() }
        .menuIndicator(.hidden)
        .fixedSize()
        .task(id: model.revision) {
            narratives = (try? await model.engine.call("narratives.list", as: [NarrativeSummary].self)) ?? narratives
        }
    }

    private func add(to n: NarrativeSummary) async {
        guard let added = await model.perform("narratives.add_moments", ["id": n.id, "items": items()], as: Int.self) else { return }
        model.notice = added == 0 ? "Already in “\(n.title)”." : "Added to “\(n.title)”."
    }
}
