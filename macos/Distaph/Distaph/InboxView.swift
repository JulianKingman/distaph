// The Inbox: everything that needs a decision from you. New footage grouped
// into shoots (file each into one or more projects), clips with no date,
// possible duplicates, and identical copies.

import AVKit
import SwiftUI

struct InboxView: View {
    @Environment(AppModel.self) private var model
    @State private var data: InboxData?
    @State private var loading = false
    @State private var preview: PreviewClip?
    /// A shoot being filed, and the ones after it: once it has left the
    /// list, the cursor goes to the next one's project field.
    @State private var leaving: (shoot: String, next: [String])?
    /// The shoot whose project field should take the cursor.
    @State private var focusShoot: String?

    var body: some View {
        Group {
            if let data {
                if data.count == 0 {
                    ContentUnavailableView("Nothing to decide",
                                           systemImage: "tray",
                                           description: Text("New footage shows up here once Distaph has found it. Drop a folder on the window, or add a source in Settings."))
                } else {
                    ScrollViewReader { proxy in
                        ScrollView {
                            LazyVStack(alignment: .leading, spacing: 18) {
                                if !data.dupes.isEmpty {
                                    Header(title: "Possible duplicates", detail: "Same length, frames that look alike. Watch both, then decide.")
                                    ForEach(data.dupes) { DupeCard(item: $0) }
                                }
                                if !data.copies.isEmpty {
                                    Header(title: "Identical copies", detail: "The same file in more than one place.")
                                    ForEach(data.copies) { CopiesCard(item: $0) }
                                }
                                if !data.shoots.isEmpty {
                                    Header(title: "New footage", detail: "Grouped by folder and day. File each shoot into one or more projects.")
                                    ForEach(data.shoots) { s in
                                        ShootCard(shoot: s, preview: $preview, takeFocus: focusBinding(s.id),
                                                  willLeave: { willLeave(s.id) }, stayed: { leaving = nil })
                                    }
                                }
                                if !data.undated.isEmpty {
                                    Header(title: "No date", detail: "Distaph couldn't tell when these were filmed.")
                                    ForEach(data.undated) { UndatedCard(item: $0, preview: $preview) }
                                }
                            }
                            .padding(20)
                        }
                        .onChange(of: focusShoot) {
                            if let id = focusShoot { proxy.scrollTo(id, anchor: .top) }
                        }
                    }
                }
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .navigationTitle("Inbox")
        .task(id: model.revision) { await load() }
        .sheet(item: $preview) { PreviewSheet(clip: $0) }
    }

    private func load() async {
        do { data = try await model.engine.call("inbox.items", as: InboxData.self) }
        catch { model.alert = error.localizedDescription }
        advance()
    }

    private func willLeave(_ id: String) {
        guard let shoots = data?.shoots, let i = shoots.firstIndex(where: { $0.id == id }) else { return }
        leaving = (id, shoots[(i + 1)...].map(\.id))
    }

    /// Move on once the filed shoot is gone from the list (a refresh for
    /// something else can come first).
    private func advance() {
        guard let l = leaving, let shoots = data?.shoots, !shoots.contains(where: { $0.id == l.shoot }) else { return }
        leaving = nil
        focusShoot = l.next.first { id in shoots.contains { $0.id == id } }
    }

    private func focusBinding(_ id: String) -> Binding<Bool> {
        Binding { focusShoot == id } set: { if !$0, focusShoot == id { focusShoot = nil } }
    }
}

struct PreviewClip: Identifiable {
    let id: String  // the clip
    let title: String
    var start: Double = 0
}

/// A clip opened from the Inbox: the same panel as the Library's (player,
/// details, transcript, what's in the picture, projects), in a window.
struct PreviewSheet: View {
    let clip: PreviewClip
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text(clip.title).font(.headline).lineLimit(1).truncationMode(.middle)
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
            .padding(10)
            ClipDetailView(clipID: clip.id, startAt: clip.start, inSheet: true) { dismiss() }
        }
        .frame(minWidth: 760, idealWidth: 820, minHeight: 680, idealHeight: 820)
    }
}

private struct Header: View {
    let title: String
    let detail: String
    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.title2.bold())
            Text(detail).foregroundStyle(.secondary)
        }.padding(.top, 6)
    }
}

private struct Card<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 12) { content }
            .padding(14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.background.secondary, in: .rect(cornerRadius: 10))
    }
}

// MARK: Shoots

struct ShootCard: View {
    @Environment(AppModel.self) private var model
    let shoot: Shoot
    @Binding var preview: PreviewClip?
    /// Set to put the cursor in this card's project field.
    @Binding var takeFocus: Bool
    /// Called before this shoot is filed (or marked No Project), and if that fails.
    let willLeave: () -> Void
    let stayed: () -> Void
    @State private var picks: [ProjectPick] = []
    @State private var seeded = false
    @State private var returnFiles = false
    @State private var working = false
    @State private var hovered: (id: String, t: Double)?

    var body: some View {
        Card {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.headline)
                    Text([title == shoot.folderLabel ? nil : shoot.folderLabel,
                          shoot.day.map { Fmt.day($0) } ?? "No date", shoot.source,
                          "\(shoot.clips.count) clip\(shoot.clips.count == 1 ? "" : "s")",
                          Fmt.duration(shoot.clips.compactMap(\.durationS).reduce(0, +))]
                        .compactMap { $0 }.joined(separator: " · "))
                        .font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Button { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: shoot.folder)]) } label: {
                    Image(systemName: "folder")
                }.buttonStyle(.borderless).help(shoot.folder)
            }
            HStack(alignment: .top, spacing: 16) {
                ScrollView(.horizontal) {
                    HStack(spacing: 8) {
                        ForEach(shoot.clips) { c in
                            Button { open(c, at: hovered?.id == c.id ? hovered!.t : 0) } label: {
                                VStack(alignment: .leading, spacing: 2) {
                                    Thumb(path: c.thumb, available: c.available, width: 150,
                                          scrub: Scrub(duration: c.durationS ?? 0)) { t in
                                        hovered = t.map { (c.id, $0) } ?? (hovered?.id == c.id ? nil : hovered)
                                    }
                                    Text(c.name ?? (c.path as NSString).lastPathComponent).font(.caption).lineLimit(1).frame(width: 150, alignment: .leading)
                                    Text(Fmt.duration(c.durationS)).font(.caption2).foregroundStyle(.secondary)
                                }
                            }.buttonStyle(.plain)
                            .contextMenu {
                                Button("Move to Trash…") { Task { await model.askDelete([c.id]) } }
                            }
                        }
                    }
                }
                .frame(width: CGFloat(min(shoot.clips.count, 3)) * 158 - 8)
                summary.frame(maxWidth: .infinity, alignment: .leading)
            }
            Reel(clips: shoot.clips.map { Reel.Item(id: $0.id, thumb: $0.thumb, duration: $0.durationS ?? 0) }) { id, t in
                if let c = shoot.clips.first(where: { $0.id == id }) { open(c, at: t) }
            }
            if shoot.waitingForSuggestion {
                Label("Process to get project suggestions — or choose yourself.", systemImage: "sparkles")
                    .font(.callout).foregroundStyle(.secondary)
            }
            HStack(alignment: .top, spacing: 10) {
                Text("Projects").foregroundStyle(.secondary).padding(.top, 6)
                VStack(alignment: .leading, spacing: 6) {
                    ProjectField(picks: $picks, onCommit: { if !picks.isEmpty, !working { Task { await file() } } },
                                 commitReady: $returnFiles, takeFocus: $takeFocus)
                    let chosen = Set(picks.map(\.id))
                    let rest = suggestions.filter { !chosen.contains($0.id) }
                    if !rest.isEmpty {
                        SuggestionLinks(items: rest) { p in picks.append(p) }
                    }
                }
            }
            HStack {
                Button { Task { await model.askDelete(shoot.clips.map(\.id)) } } label: {
                    Image(systemName: "trash")
                }
                .disabled(working)
                .help(shoot.clips.count == 1 ? "Move this clip's footage to the Trash"
                      : "Move these \(shoot.clips.count) clips' footage to the Trash")
                Spacer()
                Button("No Project") { Task { await noProject() } }
                    .disabled(working)
                    .help("None of the projects fit: take it out of the Inbox without filing it")
                Button { Task { await file() } } label: {
                    HStack(spacing: 5) {
                        Text("File")
                        // Return in the project field files: say so on the button.
                        if returnFiles && !picks.isEmpty { Image(systemName: "return") }
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(picks.isEmpty || working)
                .help("File \(shoot.clips.count == 1 ? "this clip" : "these \(shoot.clips.count) clips") in the projects above (Return in the field)")
            }
        }
        .onAppear {
            guard !seeded else { return }
            seeded = true
            if let first = suggestions.first { picks = [first.pick] }
        }
    }

    private var suggestions: [SuggestionLinks.Item] {
        shoot.suggested.map { s in
            let pick = s.isNew ? ProjectPick(title: s.title, parent: model.existingParent(of: s.project))
                               : .existing(s.project)
            return SuggestionLinks.Item(pick: pick, label: model.pickLabel(pick), reason: s.reason, nearby: s.nearby)
        }
    }

    /// One clip: what it's about. Several: the folder (each clip's summary
    /// is listed beside the thumbnails).
    private var title: String {
        shoot.clips.count == 1 ? (shoot.clips[0].about ?? shoot.folderLabel) : shoot.folderLabel
    }

    @ViewBuilder
    private var summary: some View {
        if shoot.clips.allSatisfy({ $0.about == nil }) {
            Text("No summary yet: Process makes one from what's said and shown.")
                .font(.callout).foregroundStyle(.secondary)
        } else if shoot.clips.count == 1, let c = shoot.clips.first {
            ClipSummaryText(said: c.said, shows: c.shows, lineLimit: 3).font(.callout)
        } else {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(shoot.clips.prefix(4)) { c in
                    (Text(c.about ?? c.name ?? "").bold() + Text(c.said.map { "  " + $0 } ?? c.shows.map { "  " + $0 } ?? ""))
                        .lineLimit(1)
                }
                if shoot.clips.count > 4 {
                    Text("and \(shoot.clips.count - 4) more").foregroundStyle(.secondary)
                }
            }.font(.callout)
        }
    }

    private func open(_ c: ClipCard, at t: Double) {
        preview = PreviewClip(id: c.id, title: c.about ?? c.name ?? c.path, start: t)
    }

    private func file() async {
        await assign(picks.compactMap(\.slug), picks.filter(\.isNew).map(\.newSpec))
    }

    private func assign(_ projects: [String], _ new: [[String: Any]]) async {
        working = true
        defer { working = false }
        willLeave()
        if await model.perform("inbox.assign", ["clip_ids": shoot.clips.map(\.id), "projects": projects,
                                                "new_projects": new], as: AssignResult.self) == nil { stayed() }
    }

    private func noProject() async {
        working = true
        defer { working = false }
        willLeave()
        if await model.perform("inbox.no_project", ["clip_ids": shoot.clips.map(\.id)], as: Nothing.self) == nil { stayed() }
    }
}

// MARK: Undated

struct UndatedCard: View {
    @Environment(AppModel.self) private var model
    let item: UndatedItem
    @Binding var preview: PreviewClip?
    @State private var date = Date()
    @State private var hoverTime: Double?

    var body: some View {
        Card {
            HStack(alignment: .top, spacing: 14) {
                Button { preview = PreviewClip(id: item.clip.id, title: item.clip.name ?? "", start: hoverTime ?? 0) } label: {
                    Thumb(path: item.clip.thumb, available: item.clip.available, width: 180,
                          scrub: Scrub(duration: item.clip.durationS ?? 0)) { hoverTime = $0 }
                }.buttonStyle(.plain)
                VStack(alignment: .leading, spacing: 8) {
                    Text(item.clip.name ?? (item.clip.path as NSString).lastPathComponent).font(.headline)
                    Text(item.clip.path).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    ForEach(item.suggestions, id: \.self) { s in
                        Button { Task { await set(s.date) } } label: {
                            Text(Fmt.day(s.date)).bold() + Text("  " + s.why).foregroundStyle(.secondary)
                        }
                    }
                    HStack {
                        DatePicker("Filmed on", selection: $date, displayedComponents: .date).fixedSize()
                        Button("Set Date") { Task { await set(Self.iso(date)) } }
                    }
                }
            }
        }
    }

    static func iso(_ d: Date) -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        f.locale = Locale(identifier: "en_US_POSIX")
        return f.string(from: d)
    }

    private func set(_ date: String) async {
        await model.perform("inbox.set_date", ["clip_ids": [item.clip.id], "date": date], as: Nothing.self)
    }
}

// MARK: Duplicates

struct DupeCard: View {
    @Environment(AppModel.self) private var model
    let item: DupeItem
    @State private var left = ClipPlayer()
    @State private var right = ClipPlayer()
    @State private var confirmKeep: CompareCard?
    @State private var working = false

    var body: some View {
        Card {
            HStack(alignment: .top, spacing: 12) {
                side(item.a, left)
                side(item.b, right)
            }
            HStack {
                Button("Play Both") {
                    left.play(from: 0); right.play(from: 0)
                }.disabled(!item.a.available || !item.b.available)
                Text(String(format: "Frames differ by %.1f (0 is identical)", item.distance))
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("They're Different") {
                    Task { await model.perform("inbox.dupe_different", ["a": item.a.id, "b": item.b.id], as: Nothing.self) }
                }
                Button("Keep Left") { confirmKeep = item.a }
                    .disabled(!item.b.inVideos.isEmpty).help(item.b.inVideos.isEmpty ? "" : "The right one is used in a video")
                Button("Keep Right") { confirmKeep = item.b }
                    .disabled(!item.a.inVideos.isEmpty).help(item.a.inVideos.isEmpty ? "" : "The left one is used in a video")
            }
            .disabled(working)
        }
        .onAppear {
            if item.a.available { left.load(item.a.path) }
            if item.b.available { right.load(item.b.path) }
        }
        .onDisappear { left.player.pause(); right.player.pause() }
        .confirmationDialog("Move the other one to the Trash?", isPresented: Binding(
            get: { confirmKeep != nil }, set: { if !$0 { confirmKeep = nil } }), presenting: confirmKeep) { keep in
            let other = keep.id == item.a.id ? item.b : item.a
            Button("Move \((other.path as NSString).lastPathComponent) to the Trash", role: .destructive) {
                Task { await keepOne(keep) }
            }
        } message: { keep in
            let other = keep.id == item.a.id ? item.b : item.a
            Text("Distaph keeps \((keep.path as NSString).lastPathComponent) and moves \(other.path) to the Trash. Its projects carry over to the one you keep. You can take it back out of the Trash.")
        }
    }

    @ViewBuilder
    private func side(_ c: CompareCard, _ p: ClipPlayer) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if c.available {
                PlayerView(player: p.player).aspectRatio(16 / 9, contentMode: .fit)
            } else {
                Thumb(path: c.thumb, available: false, width: 320)
            }
            Text((c.path as NSString).lastPathComponent).font(.headline).lineLimit(1)
            Text(c.path).font(.caption).foregroundStyle(.secondary).lineLimit(2).truncationMode(.middle)
            Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 2) {
                row("Size", Fmt.bytes(c.sizeBytes))
                row("Picture", [c.width.map { "\($0)×\(c.height ?? 0)" }, c.codec, c.fps.map { String(format: "%.2f fps", $0) }].compactMap { $0 }.joined(separator: " · "))
                row("Length", Fmt.duration(c.durationS))
                row("Filmed", Fmt.day(c.captureDate))
                row("Projects", c.projects.isEmpty ? "—" : c.projects.map { model.projectPath($0) }.joined(separator: ", "))
                if !c.inVideos.isEmpty { row("In videos", c.inVideos.joined(separator: ", ")) }
            }.font(.caption)
        }
        .frame(maxWidth: .infinity)
    }

    private func row(_ k: String, _ v: String) -> some View {
        GridRow {
            Text(k).foregroundStyle(.secondary)
            Text(v)
        }
    }

    private func keepOne(_ keep: CompareCard) async {
        working = true
        defer { working = false }
        left.player.pause(); right.player.pause()
        if let r = await model.perform("inbox.dupe_same", ["a": item.a.id, "b": item.b.id, "keep": keep.id], as: DupeResult.self),
           !r.trashed.isEmpty {
            model.notice = "Moved \(r.trashed.count) file\(r.trashed.count == 1 ? "" : "s") to the Trash."
        }
    }
}

// MARK: Identical copies

struct CopiesCard: View {
    @Environment(AppModel.self) private var model
    let item: CopiesItem
    @State private var confirmKeep: String?

    var body: some View {
        Card {
            HStack(alignment: .top, spacing: 14) {
                Thumb(path: item.clip.thumb, available: item.clip.available, width: 160,
                      scrub: Scrub(duration: item.clip.durationS ?? 0))
                VStack(alignment: .leading, spacing: 6) {
                    Text("\(item.files.count) copies · \(Fmt.bytes(item.clip.sizeBytes)) each").font(.headline)
                    ForEach(item.files, id: \.path) { f in
                        HStack {
                            Image(systemName: f.available ? "doc" : "externaldrive.badge.xmark")
                            Text(f.path).font(.callout).lineLimit(1).truncationMode(.middle)
                            Spacer()
                            Button("Keep This One") { confirmKeep = f.path }
                                .disabled(!item.files.allSatisfy(\.available))
                        }
                    }
                    if !item.files.allSatisfy(\.available) {
                        Text("Connect every copy's drive to remove copies — Distaph reads each one in full first to be sure they're identical.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    HStack {
                        Spacer()
                        Button("Keep Every Copy") {
                            Task { await model.perform("inbox.copies_keep_all", ["clip_id": item.clip.id], as: Nothing.self) }
                        }.help("For backups you keep on purpose.")
                    }
                }
            }
        }
        .confirmationDialog("Move the other copies to the Trash?", isPresented: Binding(
            get: { confirmKeep != nil }, set: { if !$0 { confirmKeep = nil } }), presenting: confirmKeep) { keep in
            Button("Move \(item.files.count - 1) to the Trash", role: .destructive) { Task { await keepOne(keep) } }
        } message: { keep in
            Text("Distaph keeps \(keep), reads every copy in full to confirm they're identical, then moves the others to the Trash.")
        }
    }

    private func keepOne(_ path: String) async {
        guard let r = await model.perform("inbox.copies_keep", ["clip_id": item.clip.id, "keep_path": path], as: CopiesResult.self) else { return }
        if !r.notIdentical.isEmpty {
            model.alert = "These weren't identical after all, so they were left alone:\n" + r.notIdentical.joined(separator: "\n")
        } else {
            model.notice = "Moved \(r.trashed.count) cop\(r.trashed.count == 1 ? "y" : "ies") to the Trash."
        }
    }
}

// MARK: Layout

/// Lays children out in rows, wrapping when a row is full.
struct FlowLayout: Layout {
    var spacing: CGFloat = 8

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, rowH: CGFloat = 0, maxX: CGFloat = 0
        for s in subviews {
            let sz = s.sizeThatFits(.unspecified)
            if x > 0, x + sz.width > width { x = 0; y += rowH + spacing; rowH = 0 }
            x += sz.width + spacing
            maxX = max(maxX, x - spacing)
            rowH = max(rowH, sz.height)
        }
        return CGSize(width: maxX, height: y + rowH)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, rowH: CGFloat = 0
        for s in subviews {
            let sz = s.sizeThatFits(.unspecified)
            if x > bounds.minX, x + sz.width > bounds.maxX { x = bounds.minX; y += rowH + spacing; rowH = 0 }
            s.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(sz))
            x += sz.width + spacing
            rowH = max(rowH, sz.height)
        }
    }
}
