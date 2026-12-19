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

/// What a clip says and shows, as two labeled lines (scripts/summarize).
struct ClipSummaryText: View {
    let said: String?
    let shows: String?
    var lineLimit: Int? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let said, !said.isEmpty {
                (Text("Said  ").bold().foregroundStyle(.secondary) + Text(said)).lineLimit(lineLimit)
            }
            if let shows, !shows.isEmpty {
                (Text((said ?? "").isEmpty ? "No talking  " : "Shows  ").bold().foregroundStyle(.secondary) + Text(shows))
                    .lineLimit(lineLimit)
            }
        }
    }
}

/// A row of frames across a card: for one clip, start to end; for several,
/// an even share of each, with a gap between clips. Drawn from the scrub
/// strips (no video is read). Hovering a frame shows what's said at that
/// moment; clicking opens the clip there.
struct Reel: View {
    struct Item: Identifiable {
        let id: String       // clip id
        let thumb: String?   // <clip>.jpg; its strip sits next to it
        let duration: Double
    }
    let clips: [Item]
    var frameHeight: CGFloat = 56
    let open: (_ clipID: String, _ t: Double) -> Void

    @Environment(AppModel.self) private var model
    @State private var strips: [String: NSImage] = [:]
    @State private var lines: [String: [Segment]] = [:]
    @State private var hover: (clip: String, t: Double)?

    private var frameWidth: CGFloat { frameHeight * 16 / 9 }
    private let gap: CGFloat = 2
    private let clipGap: CGFloat = 8

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            GeometryReader { geo in
                HStack(spacing: clipGap) {
                    ForEach(Array(shares(width: geo.size.width).enumerated()), id: \.offset) { _, share in
                        HStack(spacing: gap) {
                            ForEach(share.frames, id: \.self) { i in
                                frame(share.item, i)
                            }
                        }
                    }
                }
            }
            .frame(height: frameHeight)
            Text(hoverText ?? " ").font(.caption).foregroundStyle(.secondary).lineLimit(1)
        }
        .task(id: clips.map(\.id)) { await loadStrips() }
    }

    @ViewBuilder
    private func frame(_ item: Item, _ i: Int) -> some View {
        let t = item.duration * (Double(i) + 0.5) / Double(Thumb.stripFrames)
        Button { open(item.id, t) } label: {
            ZStack {
                Rectangle().fill(.quaternary)
                if let strip = strips[item.id] {
                    Image(nsImage: strip).resizable()
                        .frame(width: frameWidth * CGFloat(Thumb.stripFrames), height: frameHeight)
                        .offset(x: -CGFloat(i) * frameWidth)
                        .frame(width: frameWidth, height: frameHeight, alignment: .leading)
                        .clipped()
                }
            }
            .frame(width: frameWidth, height: frameHeight)
            .clipShape(.rect(cornerRadius: 3))
            .overlay {
                if hover?.clip == item.id, abs((hover?.t ?? -1) - t) < 0.001 {
                    RoundedRectangle(cornerRadius: 3).strokeBorder(.tint, lineWidth: 2)
                }
            }
        }
        .buttonStyle(.plain)
        .onHover { inside in
            if inside {
                hover = (item.id, t)
                if lines[item.id] == nil { Task { await loadLines(item.id) } }
            } else if hover?.clip == item.id, abs((hover?.t ?? -1) - t) < 0.001 {
                hover = nil
            }
        }
    }

    /// Which strip frames each clip gets, given the width.
    private func shares(width: CGFloat) -> [(item: Item, frames: [Int])] {
        let usable = clips.filter { $0.duration > 0 }
        guard !usable.isEmpty else { return [] }
        let fit = max(1, Int((width + gap) / (frameWidth + gap)))
        let shown = Array(usable.prefix(fit))
        // Room left after the wider gaps between clips.
        let room = width - CGFloat(shown.count - 1) * (clipGap - gap)
        let total = max(shown.count, min(Thumb.stripFrames * shown.count, Int((room + gap) / (frameWidth + gap))))
        return shown.enumerated().map { n, item in
            let k = total / shown.count + (n < total % shown.count ? 1 : 0)
            let picks = (0..<k).map { j in min(Thumb.stripFrames - 1, Int((Double(j) + 0.5) * Double(Thumb.stripFrames) / Double(k))) }
            return (item, picks)
        }
    }

    private var hoverText: String? {
        guard let hover else { return nil }
        let time = Fmt.timecode(hover.t)
        guard let segs = lines[hover.clip] else { return time }
        let line = segs.first(where: { $0.tIn <= hover.t && hover.t < $0.tOut })
        return line.map { "\(time)  “\($0.text)”" } ?? "\(time)  (nothing said here)"
    }

    private func loadStrips() async {
        for item in clips where strips[item.id] == nil {
            guard let thumb = item.thumb, thumb.hasSuffix(".jpg") else { continue }
            let path = String(thumb.dropLast(4)) + ".strip.jpg"
            if let cached = StripCache.shared.object(forKey: path as NSString) { strips[item.id] = cached; continue }
            // Not made yet (Process makes it): that clip's frames stay blank.
            guard let img = await Task.detached(priority: .utility, operation: { NSImage(contentsOfFile: path) }).value else { continue }
            StripCache.shared.setObject(img, forKey: path as NSString)
            strips[item.id] = img
        }
    }

    private func loadLines(_ clipID: String) async {
        lines[clipID] = []  // asked once
        do {
            lines[clipID] = try await model.engine.call("library.clip", ["id": clipID], as: ClipDetail.self).segments
        } catch { model.alert = error.localizedDescription }
    }
}

// MARK: Shortcut hints

/// Watches for ⌘ held on its own. After a short hold, `showing` turns on so
/// screens can show each control's shortcut on top of it; pressing any other
/// key (a real shortcut like ⌘C), adding another modifier, letting go, or
/// leaving the app turns it off again.
@MainActor
@Observable
final class ShortcutHints {
    static let shared = ShortcutHints()

    private(set) var showing = false
    private var pending: Task<Void, Never>?
    private var monitor: Any?

    /// How long ⌘ must be held before hints appear, so quick shortcuts
    /// don't flash them.
    private static let holdDelay: Duration = .milliseconds(450)

    func start() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.flagsChanged, .keyDown]) { [weak self] event in
            self?.handle(event)
            return event
        }
        NotificationCenter.default.addObserver(forName: NSApplication.didResignActiveNotification,
                                               object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.hide() }
        }
    }

    private func handle(_ event: NSEvent) {
        let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
            .subtracting([.capsLock, .numericPad, .function])
        if event.type == .flagsChanged, flags == .command {
            guard pending == nil, !showing else { return }
            pending = Task { [weak self] in
                try? await Task.sleep(for: Self.holdDelay)
                guard !Task.isCancelled, let self else { return }
                self.pending = nil
                withAnimation(.easeOut(duration: 0.12)) { self.showing = true }
            }
        } else {
            hide()
        }
    }

    private func hide() {
        pending?.cancel()
        pending = nil
        if showing { withAnimation(.easeIn(duration: 0.08)) { showing = false } }
    }
}

/// A small key cap ("⌘1") laid over a control while ⌘ is held. It's an
/// overlay, so nothing around it moves when it appears.
struct ShortcutHintBadge: View {
    let keys: String
    var body: some View {
        Text(keys)
            .font(.system(size: 11, weight: .semibold, design: .rounded))
            .monospacedDigit()
            .foregroundStyle(.secondary)
            .padding(.horizontal, 5)
            .padding(.vertical, 1)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 4))
            .overlay(RoundedRectangle(cornerRadius: 4).strokeBorder(.separator))
            .shadow(color: .black.opacity(0.12), radius: 1.5, y: 0.5)
            .fixedSize()
            .allowsHitTesting(false)
    }
}

extension View {
    /// Shows `keys` over this view, at `alignment`, while ⌘ is held.
    func shortcutHint(_ keys: String, alignment: Alignment = .trailing) -> some View {
        modifier(ShortcutHintOverlay(keys: keys, alignment: alignment))
    }
}

private struct ShortcutHintOverlay: ViewModifier {
    let keys: String
    let alignment: Alignment
    func body(content: Content) -> some View {
        content.overlay(alignment: alignment) {
            if ShortcutHints.shared.showing {
                ShortcutHintBadge(keys: keys).transition(.opacity)
            }
        }
    }
}
