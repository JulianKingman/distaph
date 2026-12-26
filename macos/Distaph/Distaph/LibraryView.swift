// The Library: every clip, filterable by project, date and source, plus
// search by what's said or shown. Selecting a clip shows it with its
// transcript; click a line to jump there.

import SwiftUI

struct LibraryView: View {
    @Environment(AppModel.self) private var model
    @State private var page: ClipPage?
    @State private var project: String?
    @State private var untagged = false
    @State private var undated = false
    @State private var source: String?
    @State private var sort = "date"
    /// The sorts that run newest first (or Z to A); each remembers its own.
    @State private var descending: Set<String> = ["added"]
    @State private var query = ""
    @State private var searchResults: SearchResults?
    @State private var searchProblem: String?
    @State private var selected: String?
    /// Only these clips (after "Show" on a drop), until cleared.
    @State private var showing: [String]?
    @State private var startAt: Double = 0
    /// The clip and time under the mouse: a click opens the clip there.
    @State private var hovered: (id: String, t: Double)?

    private var filterKey: String { "\(model.revision)|\(project ?? "")|\(untagged)|\(undated)|\(source ?? "")|\(sortKey)|\(showing?.joined(separator: ",") ?? "")" }

    var body: some View {
        HSplitView {
            VStack(spacing: 0) {
                filters
                Divider()
                if !query.isEmpty, searchResults != nil || searchProblem != nil {
                    searchList
                } else {
                    sortHeader
                    Divider()
                    grid
                        .focusable()
                        .focusEffectDisabled()
                        .onDeleteCommand {
                            if let id = selected { Task { await model.askDelete([id]) { if selected == id { selected = nil } } } }
                        }
                }
            }
            .frame(minWidth: 420)
            if let selected {
                ClipDetailView(clipID: selected, startAt: startAt) { self.selected = nil }
                    .id("\(selected)@\(startAt)")  // a new start point reopens it there
                    .frame(minWidth: 380, idealWidth: 460)
            }
        }
        .navigationTitle("Library")
        .searchable(text: $query, prompt: "Search what's said or shown")
        .onSubmit(of: .search) { Task { await search() } }
        .onChange(of: query) { if query.isEmpty { searchResults = nil; searchProblem = nil } }
        .task(id: filterKey) { await load() }
        .onAppear {
            if let p = model.libraryProjectFilter { project = p; model.libraryProjectFilter = nil }
            takeShowIDs()
        }
        .onChange(of: model.libraryShowIDs) { takeShowIDs() }
    }

    private func takeShowIDs() {
        guard let ids = model.libraryShowIDs else { return }
        model.libraryShowIDs = nil
        project = nil; source = nil; untagged = false; undated = false; query = ""
        showing = ids
        selected = ids.count == 1 ? ids[0] : nil
    }

    private var filters: some View {
        HStack(spacing: 10) {
            if let showing {
                HStack(spacing: 4) {
                    Text(showing.count == 1 ? "The clip you dropped" : "The \(showing.count) clips you dropped")
                    Button { self.showing = nil } label: { Image(systemName: "xmark.circle.fill") }
                        .buttonStyle(.plain).help("Show every clip")
                }
                .padding(.horizontal, 8).padding(.vertical, 3)
                .background(.tint.opacity(0.15), in: .capsule)
            }
            Picker("Project", selection: $project) {
                Text("All projects").tag(String?.none)
                ForEach(model.projects) { p in
                    Text(String(repeating: "   ", count: p.depth) + p.title).tag(Optional(p.slug))
                }
            }.frame(maxWidth: 240)
            Picker("Source", selection: $source) {
                Text("All sources").tag(String?.none)
                ForEach(model.status?.stats.sources ?? []) { s in Text(s.name).tag(Optional(s.path)) }
            }.frame(maxWidth: 200)
            Toggle("In no project", isOn: $untagged)
            Toggle("No date", isOn: $undated)
            Spacer()
            if let page { Text("\(page.total) clips").foregroundStyle(.secondary).monospacedDigit() }
        }
        .labelsHidden()
        .padding(10)
    }

    /// What the engine calls this sort and direction (SORTS in library.py).
    private var sortKey: String {
        let down = descending.contains(sort)
        if sort == "added" { return down ? "added" : "added_asc" }
        return down ? sort + "_desc" : sort
    }

    /// Column headings as in Finder: click one to sort by it, click it again to
    /// reverse the order. The arrow points up for oldest first or A to Z.
    private var sortHeader: some View {
        HStack(spacing: 0) {
            sortColumn("Name", "name")
            Divider()
            sortColumn("Date filmed", "date")
            Divider()
            sortColumn("Date added", "added")
        }
        .frame(height: 24)
    }

    private func sortColumn(_ title: String, _ column: String) -> some View {
        let active = sort == column
        let down = descending.contains(column)
        let order = column == "name" ? (down ? "Z to A" : "A to Z") : (down ? "Newest first" : "Oldest first")
        return Button {
            if !active { sort = column }
            else if down { descending.remove(column) }
            else { descending.insert(column) }
        } label: {
            HStack {
                Text(title).fontWeight(active ? .semibold : .regular)
                Spacer()
                if active { Image(systemName: down ? "chevron.down" : "chevron.up").imageScale(.small) }
            }
            .font(.subheadline)
            .foregroundStyle(active ? .primary : .secondary)
            .lineLimit(1)
            .padding(.horizontal, 10)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(.rect)
        }
        .buttonStyle(.plain)
        .help(active ? "\(order). Click to reverse." : "Sort by \(title.lowercased())")
        .accessibilityLabel("Sort by \(title.lowercased())")
        .accessibilityValue(active ? order : "")
        .accessibilityAddTraits(active ? .isSelected : [])
    }

    private var grid: some View {
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 170), spacing: 12)], spacing: 14) {
                ForEach(page?.clips ?? []) { c in
                    Button { startAt = hovered?.id == c.id ? hovered!.t : 0; selected = c.id } label: {
                        VStack(alignment: .leading, spacing: 3) {
                            Thumb(path: c.thumb, available: c.available, width: 170,
                                  scrub: Scrub(duration: c.durationS ?? 0)) { t in
                                hovered = t.map { (c.id, $0) } ?? (hovered?.id == c.id ? nil : hovered)
                            }
                                .overlay(alignment: .bottomTrailing) {
                                    Text(Fmt.duration(c.durationS)).font(.caption2.monospacedDigit())
                                        .padding(.horizontal, 4).background(.black.opacity(0.6), in: .rect(cornerRadius: 3))
                                        .foregroundStyle(.white).padding(4)
                                }
                                .overlay {
                                    if selected == c.id { RoundedRectangle(cornerRadius: 6).strokeBorder(.tint, lineWidth: 3) }
                                }
                            Text((sort == "name" ? nil : c.about) ?? c.name ?? (c.path as NSString).lastPathComponent).font(.caption).lineLimit(1)
                            Text(sort == "added" ? "Added \(Fmt.day(c.ingestedAt))" : Fmt.day(c.captureDate)).font(.caption2).foregroundStyle(.secondary)
                        }
                        .frame(width: 170)
                    }
                    .buttonStyle(.plain)
                    .help(c.visualSummary ?? c.path)
                    .contextMenu {
                        Button("Move to Trash…") { Task { await model.askDelete([c.id]) { if selected == c.id { selected = nil } } } }
                    }
                }
            }
            .padding(12)
            if let page, page.clips.count < page.total {
                Button("Show More") { Task { await loadMore() } }.padding(.bottom)
            }
        }
        .overlay {
            if let page, page.total == 0 {
                ContentUnavailableView("No clips", systemImage: "film", description: Text("Nothing matches these filters."))
            }
        }
    }

    private var searchList: some View {
        List {
            if let searchProblem {
                Text(searchProblem).foregroundStyle(.secondary)
            }
            if let r = searchResults {
                Text("\(r.results.count) results for “\(r.query)”").font(.caption).foregroundStyle(.secondary)
                ForEach(r.results) { h in
                    Button { startAt = h.tIn ?? 0; selected = h.clipId } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(h.echo ?? "").lineLimit(3)
                            Text([Fmt.day(h.captureDate), h.sourceName, h.tIn.map { "at " + Fmt.timecode($0) }]
                                .compactMap { $0 }.joined(separator: " · "))
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    }.buttonStyle(.plain)
                }
            }
        }
    }

    private var args: [String: Any] {
        var a: [String: Any] = ["sort": sortKey, "untagged": untagged, "undated": undated, "limit": 300]
        if let project { a["project"] = project }
        if let source { a["source"] = source }
        if let showing { a["ids"] = showing }
        return a
    }

    private func load() async {
        do { page = try await model.engine.call("library.clips", args, as: ClipPage.self) }
        catch { model.alert = error.localizedDescription }
    }

    private func loadMore() async {
        guard let page else { return }
        var a = args
        a["offset"] = page.clips.count
        do {
            let more = try await model.engine.call("library.clips", a, as: ClipPage.self)
            self.page = ClipPage(total: more.total, offset: 0, clips: page.clips + more.clips)
        } catch { model.alert = error.localizedDescription }
    }

    private func search() async {
        guard !query.isEmpty else { return }
        searchProblem = nil
        var a: [String: Any] = ["query": query, "level": "segment", "k": 50]
        if let project { a["projects"] = [project] }
        do { searchResults = try await model.engine.call("search", a, as: SearchResults.self) }
        catch {
            searchResults = nil
            searchProblem = error.localizedDescription
        }
    }
}

struct ClipDetailView: View {
    @Environment(AppModel.self) private var model
    let clipID: String
    let startAt: Double
    var inSheet = false  // opened from the Inbox: it has its own Done button
    let close: () -> Void
    @State private var clip: ClipDetail?
    @State private var player = ClipPlayer()
    @State private var projectPicks: [ProjectPick] = []
    @State private var markIn: Double?
    @State private var markOut: Double?

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let clip {
                if clip.playPath != nil {
                    PlayerView(player: player.player).aspectRatio(16 / 9, contentMode: .fit)
                    markBar(clip)
                } else {
                    Thumb(path: clip.thumb, available: false, width: 460)
                        .overlay(alignment: .bottom) {
                            Text("Its drive isn't connected").font(.caption).padding(4).background(.regularMaterial, in: .rect(cornerRadius: 4)).padding(6)
                        }
                }
                ScrollViewReader { proxy in
                    List {
                        Section {
                            info(clip)
                        }
                        if !clip.segments.isEmpty {
                            Section("Transcript") {
                                ForEach(clip.segments) { s in
                                    let playing = player.currentTime >= s.tIn && player.currentTime < s.tOut
                                    Button { player.play(from: s.tIn) } label: {
                                        HStack(alignment: .firstTextBaseline) {
                                            Text(Fmt.timecode(s.tIn)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                                            Text(s.text).fontWeight(playing ? .semibold : .regular)
                                        }
                                    }
                                    .buttonStyle(.plain)
                                    .contextMenu {
                                        AddToVideoMenu(items: { [s.id] }) { Text("Add to Video") }
                                        AddToNarrativeMenu(items: { [s.id] }) { Text("Add to Narrative") }
                                    }
                                    .id(s.id)
                                    .listRowBackground(playing ? Color.accentColor.opacity(0.12) : nil)
                                }
                            }
                        }
                        if !clip.keyframes.isEmpty {
                            Section("What's in the picture") {
                                ForEach(clip.keyframes) { k in
                                    HStack(alignment: .firstTextBaseline) {
                                        Button { player.play(from: k.t) } label: {
                                            HStack(alignment: .firstTextBaseline) {
                                                Text(Fmt.timecode(k.t)).font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                                                Text(k.caption)
                                            }
                                        }.buttonStyle(.plain)
                                        Spacer()
                                        AddToVideoMenu(items: { [k.id] }) {
                                            Image(systemName: "plus.rectangle.on.rectangle")
                                        }
                                        .buttonStyle(.borderless)
                                        .help("Add the few seconds around this picture to a video")
                                        AddToNarrativeMenu(items: { [k.id] }) {
                                            Image(systemName: "point.3.connected.trianglepath.dotted")
                                        }
                                        .buttonStyle(.borderless)
                                        .help("Add the few seconds around this picture to a narrative")
                                    }
                                }
                            }
                        }
                    }
                    .onAppear {
                        if startAt > 0, let s = clip.segments.first(where: { $0.tIn >= startAt - 0.01 }) {
                            proxy.scrollTo(s.id, anchor: .top)
                        }
                    }
                }
            } else {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .toolbar {
            ToolbarItem {
                Button { Task { await model.askDelete([clipID]) { close() } } } label: {
                    Image(systemName: "trash")
                }.help("Move this clip's footage to the Trash")
            }
            if !inSheet {
                ToolbarItem {
                    Button { close() } label: { Image(systemName: "sidebar.right") }.help("Close the clip")
                }
            }
        }
        .task(id: model.revision) { await load() }
        .onDisappear { player.player.pause() }
    }

    /// Pick any stretch while watching: mark where it starts and ends, then
    /// add it to a video (for footage with no talking, or a cutaway).
    @ViewBuilder
    private func markBar(_ c: ClipDetail) -> some View {
        HStack(spacing: 8) {
            Button("Mark Start") { markIn = player.currentTime; if let o = markOut, o <= player.currentTime { markOut = nil } }
            Button("Mark End") { markOut = player.currentTime; if let i = markIn, i >= player.currentTime { markIn = nil } }
            if let i = markIn {
                Button { player.play(from: i) } label: {
                    Text("\(Fmt.timecode(i))–\(markOut.map(Fmt.timecode) ?? "…")").monospacedDigit()
                }.buttonStyle(.link).help("Play from the start mark")
            } else {
                Text("Mark a stretch to use it in a video or narrative").foregroundStyle(.secondary)
            }
            Spacer()
            AddToVideoMenu(items: {
                [["clip_id": c.id, "t_in": markIn ?? 0, "t_out": markOut ?? 0] as [String: Any]]
            }) { Text("Add to Video") }
            .disabled(markIn == nil || markOut == nil)
            AddToNarrativeMenu(items: {
                [["clip_id": c.id, "t_in": markIn ?? 0, "t_out": markOut ?? 0] as [String: Any]]
            }) { Text("Add to Narrative") }
            .disabled(markIn == nil || markOut == nil)
        }
        .font(.callout)
        .controlSize(.small)
        .padding(.horizontal, 10).padding(.vertical, 6)
    }

    @ViewBuilder
    private func info(_ c: ClipDetail) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text((c.path as NSString).lastPathComponent).font(.headline).textSelection(.enabled)
            Text([Fmt.day(c.captureDate), Fmt.duration(c.durationS),
                  c.width.map { "\($0)×\(c.height ?? 0)" }, c.codec, Fmt.bytes(c.sizeBytes)]
                .compactMap { $0 }.joined(separator: " · "))
                .font(.callout).foregroundStyle(.secondary)
            Text("Added to your library \(Fmt.day(c.ingestedAt))")
                .font(.callout).foregroundStyle(.secondary)
            if let a = c.clipAbout { Text(a).font(.title3.bold()) }
            ClipSummaryText(said: c.clipSummary, shows: c.clipShows ?? (c.clipAbout == nil ? c.visualSummary : nil))
                .font(.callout)
            ProjectField(picks: Binding(get: { projectPicks }, set: { new in
                let old = projectPicks
                projectPicks = new
                Task { await saveProjects(from: old, to: new) }
            }))
            if c.projects.isEmpty {
                let chosen = Set(projectPicks.map(\.id))
                let rest = suggestions(c).filter { !chosen.contains($0.id) }
                if !rest.isEmpty {
                    SuggestionLinks(items: rest) { p in
                        let old = projectPicks
                        projectPicks.append(p)
                        Task { await saveProjects(from: old, to: projectPicks) }
                    }
                }
            }
            ForEach(c.files, id: \.path) { f in
                HStack {
                    Image(systemName: f.available ? "doc" : "externaldrive.badge.xmark")
                    Text(f.path).font(.caption).lineLimit(1).truncationMode(.middle).textSelection(.enabled)
                    if f.available {
                        Button { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: f.path)]) } label: {
                            Image(systemName: "magnifyingglass")
                        }.buttonStyle(.borderless).help("Show in Finder")
                    }
                }.foregroundStyle(f.available ? .primary : .secondary)
            }
            Text(c.id).font(.caption2.monospaced()).foregroundStyle(.tertiary).textSelection(.enabled)
        }
    }

    private func load() async {
        do {
            let c = try await model.engine.call("library.clip", ["id": clipID], as: ClipDetail.self)
            let first = clip == nil
            clip = c
            projectPicks = c.projects.map { .existing($0.slug) }
            player.load(c.playPath)
            if first, startAt > 0 || inSheet { player.play(from: startAt) }
        } catch { model.alert = error.localizedDescription }
    }

    private func suggestions(_ c: ClipDetail) -> [SuggestionLinks.Item] {
        c.proposals.map { s in
            let pick = s.isNew != 0 ? ProjectPick(title: s.title, parent: model.existingParent(of: s.project))
                                    : .existing(s.project)
            return SuggestionLinks.Item(pick: pick, label: model.pickLabel(pick), reason: s.reason)
        }
    }

    /// Each change saves straight away (and Edit › Undo takes it back).
    private func saveProjects(from old: [ProjectPick], to new: [ProjectPick]) async {
        guard let clip else { return }
        let kept = Set(new.map(\.id))
        for p in old where !kept.contains(p.id) {
            if let slug = p.slug {
                await model.perform("inbox.unassign", ["clip_id": clip.id, "project": slug], as: Nothing.self)
            }
        }
        let had = Set(old.map(\.id))
        let added = new.filter { !had.contains($0.id) }
        if !added.isEmpty {
            await model.perform("inbox.assign", ["clip_ids": [clip.id], "projects": added.compactMap(\.slug),
                                                 "new_projects": added.filter(\.isNew).map(\.newSpec)],
                                as: AssignResult.self)
        }
    }
}
