// Dropping footage on the window (specs/16-drop-and-import.md), leaving out
// footage that's already in the library (specs/18-already-in-library.md).
//
// Footage already in a watched folder is scanned straight away. Anything else
// gets a question: watch the folder it's in, import a copy, or move it into
// the imports folder (specs/20-move-dropped-footage.md). Apps that don't
// hand over a file on disk (Photos writes a copy only when asked) can only be
// imported; for those we ask for the movie itself, never a file location,
// because Photos answers a request for a file location with a still image.

import AppKit
import OSLog
import SwiftUI
import UniformTypeIdentifiers

private let log = Logger(subsystem: "Distaph", category: "drop")

/// A video an app wrote out for the drag, already copied into the imports
/// folder's hidden staging area.
struct ReceivedFile: Identifiable, Equatable {
    let path: String
    let bytes: Int
    var id: String { path }
    var name: String { (path as NSString).lastPathComponent }
}

struct PendingDrop: Identifiable {
    let id = UUID()
    let plan: DropPlan
    let received: [ReceivedFile]
    /// Photos videos recognised before export, so never exported (specs/19).
    var notExported: [KnownVideo] = []
    /// Why Photos couldn't be checked, when it couldn't.
    var photosProblem: PhotosProblem?

    var known: [KnownVideo] { plan.known + notExported }

    /// Every dropped video is already in the library: nothing to ask, only
    /// to say so.
    var allKnown: Bool { plan.newVideos == 0 && plan.deleted.isEmpty && !known.isEmpty }
}

enum PhotosProblem: Equatable {
    case notAllowed, sizesUnreadable

    var text: String {
        switch self {
        case .notAllowed:
            "Allow Distaph to read your Photos library (System Settings › Privacy & Security › Photos) to skip exporting videos already in your library."
        case .sizesUnreadable:
            "Couldn't check Photos for videos already in your library, so every video was exported."
        }
    }
}

/// What the card shows while dropped videos are checked against the library.
struct Checking: Equatable {
    var inPhotos = false     // asking Photos, before any export
    var done = 0
    var total = 0
    var shown = false        // only after a moment, so a quick check doesn't flash
    var cancelled = false
}

enum DropChoice: Hashable { case watch, importCopy, move, skip }

/// What the "receiving" card shows while an app exports dropped videos.
struct Receiving: Equatable {
    enum Step { case exporting, saving }
    let app: String          // "Photos", or "the app"
    let total: Int
    var index = 0            // the one in hand, from 0
    var name: String?
    var step = Step.exporting
    var fraction: Double?    // nil while the app gives no measure
    var stalled = false      // nothing from the app for a while
}

/// Ends one wait for an app exactly once: when the app hands the file over,
/// or when Cancel is pressed, whichever comes first. Without this, Cancel
/// couldn't end a wait for an app that never answers.
final class OneAnswer<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var cont: CheckedContinuation<T, Error>?
    private var early: Result<T, Error>?  // finished before the wait began
    private var done = false

    func wait(_ start: (OneAnswer<T>) -> Void) async throws -> T {
        try await withCheckedThrowingContinuation { c in
            lock.lock()
            if let r = early {
                lock.unlock()
                c.resume(with: r)
                return
            }
            cont = c
            lock.unlock()
            start(self)
        }
    }

    /// false: the wait had already ended (cancelled), so nobody takes this.
    @discardableResult
    func finish(_ r: Result<T, Error>) -> Bool {
        lock.lock()
        guard !done else { lock.unlock(); return false }
        done = true
        let c = cont
        cont = nil
        if c == nil { early = r }
        lock.unlock()
        c?.resume(with: r)
        return true
    }
}

extension AppModel {
    /// Everything that was dragged in, sorted into files on disk and videos
    /// handed over by an app.
    ///
    /// `dragItems`: what the drag itself says about each item (its Photos ID,
    /// or its file on disk), from PhotosLookup.dragItems() at the moment of
    /// the drop, in the same order.
    func receiveDrop(_ providers: [NSItemProvider], dragItems: [DragItem] = []) async {
        // SwiftUI's items only say "a movie", even for a file from Finder; the
        // drag itself says which are files on disk and which are from Photos.
        // They line up only when there's one drag item per dropped item.
        var ids: [ObjectIdentifier: String] = [:]
        var files: [ObjectIdentifier: URL] = [:]
        if dragItems.count == providers.count {
            for (p, d) in zip(providers, dragItems) {
                if let id = d.photosID { ids[ObjectIdentifier(p)] = id }
                if let f = d.file { files[ObjectIdentifier(p)] = f }
            }
        } else {
            log.error("drag has \(dragItems.count) pasteboard items for \(providers.count) dropped items; can't tell files from Photos videos")
        }
        var urls: [URL] = []
        var promised: [(NSItemProvider, String)] = []
        var notVideo: [String] = []
        for p in providers {
            let types = p.registeredTypeIdentifiers
            log.notice("drop item \(p.suggestedName ?? "(no name)", privacy: .public), Photos ID \(ids[ObjectIdentifier(p)] ?? "none", privacy: .public), file \(files[ObjectIdentifier(p)]?.path ?? "none", privacy: .public), offers: \(types.joined(separator: ", "), privacy: .public)")
            if let f = files[ObjectIdentifier(p)] {
                urls.append(f)
            } else if Self.isFileOnDisk(types) {
                if let data = try? await p.loadItem(forTypeIdentifier: UTType.fileURL.identifier) as? Data,
                   let u = URL(dataRepresentation: data, relativeTo: nil) {
                    urls.append(u)
                } else {
                    notVideo.append(p.suggestedName ?? "an item")
                }
            } else if let movie = types.first(where: { UTType($0)?.conforms(to: .movie) == true }) {
                promised.append((p, movie))
            } else {
                notVideo.append(p.suggestedName ?? "an item")
            }
        }

        var received: [ReceivedFile] = []
        var notExported: [KnownVideo] = []
        var photosProblem: PhotosProblem?
        var inPhotos = false
        if !promised.isEmpty {
            let check = await skipKnownPhotos(promised, photosIDs: ids)
            guard !check.cancelled else { return }
            promised = check.export
            notExported = check.known
            photosProblem = check.problem
            inPhotos = check.inPhotos
        }
        if !promised.isEmpty {
            let fromPhotos = inPhotos || promised.contains { $0.0.registeredTypeIdentifiers.contains { $0.hasPrefix("com.apple.photos") } }
            receiving = Receiving(app: fromPhotos ? "Photos" : "the app", total: promised.count)
            receivingCancelled = false
            defer { receiving = nil; receivingProgress = nil }
            // Progress objects don't notify SwiftUI; read them a few times a
            // second. When the app reports nothing new for a while, the card
            // says so (it may be fetching from iCloud, or not answering).
            let ticker = Task { [weak self] in
                var last: (Int?, Double?) = (nil, nil)
                var since = Date()
                while !Task.isCancelled {
                    if let self, let r = self.receiving {
                        let f = self.receivingProgress.map { $0.isIndeterminate ? nil : $0.fractionCompleted } ?? nil
                        if r.step == .exporting { self.receiving?.fraction = f }
                        let now: (Int?, Double?) = (r.index, r.step == .exporting ? f : -1)
                        if now != last { last = now; since = Date() }
                        let stalled = r.step == .exporting && Date().timeIntervalSince(since) > 60
                        if stalled != r.stalled { self.receiving?.stalled = stalled }
                    }
                    try? await Task.sleep(for: .milliseconds(250))
                }
            }
            defer { ticker.cancel() }

            guard let dir = await perform("imports.incoming", as: IncomingFolder.self) else { return }
            for (i, (p, type)) in promised.enumerated() {
                if receivingCancelled { break }
                receiving?.index = i
                receiving?.name = p.suggestedName
                receiving?.step = .exporting
                receiving?.fraction = nil
                do {
                    let answer = OneAnswer<ReceivedFile>()
                    receivingAbort = { answer.finish(.failure(CancellationError())) }
                    defer { receivingAbort = nil }
                    let file = try await Self.receive(
                        p, type: type, into: URL(fileURLWithPath: dir.path), answer: answer,
                        started: { prog in Task { @MainActor in self.receivingProgress = prog } },
                        saving: { Task { @MainActor in
                            self.receiving?.step = .saving
                            self.receiving?.fraction = nil
                        } })
                    received.append(file)
                } catch {
                    if !receivingCancelled {
                        alert = "Couldn't receive \(p.suggestedName ?? "a video"): \(error.localizedDescription)"
                    }
                }
            }
            if receivingCancelled {
                await discardReceived(received)
                return
            }
        }

        guard !urls.isEmpty || !received.isEmpty || !notExported.isEmpty else {
            if !notVideo.isEmpty { notice = "Nothing to add: only videos can be added." }
            if let photosProblem { alert = photosProblem.text }
            return
        }
        guard let plan = await checkDrop(urls: urls, received: received) else {
            await discardReceived(received)
            return
        }
        let skipped = plan.skipped.count + notVideo.count
        if plan.outside.isEmpty && received.isEmpty && notExported.isEmpty {
            if !plan.scan.isEmpty { await takeDrop(watch: [], importing: []) }
            if let photosProblem { alert = photosProblem.text }
            if skipped > 0 { notice = "Skipped \(skipped) item(s) that aren't video." }
            return
        }
        let drop = PendingDrop(plan: plan, received: received, notExported: notExported,
                               photosProblem: photosProblem)
        if drop.allKnown {
            // Nothing to copy: the app's received copies aren't needed.
            await discardReceived(received)
            if !plan.scan.isEmpty { await takeDrop(watch: [], importing: []) }
        }
        pendingDrop = drop
    }

    /// Videos an app will export: those Photos knows and the library already
    /// has aren't asked for (specs/19). When Distaph can't tell, it exports.
    private func skipKnownPhotos(_ promised: [(NSItemProvider, String)],
                                 photosIDs: [ObjectIdentifier: String]) async
        -> (export: [(NSItemProvider, String)], known: [KnownVideo], problem: PhotosProblem?,
            inPhotos: Bool, cancelled: Bool) {
        let idOf: (NSItemProvider) -> String? = { photosIDs[ObjectIdentifier($0)] }
        let ids = promised.compactMap { idOf($0.0) }
        guard !ids.isEmpty else { return (promised, [], nil, false, false) }

        checking = Checking(inPhotos: true)
        defer { checking = nil }
        let reveal = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(400))
            if !Task.isCancelled { self?.checking?.shown = true }
        }
        defer { reveal.cancel() }

        let infos: [String: PhotosLookup.Info]
        do {
            infos = try await PhotosLookup.videos(ids: ids)
        } catch PhotosLookup.Failure.notAllowed {
            return (promised, [], .notAllowed, true, checking?.cancelled == true)
        } catch {
            log.error("Photos lookup failed: \(String(describing: error), privacy: .public)")
            return (promised, [], .sizesUnreadable, true, checking?.cancelled == true)
        }
        if checking?.cancelled == true { return (promised, [], nil, true, true) }

        // Edited videos would be exported as edited, a different file: ask
        // only about unedited ones.
        let iso = ISO8601DateFormatter()
        let items: [[String: Any]] = infos.filter { !$0.value.edited }.map { id, info in
            ["key": id, "name": info.name, "bytes": info.bytes,
             "recorded": info.recorded.map { iso.string(from: $0) } ?? NSNull()]
        }
        guard !items.isEmpty else { return (promised, [], nil, true, false) }
        guard let answers = await perform("imports.match_photos", ["items": items],
                                          as: [String: PhotosMatch?].self) else {
            return (promised, [], nil, true, checking?.cancelled == true)
        }
        if checking?.cancelled == true { return (promised, [], nil, true, true) }

        var export: [(NSItemProvider, String)] = []
        var known: [KnownVideo] = []
        for entry in promised {
            if let id = idOf(entry.0), let m = answers[id] ?? nil {
                known.append(KnownVideo(path: "photos:\(id)", clipId: m.clipId, name: m.name))
                log.notice("not exporting \(infos[id]?.name ?? id, privacy: .public): already \(m.clipId, privacy: .public)")
            } else {
                export.append(entry)
            }
        }
        return (export, known, nil, true, false)
    }

    /// Ask the engine what the drop means. Checking each video against the
    /// library reads a little of every file, so the card shows after a moment
    /// with a count. nil: cancelled, or it failed (and said so).
    private func checkDrop(urls: [URL], received: [ReceivedFile]) async -> DropPlan? {
        checking = Checking()
        defer { checking = nil }
        let reveal = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(400))
            if !Task.isCancelled { self?.checking?.shown = true }
        }
        defer { reveal.cancel() }
        let plan = await perform("sources.drop", ["paths": urls.map(\.path),
                                                  "received": received.map(\.path)], as: DropPlan.self)
        return checking?.cancelled == true ? nil : plan
    }

    /// The user's answer. One job watches, imports and scans.
    /// `moving` is the part of `importing` to move rather than copy (specs/20).
    func takeDrop(watch: [String], importing: [String], moving: [String] = [],
                  bringBack: [String] = [], leftOut: Int = 0) async {
        guard let r = await perform("sources.take_drop",
                                    ["watch": watch, "import": importing, "move": moving,
                                     "bring_back": bringBack],
                                    as: TakenDrop.self) else { return }
        jobs["scan"] = FollowedJob(meta: r.job)
        var bits: [String] = []
        if !watch.isEmpty {
            bits.append("Now watching " + watch.map { ($0 as NSString).lastPathComponent }.joined(separator: ", ")
                        + ". Footage there stays where it is.")
        }
        let copying = importing.count - moving.count
        if copying > 0 && !moving.isEmpty { bits.append("Importing: copying some, moving others…") }
        else if copying > 0 { bits.append("Importing copies…") }
        else if !moving.isEmpty { bits.append("Moving into the imports folder…") }
        if leftOut > 0 {
            bits.append(leftOut == 1 ? "1 video already in your library was left out."
                                     : "\(leftOut) videos already in your library were left out.")
        }
        if !bits.isEmpty { notice = bits.joined(separator: " ") }
    }

    /// Open the Library showing just these clips.
    func showInLibrary(_ ids: [String]) {
        libraryShowIDs = Array(Set(ids)).sorted()
        section = .library
    }

    /// Stop checking; the answer is ignored when it comes.
    func cancelChecking() {
        checking?.cancelled = true
        checking?.shown = false
    }

    /// Stop waiting for the app; whatever already arrived is thrown away.
    func cancelReceiving() {
        receivingCancelled = true
        receivingProgress?.cancel()
        receivingAbort?()  // stop waiting even if the app never answers
    }

    func discardReceived(_ files: [ReceivedFile]) async {
        guard !files.isEmpty else { return }
        _ = await perform("imports.discard", ["paths": files.map(\.path)], as: Nothing.self)
    }

    /// Finder and drives hand over a file location. Photos and apps like it
    /// also offer one, but fill it with a still image of a video, so items
    /// that say they come from such an app are never treated as files.
    nonisolated static func isFileOnDisk(_ types: [String]) -> Bool {
        let fromApp = types.contains {
            $0.hasPrefix("com.apple.photos") || $0 == "com.apple.NSFilePromiseItemMetaData"
                || $0 == "com.apple.pasteboard.promised-file-url"
                || $0 == "com.apple.pasteboard.promised-file-content-type"
        }
        return !fromApp && types.contains(UTType.fileURL.identifier)
    }

    /// Ask the app for the movie and copy it into `dir` before the system
    /// deletes its temporary copy (right after the handler returns).
    /// `started` gets the export's progress; `saving` is called once the app
    /// has handed the file over and the copy begins.
    nonisolated static func receive(_ p: NSItemProvider, type: String, into dir: URL,
                                    answer: OneAnswer<ReceivedFile>,
                                    started: @escaping @Sendable (Progress) -> Void,
                                    saving: @escaping @Sendable () -> Void) async throws -> ReceivedFile {
        try await answer.wait { answer in
            let prog = p.loadFileRepresentation(forTypeIdentifier: type) { url, error in
                guard let url else {
                    answer.finish(.failure(error ?? CocoaError(.fileReadUnknown)))
                    return
                }
                saving()
                do {
                    var dest = dir.appendingPathComponent(url.lastPathComponent)
                    var n = 2
                    while FileManager.default.fileExists(atPath: dest.path) {
                        let stem = url.deletingPathExtension().lastPathComponent
                        dest = dir.appendingPathComponent("\(stem) \(n).\(url.pathExtension)")
                        n += 1
                    }
                    try FileManager.default.copyItem(at: url, to: dest)
                    let size = (try? dest.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
                    if !answer.finish(.success(ReceivedFile(path: dest.path, bytes: size))) {
                        try? FileManager.default.removeItem(at: dest)  // arrived after Cancel
                    }
                } catch {
                    answer.finish(.failure(error))
                }
            }
            started(prog)
        }
    }
}

/// Shown in the middle of the window while an app exports dropped videos,
/// which can take a while for long ones.
struct ReceivingCard: View {
    @Environment(AppModel.self) private var model
    let r: Receiving

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text(r.step == .exporting
                     ? "Waiting for \(r.app) to export \(r.total == 1 ? "the video" : "\(r.total) videos")…"
                     : "Saving a copy to the imports folder…")
                    .font(.headline)
            }
            HStack {
                Text(r.name ?? "Video").lineLimit(1).truncationMode(.middle)
                Spacer()
                if r.total > 1 { Text("\(r.index + 1) of \(r.total)").monospacedDigit() }
            }
            .font(.callout).foregroundStyle(.secondary)
            if let f = r.fraction {
                ProgressView(value: f)
            } else {
                ProgressView().progressViewStyle(.linear)
            }
            if r.stalled {
                Text("\(r.app) hasn't sent anything for over a minute. A video stored only in iCloud has to download first; if \(r.app) shows nothing happening, cancel and drag it again.")
                    .font(.caption).foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true)
            }
            HStack {
                Text("Long videos can take a minute or more.").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button("Cancel") { model.cancelReceiving() }
            }
        }
        .padding(16)
        .frame(width: 380)
        .background(.regularMaterial, in: .rect(cornerRadius: 12))
        .shadow(radius: 12)
    }
}

/// Shown while dropped videos are checked against the library, when that
/// takes more than a moment (a big folder on a slow drive).
struct CheckingCard: View {
    @Environment(AppModel.self) private var model
    let c: Checking

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text(c.inPhotos ? "Checking Photos for videos already in your library…"
                                : "Checking for footage already in your library…").font(.headline)
            }
            if c.total > 3 {
                ProgressView(value: Double(c.done), total: Double(c.total))
                Text("\(c.done) of \(c.total) videos").font(.callout).monospacedDigit()
                    .foregroundStyle(.secondary)
            } else {
                ProgressView().progressViewStyle(.linear)
            }
            HStack {
                Spacer()
                Button("Cancel") { model.cancelChecking() }
            }
        }
        .padding(16)
        .frame(width: 380)
        .background(.regularMaterial, in: .rect(cornerRadius: 12))
        .shadow(radius: 12)
    }
}

/// "These aren't in a watched folder": per folder, watch it or import a copy.
/// Videos already in the library are left out, and said so; when that's all
/// of them, it only says so (specs/18).
struct DropSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let drop: PendingDrop
    @State private var choices: [String: DropChoice] = [:]
    @State private var importReceived = true
    @State private var bringBack: Set<String> = []  // deleted clips to import again

    private var plan: DropPlan { drop.plan }
    private var imports: ImportsFolder { plan.imports }

    var body: some View {
        if drop.allKnown { alreadyThere } else { question }
    }

    // MARK: Everything's already there

    private var alreadyThere: some View {
        let known = drop.known
        return VStack(alignment: .leading, spacing: 14) {
            Text(known.count == 1 ? "This video is already in your library"
                                  : "These \(known.count) videos are already in your library")
                .font(.title3.bold())
            Text(drop.notExported.isEmpty ? "Nothing was copied." : "Nothing was exported or copied.")
                .foregroundStyle(.secondary)
            names(known.map(\.label))
            photosProblemNote
            HStack {
                Spacer()
                Button("Show") {
                    model.showInLibrary(known.map(\.clipId))
                    dismiss()
                }
                Button("OK") { dismiss() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
        .frame(width: 440)
    }

    private func names(_ all: [String]) -> some View {
        let shown = Array(all.prefix(8))
        return VStack(alignment: .leading, spacing: 2) {
            ForEach(Array(shown.enumerated()), id: \.offset) { _, n in
                Text(n).lineLimit(1).truncationMode(.middle)
            }
            if all.count > shown.count {
                Text("and \(all.count - shown.count) more").foregroundStyle(.secondary)
            }
        }
        .font(.callout)
    }

    // MARK: The question

    private var question: some View {
        let count = plan.newVideos
        let known = drop.known.count
        return VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text(count == 1 ? "This video isn't in a watched folder"
                     : count == 0 ? "Footage you deleted earlier"
                     : "\(count) videos aren't in a watched folder")
                    .font(.title3.bold())
                if known > 0 {
                    Text(known == 1 ? "1 is already in your library and will be left out."
                                    : "\(known) are already in your library and will be left out.")
                        .foregroundStyle(.secondary)
                }
            }

            ForEach(plan.outside) { g in
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Image(systemName: "folder")
                        Text((g.folder as NSString).lastPathComponent).bold()
                        Text(counts(new: g.videos, bytes: g.bytes, known: g.known.count))
                            .foregroundStyle(.secondary)
                    }
                    Text(g.folder).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    Picker("", selection: binding(g)) {
                        if g.canWatch { Text("Watch this folder").tag(DropChoice.watch) }
                        Text("Import a copy").tag(DropChoice.importCopy)
                        Text("Move into imports").tag(DropChoice.move)
                        Text("Skip").tag(DropChoice.skip)
                    }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                    if !g.canWatch {
                        Text("This is a temporary folder, so it can only be imported.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    if choice(g) == .move {
                        Text("The videos move into the imports folder. From another disk, each is copied and checked first, then the original goes to the Trash. Other files stay where they are.")
                            .font(.caption).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if choice(g) == .importCopy || choice(g) == .move { deletedList(g.deleted) }
                }
            }

            if !drop.received.isEmpty && (plan.received.videos > 0 || !plan.received.deleted.isEmpty) {
                let r = plan.received
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Image(systemName: "film.stack")
                        Text(drop.received.count == 1 ? drop.received[0].name : "Videos from another app").bold()
                        Text(counts(new: r.videos, bytes: r.bytes, known: r.known.count))
                            .foregroundStyle(.secondary)
                    }
                    Picker("", selection: $importReceived) {
                        Text("Import a copy").tag(true)
                        Text("Skip").tag(false)
                    }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                    Text("The app handed over a copy, not a file on disk, so it can only be imported.")
                        .font(.caption).foregroundStyle(.secondary)
                    if importReceived { deletedList(r.deleted) }
                }
            }

            photosProblemNote
            Divider()
            if let problem = imports.problem {
                Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(.orange).font(.callout)
            } else if let path = imports.path {
                Text("Copies go to \(path), in a folder for today. Watched folders are cataloged where they are; nothing is moved.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if !plan.skipped.isEmpty {
                Text("\(plan.skipped.count) item(s) that aren't video will be skipped.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            HStack {
                if known > 0 {
                    Button("Show the Ones Already There") {
                        finish(take: false)
                        model.showInLibrary(drop.known.map(\.clipId))
                    }
                }
                Spacer()
                Button("Cancel", role: .cancel) { finish(take: false) }.keyboardShortcut(.cancelAction)
                Button("Continue") { finish(take: true) }
                    .keyboardShortcut(.defaultAction)
                    .disabled(needsImports && !imports.available)
            }
        }
        .padding(20)
        .frame(width: 540)
        .onAppear {
            for g in plan.outside where choices[g.id] == nil { choices[g.id] = defaultChoice(g) }
        }
    }

    @ViewBuilder private var photosProblemNote: some View {
        if let p = drop.photosProblem {
            VStack(alignment: .leading, spacing: 6) {
                Label(p.text, systemImage: "exclamationmark.triangle")
                    .foregroundStyle(.orange).font(.callout)
                    .fixedSize(horizontal: false, vertical: true)
                if p == .notAllowed {
                    Button("Open Privacy Settings") {
                        NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Photos")!)
                    }
                }
            }
        }
    }

    /// Videos matching clips you deleted: left out unless ticked.
    @ViewBuilder private func deletedList(_ deleted: [KnownVideo]) -> some View {
        if !deleted.isEmpty {
            VStack(alignment: .leading, spacing: 2) {
                Text(deleted.count == 1 ? "1 video is a clip you deleted earlier:"
                                        : "\(deleted.count) videos are clips you deleted earlier:")
                    .font(.callout)
                ForEach(deleted) { v in
                    Toggle(isOn: Binding(
                        get: { bringBack.contains(v.clipId) },
                        set: { if $0 { bringBack.insert(v.clipId) } else { bringBack.remove(v.clipId) } })) {
                        Text("Import \(v.label) again").lineLimit(1).truncationMode(.middle)
                    }
                }
                Text("Importing one again brings the clip back with its projects and notes.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            .padding(.leading, 4)
        }
    }

    private func counts(new: Int, bytes: Int, known: Int) -> String {
        var bits = ["\(new) new video\(new == 1 ? "" : "s")"]
        if new > 0 { bits[0] += ", \(Fmt.bytes(bytes))" }
        if known > 0 { bits.append("\(known) already in your library") }
        return bits.joined(separator: " · ")
    }

    /// Watch when it can be watched; import when there's something new or
    /// deleted to bring back; otherwise there's nothing to do with it.
    private func defaultChoice(_ g: DropGroup) -> DropChoice {
        if g.canWatch { return .watch }
        return g.videos > 0 || !g.deleted.isEmpty ? .importCopy : .skip
    }

    private func choice(_ g: DropGroup) -> DropChoice { choices[g.id] ?? defaultChoice(g) }

    private func binding(_ g: DropGroup) -> Binding<DropChoice> {
        Binding(get: { choice(g) }, set: { choices[g.id] = $0 })
    }

    private var needsImports: Bool {
        (importReceived && !receivedToImport.isEmpty)
            || plan.outside.contains { choice($0) == .importCopy || choice($0) == .move }
    }

    /// Received copies worth importing: new ones, and deleted ones ticked.
    private var receivedToImport: [String] {
        let known = Set(plan.received.known.map(\.path))
        let unticked = Set(plan.received.deleted.filter { !bringBack.contains($0.clipId) }.map(\.path))
        return drop.received.map(\.path).filter { !known.contains($0) && !unticked.contains($0) }
    }

    private func finish(take: Bool) {
        var watch: [String] = []
        var importing: [String] = []
        var moving: [String] = []
        var back: [String] = []
        var leftOut = drop.notExported.count
        if take {
            for g in plan.outside {
                switch choice(g) {
                case .watch: watch.append(g.folder)
                case .importCopy, .move:
                    let ticked = g.deleted.filter { bringBack.contains($0.clipId) }
                    if g.videos > 0 || !ticked.isEmpty {
                        importing += g.dropped
                        if choice(g) == .move { moving += g.dropped }
                    }
                    back += ticked.map(\.clipId)
                    leftOut += g.known.count
                case .skip: break
                }
            }
            if importReceived {
                importing += receivedToImport
                back += plan.received.deleted.filter { bringBack.contains($0.clipId) }.map(\.clipId)
                leftOut += plan.received.known.count
            }
        }
        let keep = Set(importing)
        let discard = drop.received.filter { !keep.contains($0.path) }
        dismiss()
        Task {
            await model.discardReceived(discard)
            if !watch.isEmpty || !importing.isEmpty || !plan.scan.isEmpty {
                await model.takeDrop(watch: watch, importing: importing, moving: moving, bringBack: back,
                                     leftOut: leftOut)
            }
        }
    }
}
