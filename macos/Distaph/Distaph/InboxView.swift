// The Inbox: everything that needs a decision from you. New footage grouped
// by take, with one bar to file whatever is ticked (specs/21-tick-and-tag.md),
// clips with no date, possible duplicates, and identical copies.

import AVKit
import SwiftUI

struct InboxView: View {
    @Environment(AppModel.self) private var model
    @State private var data: InboxData?
    @State private var preview: PreviewClip?
    /// New footage the tagging bar at the bottom acts on (clip ids).
    @State private var ticked: Set<String> = []
    /// Projects in the tagging bar, and suggested ones taken out of it by hand
    /// (so ticking something else doesn't bring them back).
    @State private var picks: [ProjectPick] = []
    @State private var removed: Set<String> = []
    /// True once the projects in the bar were changed by hand.
    @State private var chosen = false
    /// Clips being filed or deleted, and all the new footage from their group
    /// on, in order: once they have left the list, the next is ticked.
    @State private var leaving: (clips: Set<String>, following: [String])?
    /// The group ticked for you last, and what was to come after it. The rest
    /// of a part-filed group can sit further down (groups are in the order they
    /// were filmed); this is how the ones in between still get their turn.
    @State private var walk: (clips: [String], following: [String])?
    /// The group to scroll to.
    @State private var scrollTo: String?
    @State private var takeFocus = false

    var body: some View {
        Group {
            if let data {
                if data.count == 0 {
                    ContentUnavailableView("Nothing to decide",
                                           systemImage: "tray",
                                           description: Text("New footage shows up here once Distaph has found it. Drop a folder on the window, or add a source in Settings."))
                } else {
                    ScrollViewReader { proxy in
                        ScrollView { list(data).padding(20) }
                            .onChange(of: scrollTo) {
                                if let id = scrollTo { proxy.scrollTo(id, anchor: .top); scrollTo = nil }
                            }
                    }
                    .safeAreaInset(edge: .bottom, spacing: 0) {
                        if !data.shoots.isEmpty {
                            TaggingBar(clips: tickedClips, groups: data.shoots.filter { !ticked.isDisjoint(with: $0.clipIDs) },
                                       picks: Binding { picks } set: { changePicks($0) },
                                       takeFocus: $takeFocus, willLeave: willLeave)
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

    private func list(_ data: InboxData) -> some View {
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
                Header(title: "New footage", detail: "Tick the clips that belong together, then choose their projects below.")
                ForEach(Array(data.shoots.enumerated()), id: \.element.id) { i, s in
                    VStack(alignment: .leading, spacing: 10) {
                        if i == 0 || !s.sameDay(as: data.shoots[i - 1]) {
                            dayHeader(data.shoots.filter { $0.sameDay(as: s) })
                        }
                        ShootCard(shoot: s, ticked: Binding { ticked } set: { tick($0) }, preview: $preview)
                    }
                }
            }
            if !data.undated.isEmpty {
                Header(title: "No date", detail: "Distaph couldn't tell when these were filmed.")
                ForEach(data.undated) { UndatedCard(item: $0, preview: $preview) }
            }
        }
    }

    /// The day and folder, with a tick box for everything from them.
    private func dayHeader(_ groups: [Shoot]) -> some View {
        let ids = Set(groups.flatMap(\.clipIDs))
        return HStack(spacing: 8) {
            TickBox(ids: ids, ticked: Binding { ticked } set: { tick($0) }, what: "everything from this day")
            Text(groups[0].day.map { Fmt.day($0) } ?? "No date").font(.title3.bold())
            Text([groups[0].folderLabel, "\(ids.count) clip\(ids.count == 1 ? "" : "s")"].joined(separator: " · "))
                .foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
        }
        .padding(.top, 4)
    }

    private var tickedClips: [ClipCard] {
        (data?.shoots ?? []).flatMap(\.clips).filter { ticked.contains($0.id) }
    }

    private func load() async {
        let first = data == nil
        do { data = try await model.engine.call("inbox.items", as: InboxData.self) }
        catch { model.alert = error.localizedDescription }
        guard let shoots = data?.shoots else { return }
        ticked.formIntersection(shoots.flatMap(\.clipIDs))
        if first, let s = shoots.first { tick(Set(s.clipIDs)) }
        advance(shoots)
    }

    /// Change the ticks, and with them the suggested project in the bar.
    private func tick(_ ids: Set<String>) {
        ticked = ids
        if !chosen { picks = guess().filter { !removed.contains($0.id) } }
    }

    /// The best suggestion, when every ticked group has the same one.
    private func guess() -> [ProjectPick] {
        let groups = (data?.shoots ?? []).filter { !ticked.isDisjoint(with: $0.clipIDs) }
        let best = groups.map { $0.suggested.first.map(model.pick) }
        guard let first = best.first ?? nil, best.allSatisfy({ $0?.id == first.id }) else { return [] }
        return [first]
    }

    private func changePicks(_ new: [ProjectPick]) {
        removed.formUnion(Set(picks.map(\.id)).subtracting(new.map(\.id)))
        picks = new
        chosen = !new.isEmpty
    }

    private func willLeave(_ ids: [String]) {
        if let walk, Set(ids).isSubset(of: walk.clips) {
            leaving = (Set(ids), walk.following)
            return
        }
        let shoots = data?.shoots ?? []
        guard let i = shoots.firstIndex(where: { !Set(ids).isDisjoint(with: $0.clipIDs) }) else { return }
        leaving = (Set(ids), shoots[i...].flatMap(\.clipIDs))
    }

    /// Once the filed clips are gone from the list (a refresh for something
    /// else can come first), tick what comes next: the rest of their group, or
    /// the group after it.
    private func advance(_ shoots: [Shoot]) {
        guard let l = leaving, l.clips.isDisjoint(with: shoots.flatMap(\.clipIDs)) else { return }
        leaving = nil
        picks = []; removed = []; chosen = false
        let next = l.following.lazy.compactMap { id in shoots.first { $0.clipIDs.contains(id) } }.first
        tick(Set(next?.clipIDs ?? []))
        walk = next.map { ($0.clipIDs, l.following) }
        if let next { scrollTo = next.id; takeFocus = true }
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

/// A tick box for some clips: ticked, empty, or a dash when only some are.
struct TickBox: View {
    let ids: Set<String>
    @Binding var ticked: Set<String>
    let what: String

    var body: some View {
        let on = ids.intersection(ticked).count
        Button { ticked = on == ids.count ? ticked.subtracting(ids) : ticked.union(ids) } label: {
            Image(systemName: on == 0 ? "square" : on == ids.count ? "checkmark.square.fill" : "minus.square.fill")
                .font(.title3)
                .foregroundStyle(on == 0 ? AnyShapeStyle(.secondary) : AnyShapeStyle(.tint))
        }
        .buttonStyle(.plain)
        .help((on == ids.count ? "Untick " : "Tick ") + what)
        .accessibilityLabel("Tick " + what)
        .accessibilityValue(on == 0 ? "not ticked" : on == ids.count ? "ticked" : "some ticked")
    }
}

/// Clips recorded at the same time (specs/21-tick-and-tag.md).
struct ShootCard: View {
    @Environment(AppModel.self) private var model
    let shoot: Shoot
    @Binding var ticked: Set<String>
    @Binding var preview: PreviewClip?
    @State private var hovered: (id: String, t: Double)?

    var body: some View {
        Card {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                TickBox(ids: Set(shoot.clipIDs), ticked: $ticked,
                        what: shoot.clips.count == 1 ? "this clip" : "these \(shoot.clips.count) clips")
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.headline)
                    Text([Fmt.time(shoot.clips.first?.captureDate),
                          "\(shoot.clips.count) clip\(shoot.clips.count == 1 ? "" : "s")",
                          Fmt.duration(shoot.clips.compactMap(\.durationS).reduce(0, +)), shoot.source]
                        .compactMap { $0 }.joined(separator: " · "))
                        .font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                if let s = shoot.suggested.first {
                    Label(model.pickLabel(model.pick(s)) + "?", systemImage: "sparkles")
                        .font(.callout).foregroundStyle(.secondary).lineLimit(1)
                        .help("Distaph's guess: " + s.reason)
                } else if shoot.waitingForSuggestion {
                    Text("No guess yet: Process makes one").font(.callout).foregroundStyle(.secondary)
                }
                Button { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: shoot.folder)]) } label: {
                    Image(systemName: "folder")
                }.buttonStyle(.borderless).help(shoot.folder)
            }
            if shoot.clips.count <= 3 {
                HStack(alignment: .top, spacing: 16) {
                    HStack(alignment: .top, spacing: 8) { ForEach(shoot.clips) { thumb($0) } }
                    summary.frame(maxWidth: .infinity, alignment: .leading)
                }
            } else {
                FlowLayout(spacing: 8) { ForEach(shoot.clips) { thumb($0) } }
                summary
            }
            Reel(clips: shoot.clips.map { Reel.Item(id: $0.id, thumb: $0.thumb, duration: $0.durationS ?? 0) }) { id, t in
                if let c = shoot.clips.first(where: { $0.id == id }) { open(c, at: t) }
            }
        }
        .overlay {
            if !ticked.isDisjoint(with: shoot.clipIDs) {
                RoundedRectangle(cornerRadius: 10).strokeBorder(.tint, lineWidth: 1.5)
            }
        }
    }

    private func thumb(_ c: ClipCard) -> some View {
        Button { open(c, at: hovered?.id == c.id ? hovered!.t : 0) } label: {
            VStack(alignment: .leading, spacing: 2) {
                Thumb(path: c.thumb, available: c.available, width: 150,
                      scrub: Scrub(duration: c.durationS ?? 0)) { t in
                    hovered = t.map { (c.id, $0) } ?? (hovered?.id == c.id ? nil : hovered)
                }
                Text(c.name ?? (c.path as NSString).lastPathComponent).font(.caption).lineLimit(1).frame(width: 150, alignment: .leading)
                Text(Fmt.duration(c.durationS)).font(.caption2).foregroundStyle(.secondary)
            }
        }
        .buttonStyle(.plain)
        .overlay(alignment: .topLeading) {
            if shoot.clips.count > 1 {
                TickBox(ids: [c.id], ticked: $ticked, what: "this clip")
                    .background(.regularMaterial, in: .rect(cornerRadius: 4))
                    .padding(5)
            }
        }
        .contextMenu {
            Button("Move to Trash…") { Task { await model.askDelete([c.id]) } }
        }
    }

    /// One clip: what it's about. Several: the same, when the first says it
    /// (each clip's summary is listed beside the thumbnails).
    private var title: String {
        shoot.clips.lazy.compactMap(\.about).first ?? shoot.folderLabel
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
}

/// The bar under the Inbox: projects for the ticked clips.
private struct TaggingBar: View {
    @Environment(AppModel.self) private var model
    let clips: [ClipCard]
    /// Groups with a ticked clip, for their suggestions.
    let groups: [Shoot]
    @Binding var picks: [ProjectPick]
    @Binding var takeFocus: Bool
    /// Called with the clips about to be filed or deleted.
    let willLeave: ([String]) -> Void
    @State private var returnFiles = false
    @State private var working = false

    private var ids: [String] { clips.map(\.id) }
    private var canFile: Bool { !clips.isEmpty && !picks.isEmpty && !working }
    private var theClips: String { clips.count == 1 ? "the ticked clip" : "the \(clips.count) ticked clips" }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .bottom, spacing: 10) {
                Text(clips.isEmpty ? "Nothing ticked" : "\(clips.count) clip\(clips.count == 1 ? "" : "s") ticked")
                    .font(.headline).monospacedDigit().padding(.bottom, 6)
                ProjectField(picks: $picks, onCommit: { if canFile { Task { await file() } } },
                             commitReady: $returnFiles, takeFocus: $takeFocus, inBar: true)
            }
            HStack(alignment: .firstTextBaseline, spacing: 10) {
                Button { Task { willLeave(ids); await model.askDelete(ids) } } label: { Image(systemName: "trash") }
                    .disabled(clips.isEmpty || working)
                    .help("Move the footage of \(theClips) to the Trash")
                if !suggestions.isEmpty {
                    SuggestionLinks(items: suggestions) { p in picks.append(p) }
                }
                Spacer(minLength: 0)
                Button("No Project") { Task { await noProject() } }
                    .disabled(clips.isEmpty || working)
                    .help("None of the projects fit: take \(theClips) out of the Inbox without filing")
                Button { Task { await file() } } label: {
                    HStack(spacing: 5) {
                        Text("File")
                        // Return in the project field files: say so on the button.
                        if returnFiles && canFile { Image(systemName: "return") }
                    }
                }
                .buttonStyle(.borderedProminent)
                .disabled(!canFile)
                .help("File \(theClips) in the projects above (Return in the field)")
            }
        }
        .padding(.horizontal, 20).padding(.vertical, 12)
        .background(.bar)
        .overlay(alignment: .top) { Divider() }
    }

    /// Every ticked group's best suggestion, then their others.
    private var suggestions: [SuggestionLinks.Item] {
        var seen = Set(picks.map(\.id))
        let all = groups.compactMap(\.suggested.first) + groups.flatMap { $0.suggested.dropFirst() }
        return all.compactMap { s in
            let pick = model.pick(s)
            guard seen.insert(pick.id).inserted else { return nil }
            return SuggestionLinks.Item(pick: pick, label: model.pickLabel(pick), reason: s.reason, nearby: s.nearby)
        }.prefix(5).map { $0 }
    }

    private func file() async {
        working = true
        defer { working = false }
        willLeave(ids)
        await model.perform("inbox.assign", ["clip_ids": ids, "projects": picks.compactMap(\.slug),
                                             "new_projects": picks.filter(\.isNew).map(\.newSpec)], as: AssignResult.self)
    }

    private func noProject() async {
        working = true
        defer { working = false }
        willLeave(ids)
        await model.perform("inbox.no_project", ["clip_ids": ids], as: Nothing.self)
    }
}

extension AppModel {
    /// A suggestion as something to put in the project field.
    func pick(_ s: Suggestion) -> ProjectPick {
        s.isNew ? ProjectPick(title: s.title, parent: existingParent(of: s.project)) : .existing(s.project)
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
