// Dropping footage on the window (specs/16-drop-and-import.md).
//
// Footage already in a watched folder is scanned straight away. Anything else
// gets a question: watch the folder it's in, or import a copy. Apps that don't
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
}

enum DropChoice: Hashable { case watch, importCopy, skip }

/// What the "receiving" card shows while an app exports dropped videos.
struct Receiving: Equatable {
    enum Step { case exporting, saving }
    let app: String          // "Photos", or "the app"
    let total: Int
    var index = 0            // the one in hand, from 0
    var name: String?
    var step = Step.exporting
    var fraction: Double?    // nil while the app gives no measure
}

extension AppModel {
    /// Everything that was dragged in, sorted into files on disk and videos
    /// handed over by an app.
    func receiveDrop(_ providers: [NSItemProvider]) async {
        var urls: [URL] = []
        var promised: [(NSItemProvider, String)] = []
        var notVideo: [String] = []
        for p in providers {
            let types = p.registeredTypeIdentifiers
            log.notice("drop item offers: \(types.joined(separator: ", "), privacy: .public)")
            if Self.isFileOnDisk(types) {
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
        if !promised.isEmpty {
            let fromPhotos = promised.contains { $0.0.registeredTypeIdentifiers.contains { $0.hasPrefix("com.apple.photos") } }
            receiving = Receiving(app: fromPhotos ? "Photos" : "the app", total: promised.count)
            receivingCancelled = false
            defer { receiving = nil; receivingProgress = nil }
            // Progress objects don't notify SwiftUI; read them a few times a second.
            let ticker = Task { [weak self] in
                while !Task.isCancelled {
                    if let self, let p = self.receivingProgress, self.receiving?.step == .exporting {
                        self.receiving?.fraction = p.isIndeterminate ? nil : p.fractionCompleted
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
                    let file = try await Self.receive(
                        p, type: type, into: URL(fileURLWithPath: dir.path),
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

        guard !urls.isEmpty || !received.isEmpty else {
            if !notVideo.isEmpty { notice = "Nothing to add: only videos can be added." }
            return
        }
        guard let plan = await perform("sources.drop", ["paths": urls.map(\.path)], as: DropPlan.self) else { return }
        let skipped = plan.skipped.count + notVideo.count
        if plan.outside.isEmpty && received.isEmpty {
            if !plan.scan.isEmpty { await takeDrop(watch: [], importing: []) }
            if skipped > 0 { notice = "Skipped \(skipped) item(s) that aren't video." }
            return
        }
        pendingDrop = PendingDrop(plan: plan, received: received)
    }

    /// The user's answer. One job watches, imports and scans.
    func takeDrop(watch: [String], importing: [String]) async {
        guard let r = await perform("sources.take_drop", ["watch": watch, "import": importing],
                                    as: TakenDrop.self) else { return }
        jobs["scan"] = FollowedJob(meta: r.job)
        var bits: [String] = []
        if !watch.isEmpty {
            bits.append("Now watching " + watch.map { ($0 as NSString).lastPathComponent }.joined(separator: ", ")
                        + ". Footage there stays where it is.")
        }
        if !importing.isEmpty { bits.append("Importing copies…") }
        if !bits.isEmpty { notice = bits.joined(separator: " ") }
    }

    /// Stop waiting for the app; whatever already arrived is thrown away.
    func cancelReceiving() {
        receivingCancelled = true
        receivingProgress?.cancel()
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
                                    started: @escaping @Sendable (Progress) -> Void,
                                    saving: @escaping @Sendable () -> Void) async throws -> ReceivedFile {
        try await withCheckedThrowingContinuation { (cont: CheckedContinuation<ReceivedFile, Error>) in
            let prog = p.loadFileRepresentation(forTypeIdentifier: type) { url, error in
                guard let url else {
                    cont.resume(throwing: error ?? CocoaError(.fileReadUnknown))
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
                    cont.resume(returning: ReceivedFile(path: dest.path, bytes: size))
                } catch {
                    cont.resume(throwing: error)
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

/// "These aren't in a watched folder": per folder, watch it or import a copy.
struct DropSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss
    let drop: PendingDrop
    @State private var choices: [String: DropChoice] = [:]
    @State private var importReceived = true

    private var imports: ImportsFolder { drop.plan.imports }
    private var count: Int { drop.plan.outside.reduce(0) { $0 + $1.videos } + drop.received.count }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(count == 1 ? "This video isn't in a watched folder" : "\(count) videos aren't in a watched folder")
                .font(.title3.bold())

            ForEach(drop.plan.outside) { g in
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Image(systemName: "folder")
                        Text((g.folder as NSString).lastPathComponent).bold()
                        Text("\(g.videos) video\(g.videos == 1 ? "" : "s"), \(Fmt.bytes(g.bytes))")
                            .foregroundStyle(.secondary)
                    }
                    Text(g.folder).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                    Picker("", selection: binding(g)) {
                        if g.canWatch { Text("Watch this folder").tag(DropChoice.watch) }
                        Text("Import a copy").tag(DropChoice.importCopy)
                        Text("Skip").tag(DropChoice.skip)
                    }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                    if !g.canWatch {
                        Text("This is a temporary folder, so it can only be imported.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }

            if !drop.received.isEmpty {
                let bytes = drop.received.reduce(0) { $0 + $1.bytes }
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Image(systemName: "film.stack")
                        Text(drop.received.count == 1 ? drop.received[0].name : "\(drop.received.count) videos from another app").bold()
                        Text(Fmt.bytes(bytes)).foregroundStyle(.secondary)
                    }
                    Picker("", selection: $importReceived) {
                        Text("Import a copy").tag(true)
                        Text("Skip").tag(false)
                    }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                    Text("The app handed over a copy, not a file on disk, so it can only be imported.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }

            Divider()
            if let problem = imports.problem {
                Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(.orange).font(.callout)
            } else if let path = imports.path {
                Text("Copies go to \(path), in a folder for today. Watched folders are cataloged where they are; nothing is moved.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            if !drop.plan.skipped.isEmpty {
                Text("\(drop.plan.skipped.count) item(s) that aren't video will be skipped.")
                    .font(.caption).foregroundStyle(.secondary)
            }

            HStack {
                Spacer()
                Button("Cancel", role: .cancel) { finish(take: false) }.keyboardShortcut(.cancelAction)
                Button("Continue") { finish(take: true) }
                    .keyboardShortcut(.defaultAction)
                    .disabled(needsImports && !imports.available)
            }
        }
        .padding(20)
        .frame(width: 520)
        .onAppear {
            for g in drop.plan.outside where choices[g.id] == nil {
                choices[g.id] = g.canWatch ? .watch : .importCopy
            }
        }
    }

    private func binding(_ g: DropGroup) -> Binding<DropChoice> {
        Binding(get: { choices[g.id] ?? (g.canWatch ? .watch : .importCopy) },
                set: { choices[g.id] = $0 })
    }

    private var needsImports: Bool {
        (importReceived && !drop.received.isEmpty)
            || drop.plan.outside.contains { (choices[$0.id] ?? .watch) == .importCopy }
    }

    private func finish(take: Bool) {
        let plan = drop.plan
        let received = drop.received
        var watch: [String] = []
        var importing: [String] = []
        if take {
            for g in plan.outside {
                switch choices[g.id] ?? (g.canWatch ? .watch : .importCopy) {
                case .watch: watch.append(g.folder)
                case .importCopy: importing += g.dropped
                case .skip: break
                }
            }
            if importReceived { importing += received.map(\.path) }
        }
        let discard = (take && importReceived) ? [] : received
        dismiss()
        Task {
            await model.discardReceived(discard)
            if !watch.isEmpty || !importing.isEmpty || !plan.scan.isEmpty {
                await model.takeDrop(watch: watch, importing: importing)
            }
        }
    }
}
