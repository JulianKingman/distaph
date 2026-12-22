// Videos: write a prompt, let the local model or Claude find the moments,
// arrange the cards, play it straight through, and open it in Resolve.

import AVKit
import SwiftUI

struct VideosView: View {
    @Environment(AppModel.self) private var model
    @State private var videos: [VideoSummary] = []
    @State private var selected: String?
    @State private var creating = false
    @State private var newTitle = ""
    @State private var confirmDelete: VideoSummary?

    var body: some View {
        HSplitView {
            List(selection: $selected) {
                ForEach(videos) { v in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(v.title)
                        Text("\(v.moments) moments · \(Fmt.duration(v.durationS))").font(.caption).foregroundStyle(.secondary)
                    }
                    .tag(v.id)
                    .contextMenu { Button("Delete…", role: .destructive) { confirmDelete = v } }
                }
            }
            .safeAreaInset(edge: .bottom) {
                Button { creating = true } label: { Label("New Video", systemImage: "plus") }
                    .buttonStyle(.borderless).padding(8).frame(maxWidth: .infinity, alignment: .leading)
            }
            // After the inset: its full-width button would undo the limit.
            .frame(minWidth: 200, idealWidth: 230, maxWidth: 320)
            Group {
                if let selected {
                    VideoEditor(videoID: selected).id(selected)
                } else {
                    ContentUnavailableView("No video selected", systemImage: "film.stack",
                                           description: Text("Make a video: give it a title, describe what it should be about, and let Distaph find the moments."))
                }
            }
            .frame(minWidth: 560, maxWidth: .infinity, maxHeight: .infinity)
        }
        .navigationTitle("Videos")
        .task(id: model.revision) { await load() }
        .alert("New video", isPresented: $creating) {
            TextField("Title", text: $newTitle)
            Button("Create") { Task { await create() } }
            Button("Cancel", role: .cancel) { newTitle = "" }
        }
        .confirmationDialog("Delete this video?", isPresented: Binding(
            get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } }), presenting: confirmDelete) { v in
            Button("Delete “\(v.title)”", role: .destructive) {
                Task {
                    await model.perform("videos.delete", ["id": v.id], as: Nothing.self)
                    if selected == v.id { selected = nil }
                }
            }
        } message: { _ in Text("Only the video's list of moments is deleted. No footage is touched.") }
    }

    private func load() async {
        do { videos = try await model.engine.call("videos.list", as: [VideoSummary].self) }
        catch { model.alert = error.localizedDescription }
    }

    private func create() async {
        let t = newTitle.trimmingCharacters(in: .whitespaces)
        newTitle = ""
        guard !t.isEmpty, let v = await model.perform("videos.create", ["title": t], as: CreatedVideo.self) else { return }
        selected = v.id
    }
}

struct VideoEditor: View {
    @Environment(AppModel.self) private var model
    let videoID: String
    @State private var video: Video?
    @State private var prompt = ""
    @State private var title = ""
    @State private var playing = false
    @State private var working: String?
    @State private var showClaude = true
    @State private var preview: PreviewClip?

    var body: some View {
        HSplitView {
            VStack(alignment: .leading, spacing: 10) {
                if let video {
                    TextField("Title", text: $title).font(.title2.bold()).textFieldStyle(.plain)
                        .onSubmit { Task { await save() } }
                    TextField("What is this video about? (a prompt for Claude or the local model)", text: $prompt, axis: .vertical)
                        .lineLimit(2...6).textFieldStyle(.roundedBorder)
                        .onSubmit { Task { await save() } }
                    HStack {
                        Button("Rough Shortlist (Local)") { Task { await shortlist() } }
                            .disabled(prompt.isEmpty || working != nil)
                            .help("Everything that matches the prompt, in filmed order. Replaces the cards.")
                        Button(showClaude ? "Hide Claude" : "Ask Claude") { showClaude.toggle() }
                        Spacer()
                        if let working { ProgressView().controlSize(.small); Text(working).foregroundStyle(.secondary) }
                        Button { playing = true } label: { Label("Play", systemImage: "play.fill") }
                            .disabled(video.items.isEmpty)
                        Button("Open in Resolve") { Task { await export(open: true) } }
                            .disabled(video.items.isEmpty || working != nil || model.jobs["resolve"] != nil)
                    }
                    Text("\(video.items.count) moments · \(Fmt.duration(video.items.reduce(0) { $0 + ($1.tOut - $1.tIn) }))")
                        .font(.caption).foregroundStyle(.secondary)
                    List {
                        ForEach(video.items) { item in
                            MomentCard(item: item) { from in
                                preview = PreviewClip(id: item.clipId, title: item.text ?? item.shot ?? item.sourceName ?? "", start: from)
                            } remove: {
                                Task { await setItems(video.items.filter { $0.id != item.id }) }
                            }
                        }
                        .onMove { from, to in
                            var items = video.items
                            items.move(fromOffsets: from, toOffset: to)
                            Task { await setItems(items) }
                        }
                    }
                    .overlay {
                        if video.items.isEmpty {
                            ContentUnavailableView("No moments yet", systemImage: "rectangle.stack",
                                                   description: Text("Write a prompt, then make a rough shortlist or ask Claude. You can also add pictures or any stretch of a clip from the Library."))
                        }
                    }
                } else {
                    ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
            .padding(14)
            .frame(minWidth: 420)
            if showClaude, let video {
                ClaudePanel(video: video)
                    .frame(minWidth: 300, idealWidth: 360)
            }
        }
        .task(id: model.revision) { await load() }
        .sheet(isPresented: $playing) {
            if let video { PlayThrough(video: video) }
        }
        .sheet(item: $preview) { PreviewSheet(clip: $0) }
    }

    private func load() async {
        do {
            let v = try await model.engine.call("videos.get", ["id": videoID], as: Video.self)
            if video == nil { title = v.title; prompt = v.prompt ?? "" }
            video = v
        } catch { model.alert = error.localizedDescription }
    }

    private func save() async {
        await model.perform("videos.update", ["id": videoID, "title": title, "prompt": prompt], as: Nothing.self)
    }

    private func setItems(_ items: [VideoItem]) async {
        await model.perform("videos.set_items", ["id": videoID, "items": items.map(\.asEngineItem)], as: Nothing.self)
    }

    private func shortlist() async {
        working = "Finding moments…"
        defer { working = nil }
        await save()
        await model.perform("videos.shortlist", ["id": videoID, "prompt": prompt], as: [String].self)
    }

    private func export(open: Bool) async {
        working = "Writing the timeline…"
        defer { working = nil }
        guard let r = await model.perform("videos.export", ["id": videoID, "open": open], as: ExportResult.self) else { return }
        if let job = r.job { model.jobs["resolve"] = FollowedJob(meta: job) }
        var msg = "Sending “\(title)” to Resolve…"
        if !r.offlineFiles.isEmpty { msg += " \(r.offlineFiles.count) clip(s) are on a drive that isn't connected, so they'll be offline in Resolve." }
        model.notice = msg
    }
}

struct MomentCard<Item: MomentDisplay>: View {
    @Environment(AppModel.self) private var model
    let item: Item
    /// Play the clip from this time (the hovered point, else the moment's start).
    let play: (Double) -> Void
    let remove: () -> Void
    var removeHelp = "Take out of the video"
    /// Shown above the moment's text (e.g. a narrative moment's role).
    var extra: AnyView? = nil
    @State private var hoverTime: Double?

    init(item: Item, play: @escaping (Double) -> Void, remove: @escaping () -> Void,
         removeHelp: String = "Take out of the video", extra: AnyView? = nil) {
        self.item = item
        self.play = play
        self.remove = remove
        self.removeHelp = removeHelp
        self.extra = extra
    }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Button { play(hoverTime ?? item.tIn) } label: {
                // Scrubs only this moment's stretch of the clip.
                Thumb(path: item.thumb, available: item.available, width: 128,
                      scrub: Scrub(duration: item.clipDurationS ?? 0, from: item.tIn, to: item.tOut)) { hoverTime = $0 }
                    .overlay { if item.available { Image(systemName: "play.circle.fill").font(.title).foregroundStyle(.white.opacity(0.85)) } }
            }.buttonStyle(.plain)
            VStack(alignment: .leading, spacing: 4) {
                if let extra { extra }
                if let text = item.text {
                    Text("“\(text.trimmingCharacters(in: .whitespaces))”").lineLimit(4)
                    if let shot = item.shot ?? item.visualSummary { Text(shot).font(.caption).foregroundStyle(.secondary).lineLimit(2) }
                } else {
                    // A picture moment: what's on screen is the content.
                    Label(item.shot ?? item.visualSummary ?? "Picture only", systemImage: "photo")
                        .lineLimit(4)
                }
                if let note = item.note, !note.isEmpty { Label(note, systemImage: "text.bubble").font(.caption).foregroundStyle(.tint) }
                Text([Fmt.day(item.captureDate), item.sourceName, "\(Fmt.timecode(item.tIn))–\(Fmt.timecode(item.tOut))"]
                    .compactMap { $0 }.joined(separator: " · "))
                    .font(.caption2).foregroundStyle(.secondary)
            }
            Spacer()
            Button(action: remove) { Image(systemName: "minus.circle") }.buttonStyle(.borderless).help(removeHelp)
        }
        .padding(.vertical, 4)
        .contextMenu {
            AddToNarrativeMenu(items: { [item.engineRef] }) { Text("Add to Narrative") }
        }
    }
}

/// The whole video, straight through: every moment's stretch of its file,
/// one after another (moments on drives that aren't connected are skipped).
struct PlayThrough: View {
    let video: Video
    @Environment(\.dismiss) private var dismiss
    @State private var player = AVPlayer()
    @State private var problem: String?
    @State private var skipped = 0

    var body: some View {
        VStack(spacing: 10) {
            HStack {
                Text(video.title).font(.headline)
                if skipped > 0 { Text("\(skipped) moment(s) skipped — drive not connected").font(.caption).foregroundStyle(.orange) }
                Spacer()
                Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
            }
            if let problem {
                Text(problem).foregroundStyle(.red).frame(minWidth: 800, minHeight: 450)
            } else {
                PlayerView(player: player).frame(minWidth: 800, minHeight: 450)
            }
        }
        .padding()
        .task { await build() }
        .onDisappear { player.pause() }
    }

    private func build() async {
        let comp = AVMutableComposition()
        guard let vTrack = comp.addMutableTrack(withMediaType: .video, preferredTrackID: kCMPersistentTrackID_Invalid),
              let aTrack = comp.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid) else {
            problem = "Couldn't set up playback."
            return
        }
        var cursor = CMTime.zero
        var assets: [String: AVURLAsset] = [:]
        do {
            for item in video.items {
                guard item.available else { skipped += 1; continue }
                let asset = assets[item.path] ?? AVURLAsset(url: URL(fileURLWithPath: item.path))
                assets[item.path] = asset
                let range = CMTimeRange(start: CMTime(seconds: item.tIn, preferredTimescale: 600),
                                        end: CMTime(seconds: item.tOut, preferredTimescale: 600))
                if let v = try await asset.loadTracks(withMediaType: .video).first {
                    try vTrack.insertTimeRange(range, of: v, at: cursor)
                    if vTrack.preferredTransform == .identity { vTrack.preferredTransform = try await v.load(.preferredTransform) }
                }
                if let a = try await asset.loadTracks(withMediaType: .audio).first {
                    try aTrack.insertTimeRange(range, of: a, at: cursor)
                }
                cursor = cursor + range.duration
            }
        } catch {
            problem = "Couldn't put the video together: \(error.localizedDescription)"
            return
        }
        player.replaceCurrentItem(with: AVPlayerItem(asset: comp))
        player.play()
    }
}
