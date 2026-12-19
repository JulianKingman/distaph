// Narratives (specs/12-stories.md): a meaning running through events, with
// the moments that are evidence for it. Unordered: shown in filming order.
// Each moment is an event, a turn (where the meaning shifts) or a reflection.

import SwiftUI

struct NarrativesView: View {
    @Environment(AppModel.self) private var model
    @State private var narratives: [NarrativeSummary] = []
    @State private var selected: String?
    @State private var creating = false
    @State private var newTitle = ""
    @State private var confirmDelete: NarrativeSummary?
    @State private var showDismissed = false

    var body: some View {
        HSplitView {
            List(selection: $selected) {
                let suggested = narratives.filter { $0.status == "suggested" }
                if !suggested.isEmpty {
                    Section("Suggested") {
                        ForEach(suggested) { row($0) }
                    }
                }
                Section(suggested.isEmpty ? "" : "Narratives") {
                    ForEach(narratives.filter { $0.status == "kept" }) { row($0) }
                }
                let dismissed = narratives.filter { $0.status == "dismissed" }
                if !dismissed.isEmpty {
                    Section(isExpanded: $showDismissed) {
                        ForEach(dismissed) { row($0) }
                    } header: { Text("Dismissed (\(dismissed.count))") }
                }
            }
            .listStyle(.sidebar)
            .frame(minWidth: 200, idealWidth: 240, maxWidth: 320)
            .safeAreaInset(edge: .bottom) {
                Button { creating = true } label: { Label("New Narrative", systemImage: "plus") }
                    .buttonStyle(.borderless).padding(8).frame(maxWidth: .infinity, alignment: .leading)
            }
            Group {
                if let selected {
                    NarrativeEditor(narrativeID: selected).id(selected)
                } else {
                    ContentUnavailableView("No narrative selected", systemImage: "point.3.connected.trianglepath.dotted",
                                           description: Text("A narrative is a meaning running through events, like building the charango, which later comes to mean something about patience. Make one, then add moments to it from the Library or a video."))
                }
            }
            .frame(minWidth: 520, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Narratives")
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
                    await model.perform("narratives.delete", ["id": n.id], as: Nothing.self)
                    if selected == n.id { selected = nil }
                }
            }
        } message: { n in
            Text(n.stories > 0
                 ? "Its list of moments is deleted. The \(n.stories == 1 ? "story" : "\(n.stories) stories") that drew on it stay. No footage is touched."
                 : "Only its list of moments is deleted. No footage is touched.")
        }
    }

    private func row(_ n: NarrativeSummary) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(n.title).foregroundStyle(n.status == "dismissed" ? .secondary : .primary)
            Text(summary(n)).font(.caption).foregroundStyle(.secondary)
        }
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
        do { narratives = try await model.engine.call("narratives.list", as: [NarrativeSummary].self) }
        catch { model.alert = error.localizedDescription }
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

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let n = narrative {
                TextField("Title", text: $title).font(.title2.bold()).textFieldStyle(.plain)
                    .onSubmit { Task { await save() } }
                if n.status != "kept" { suggestionBanner(n) }
                VStack(alignment: .leading, spacing: 4) {
                    Text("What it means").font(.caption.bold()).foregroundStyle(.secondary)
                    TextField("What these events mean, as of now", text: $meaning, axis: .vertical)
                        .lineLimit(2...8).textFieldStyle(.roundedBorder)
                        .focused($meaningFocused)
                        .onSubmit { Task { await save() } }
                        .onChange(of: meaningFocused) { _, focused in if !focused { Task { await save() } } }
                }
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
                List {
                    ForEach(n.moments) { m in
                        MomentCard(item: m, play: { from in
                            preview = PreviewClip(id: m.clipId, title: m.title, start: from)
                        }, remove: {
                            Task { await model.perform("narratives.remove_moment", ["id": narrativeID, "n": m.n], as: Nothing.self) }
                        }, removeHelp: "Take out of the narrative", extra: AnyView(rolePicker(m)))
                    }
                }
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

    @ViewBuilder
    private func suggestionBanner(_ n: Narrative) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Label(n.status == "suggested"
                  ? "Suggested\(n.suggestedBy.map { " by \($0)" } ?? "")"
                  : "Dismissed. It's remembered so it isn't suggested again.",
                  systemImage: "sparkles").font(.callout.bold())
            if let reason = n.reason, !reason.isEmpty { Text(reason).font(.callout) }
            HStack {
                Button("Keep") { Task { await model.perform("narratives.keep", ["id": narrativeID], as: Nothing.self) } }
                    .keyboardShortcut(.defaultAction)
                if n.status == "suggested" {
                    Button("Dismiss") { Task { await model.perform("narratives.dismiss", ["id": narrativeID], as: Nothing.self) } }
                }
            }
        }
        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
        .background(.yellow.opacity(0.12), in: .rect(cornerRadius: 8))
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
            Label(role.title, systemImage: role.icon).font(.caption)
        }
        .menuStyle(.borderlessButton).fixedSize()
        .foregroundStyle(role == .turn ? Color.orange : role == .reflection ? Color.accentColor : Color.secondary)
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
