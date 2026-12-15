// Small pieces used across screens: thumbnails, the video player, the
// project picker.

import AVKit
import SwiftUI

/// A thumbnail from <library>/.distaph/thumbs, loaded off the main thread.
/// Which stretch of a clip a card stands for, so hovering can scrub it.
struct Scrub {
    let duration: Double
    var from: Double = 0
    var to: Double?
}

/// A clip's thumbnail. With `scrub`, moving the mouse across it shows frames
/// from across the clip (or the card's stretch of it): left edge = start,
/// right edge = end. The frames come from the clip's strip
/// (<clip>.strip.jpg next to the thumbnail, made by scripts/thumbs), loaded
/// only on hover, so scrubbing never decodes video or reads the footage.
struct Thumb: View {
    let path: String?
    var available = true
    var width: CGFloat = 160
    var scrub: Scrub? = nil
    /// The time under the mouse while hovering (nil when it leaves): for
    /// "click to play from here".
    var onScrub: ((Double?) -> Void)? = nil

    @State private var image: NSImage?
    @State private var strip: NSImage?
    @State private var hoverFraction: Double?

    static let stripFrames = 20   // scripts/engine/media.py STRIP_FRAMES

    private var height: CGFloat { width * 9 / 16 }

    var body: some View {
        ZStack(alignment: .bottomLeading) {
            Rectangle().fill(.quaternary)
            if let strip, let frame = frameIndex {
                Image(nsImage: strip).resizable()
                    .frame(width: width * CGFloat(Self.stripFrames), height: height)
                    .offset(x: -CGFloat(frame) * width)
                    .frame(width: width, height: height, alignment: .leading)
                    .clipped()
                Rectangle().fill(.tint)
                    .frame(width: max(2, width * (hoverFraction ?? 0)), height: 2)
            } else if let image {
                Image(nsImage: image).resizable().aspectRatio(contentMode: .fill)
                    .frame(width: width, height: height).clipped()
            } else {
                Image(systemName: "film").foregroundStyle(.tertiary)
                    .frame(width: width, height: height)
            }
            if !available {
                Rectangle().fill(.black.opacity(0.45))
                Image(systemName: "externaldrive.badge.xmark").foregroundStyle(.white)
                    .frame(width: width, height: height)
                    .help("Its drive isn't connected")
            }
        }
        .frame(width: width, height: height)
        .clipShape(.rect(cornerRadius: 6))
        .contentShape(.rect)
        .onContinuousHover { phase in
            guard let scrub, scrub.duration > 0 else { return }
            switch phase {
            case .active(let p):
                let f = min(max(p.x / width, 0), 1)
                hoverFraction = f
                if strip == nil { loadStrip() }
                let to = scrub.to ?? scrub.duration
                onScrub?(scrub.from + f * (to - scrub.from))
            case .ended:
                hoverFraction = nil
                onScrub?(nil)
            }
        }
        .task(id: path) {
            strip = nil
            guard let path else { image = nil; return }
            image = await Task.detached(priority: .utility) { NSImage(contentsOfFile: path) }.value
        }
    }

    /// The strip frame for the hovered point; nil when not hovering.
    private var frameIndex: Int? {
        guard let f = hoverFraction, let scrub, scrub.duration > 0 else { return nil }
        let to = scrub.to ?? scrub.duration
        let t = scrub.from + f * (to - scrub.from)
        return min(Self.stripFrames - 1, max(0, Int(t / scrub.duration * Double(Self.stripFrames))))
    }

    private func loadStrip() {
        guard let path, path.hasSuffix(".jpg") else { return }
        let stripPath = String(path.dropLast(4)) + ".strip.jpg"
        if let cached = StripCache.shared.object(forKey: stripPath as NSString) { strip = cached; return }
        Task {
            // Not made yet (Process makes it) means no scrubbing for this card.
            guard let img = await Task.detached(priority: .userInitiated, operation: { NSImage(contentsOfFile: stripPath) }).value else { return }
            StripCache.shared.setObject(img, forKey: stripPath as NSString)
            strip = img
        }
    }
}

/// Recently hovered strips, so moving back and forth over a grid doesn't
/// reload them; bounded so a long session doesn't grow.
enum StripCache {
    static let shared: NSCache<NSString, NSImage> = {
        let c = NSCache<NSString, NSImage>()
        c.countLimit = 40
        return c
    }()
}

/// AVKit's player view. Seeks when `seek` changes.
struct PlayerView: NSViewRepresentable {
    let player: AVPlayer

    func makeNSView(context: Context) -> AVPlayerView {
        let v = AVPlayerView()
        v.player = player
        v.controlsStyle = .floating
        v.showsFullScreenToggleButton = true
        return v
    }

    func updateNSView(_ v: AVPlayerView, context: Context) {
        if v.player !== player { v.player = player }
    }
}

/// A player for one file that can jump to a time.
@MainActor
@Observable
final class ClipPlayer {
    let player = AVPlayer()
    private(set) var path: String?
    var currentTime: Double = 0
    private var observer: Any?

    init() {
        observer = player.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.25, preferredTimescale: 600), queue: .main) { [weak self] t in
            MainActor.assumeIsolated { self?.currentTime = t.seconds }
        }
    }

    func load(_ path: String?) {
        guard path != self.path else { return }
        self.path = path
        player.replaceCurrentItem(with: path.map { AVPlayerItem(url: URL(fileURLWithPath: $0)) })
    }

    func play(from t: Double) {
        player.seek(to: CMTime(seconds: t, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
        player.play()
    }
}

/// Choose projects (several allowed) or make a new one.
struct ProjectPicker: View {
    @Environment(AppModel.self) private var model
    @Binding var chosen: Set<String>
    @Binding var newTitles: [String]
    @State private var filter = ""
    @State private var newTitle = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            TextField("Find a project", text: $filter).textFieldStyle(.roundedBorder)
            List {
                ForEach(model.projects.filter { filter.isEmpty || model.projectPath($0.slug).localizedCaseInsensitiveContains(filter) }) { p in
                    Toggle(isOn: Binding(get: { chosen.contains(p.slug) },
                                         set: { if $0 { chosen.insert(p.slug) } else { chosen.remove(p.slug) } })) {
                        (Text(p.title)
                         + Text(p.clipsIncludingChildren > 0 ? "  \(p.clipsIncludingChildren)" : "").foregroundStyle(.secondary))
                            .padding(.leading, CGFloat(p.depth) * 14)
                    }
                }
            }
            .frame(minHeight: 220)
            HStack {
                TextField("New project (use / to put it inside another)", text: $newTitle)
                    .textFieldStyle(.roundedBorder)
                    .onSubmit(addNew)
                Button("Add", action: addNew).disabled(newTitle.trimmingCharacters(in: .whitespaces).isEmpty)
            }
            ForEach(newTitles, id: \.self) { t in
                HStack {
                    Label("New: \(t)", systemImage: "folder.badge.plus")
                    Button { newTitles.removeAll { $0 == t } } label: { Image(systemName: "xmark.circle") }.buttonStyle(.plain)
                }.font(.callout)
            }
        }
    }

    private func addNew() {
        let t = newTitle.trimmingCharacters(in: .whitespaces)
        guard !t.isEmpty, !newTitles.contains(t) else { return }
        newTitles.append(t)
        newTitle = ""
    }
}

/// "Kingman Studios/Mask Projections" → {"title": "Mask Projections", "parent": slug-of-Kingman-Studios}
/// Only existing parents are matched by title; otherwise the whole text is the title.
@MainActor
func newProjectSpec(_ text: String, projects: [Project]) -> [String: Any] {
    let parts = text.split(separator: "/").map { $0.trimmingCharacters(in: .whitespaces) }
    if parts.count >= 2 {
        let parentTitle = parts.dropLast().joined(separator: "/")
        if let parent = projects.first(where: { $0.title.caseInsensitiveCompare(parentTitle) == .orderedSame || $0.slug == parentTitle }) {
            return ["title": parts.last!, "parent": parent.slug]
        }
    }
    return ["title": text]
}

/// "Add to Video" for anything that can be a moment: a transcript line, a
/// described frame, or a stretch of a clip. `items` are in the engine's form
/// (videos.normalize): "seg_…", "kf_…", or ["clip_id", "t_in", "t_out"].
struct AddToVideoMenu<Label: View>: View {
    @Environment(AppModel.self) private var model
    let items: () -> [Any]
    @ViewBuilder let label: () -> Label
    @State private var videos: [VideoSummary] = []

    var body: some View {
        Menu {
            if videos.isEmpty {
                Text("No videos yet — make one in Videos")
            }
            ForEach(videos) { v in
                Button(v.title) { Task { await add(to: v) } }
            }
        } label: { label() }
        .menuIndicator(.hidden)
        .fixedSize()
        .task(id: model.revision) {
            videos = (try? await model.engine.call("videos.list", as: [VideoSummary].self)) ?? videos
        }
    }

    private func add(to v: VideoSummary) async {
        guard await model.perform("videos.add_items", ["id": v.id, "items": items()], as: Int.self) != nil else { return }
        model.notice = "Added to “\(v.title)”."
    }
}
