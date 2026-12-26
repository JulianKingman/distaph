// The app's shared state: which library, the engine connection, status
// counts for badges, and the running job.

import AppKit
import Observation
import SwiftUI

enum Phase: Equatable {
    case starting
    case noInstall
    case needsLibrary
    case needsUpgrade(String)
    case ready
    case failed(String)
}

enum AppSection: String, Hashable, CaseIterable, Identifiable {
    case inbox, library, narratives, videos, projects, processing, settings
    var id: String { rawValue }
    var title: String {
        switch self {
        case .inbox: "Inbox"
        case .library: "Library"
        case .narratives: "Narratives"
        case .videos: "Videos"
        case .projects: "Projects"
        case .processing: "Processing"
        case .settings: "Settings"
        }
    }
    var icon: String {
        switch self {
        case .inbox: "tray"
        case .library: "square.grid.2x2"
        case .narratives: "point.3.connected.trianglepath.dotted"
        case .videos: "film.stack"
        case .projects: "folder"
        case .processing: "gearshape.2"
        case .settings: "gearshape"
        }
    }
    /// ⌘1, ⌘2, … in sidebar order.
    var number: Int { Self.allCases.firstIndex(of: self)! + 1 }
    var shortcutKey: KeyEquivalent { KeyEquivalent(Character(String(number))) }
}

struct DeleteRequest: Identifiable {
    let id = UUID()
    let clipIDs: [String]
    let plan: DeletePlan
    let done: () -> Void

    var question: String {
        let n = plan.clips == 1 ? "this clip" : "\(plan.clips) clips"
        return "Move \(n) (\(ByteCountFormatter.string(fromByteCount: Int64(plan.bytes), countStyle: .file))) to the Trash?"
    }
}

/// A job the app is following (processing, a scan, a model download).
struct FollowedJob: Equatable {
    struct StepResult {
        var stage: String
        var summary: String
        var ok: Bool
        var problems: [String]
        var endedAt: Double?
    }
    /// A clip (or shoot) a step started on.
    struct Worked: Identifiable {
        let id: Int
        let stage: String
        let item: String
        let at: Double?
    }

    var meta: JobMeta
    var offset = 0
    var stages: [String] = []  // every step of the run, in order
    var stage: String?
    var done = 0
    var total = 0
    var item: String?
    var etaS: Int?
    var stageSummaries: [StepResult] = []
    var stageStartedAt: [String: Double] = [:]
    var worked: [Worked] = []  // newest last, the last few hundred
    var problems: [String] = []
    var summary: String?
    var finished = false
    var ok = true
    var sawDone = false  // false when finished means it was stopped
    var startedAt: Double?
    var endedAt: Double?
    var doneBytes: Int?
    var totalBytes: Int?

    static func == (a: FollowedJob, b: FollowedJob) -> Bool {
        a.meta == b.meta && a.offset == b.offset && a.finished == b.finished
    }

    var stopped: Bool { finished && !sawDone }

    /// Every problem: each step's, then any that belong to no step.
    var allProblems: [String] {
        var seen = Set<String>()
        return (stageSummaries.flatMap(\.problems) + problems).filter { seen.insert($0).inserted }
    }

    mutating func apply(_ e: JobEvent) {
        if let at = e.at {
            if startedAt == nil { startedAt = at }
        }
        switch e.event {
        case "stage":
            stage = e.stage; done = 0; total = 0; item = nil; etaS = nil
            if let s = e.stage, let at = e.at { stageStartedAt[s] = at }
        case "progress":
            if let s = e.stage { stage = s }
            done = e.done ?? done
            total = e.total ?? total
            if let i = e.item, i != item {
                worked.append(Worked(id: (worked.last?.id ?? -1) + 1, stage: stage ?? "", item: i, at: e.at))
                if worked.count > 400 { worked.removeFirst(worked.count - 400) }
            }
            item = e.item ?? item
            etaS = e.etaS
            doneBytes = e.doneBytes ?? doneBytes
            totalBytes = e.totalBytes ?? totalBytes
        case "start":
            stages = e.stages ?? stages
            totalBytes = e.totalBytes ?? totalBytes
        case "stage_done":
            stageSummaries.append(StepResult(stage: e.stage ?? "", summary: e.summary ?? "",
                                             ok: e.ok ?? true, problems: e.problems ?? [], endedAt: e.at))
        case "done":
            finished = true
            sawDone = true
            ok = e.ok ?? true
            problems = e.problems ?? []
            summary = e.summary
            endedAt = e.at
        default:
            break
        }
    }
}

@MainActor
@Observable
final class AppModel {
    var phase: Phase = .starting
    var appRoot: URL?
    var library: URL = LibraryPointer.current()
    var section: AppSection = .inbox
    var status: AppStatus?
    var projects: [Project] = []
    var jobs: [String: FollowedJob] = [:]  // by kind
    var alert: String?
    var notice: String?
    /// A drop waiting for the user's answer: watch its folders or import copies.
    var pendingDrop: PendingDrop?
    /// Videos an app (Photos) is still exporting for a drop, shown as a card.
    var receiving: Receiving?
    /// Dropped videos being checked against the library (specs/18).
    var checking: Checking?
    /// Clips the Library should show on its own ("Show" after a drop).
    var libraryShowIDs: [String]?
    @ObservationIgnored var receivingProgress: Progress?
    @ObservationIgnored var receivingCancelled = false
    /// Ends the wait for the video in hand at once (Cancel).
    @ObservationIgnored var receivingAbort: (() -> Void)?
    /// Bumped after anything changes the library, so screens reload.
    var revision = 0
    /// Library filter requested from elsewhere (e.g. a project's "Show clips").
    var libraryProjectFilter: String?

    let engine = Engine()
    let updater = Updater()
    /// The window's undo list (Edit › Undo), set by the window.
    var undoManager: UndoManager?
    private var pollTask: Task<Void, Never>?

    // MARK: Start-up

    func start() async {
        phase = .starting
        guard let root = AppPaths.appRoot() else {
            phase = .noInstall
            return
        }
        appRoot = root
        library = LibraryPointer.current()
        updater.start(model: self)
        guard LibraryPointer.isLibrary(library) else {
            phase = .needsLibrary
            return
        }
        await connect()
    }

    func connect() async {
        guard let appRoot else { return }
        LibraryPointer.linkSkill(appRoot: appRoot, library: library)
        engine.onStopped = { [weak self] message in
            self?.phase = .failed(message)
        }
        engine.onUndoable = { [weak self] step, label in
            self?.registerUndo(step: step, label: label)
        }
        engine.onProgress = { [weak self] cmd, done, total in
            if cmd == "sources.drop", self?.checking != nil {
                self?.checking?.done = done
                self?.checking?.total = total
            }
        }
        engine.onChangedElsewhere = { [weak self] in
            Task {
                await self?.changed()
                await self?.resumeRunningJobs()  // processing an assistant started
            }
        }
        undoManager?.removeAllActions()  // steps belong to one engine run
        do {
            switch try await engine.start(appRoot: appRoot, library: library) {
            case .ready:
                phase = .ready
                await refresh()
                await resumeRunningJobs()
                startPolling()
            case .needsUpgrade(let message):
                phase = .needsUpgrade(message)
            }
        } catch {
            phase = .failed(error.localizedDescription)
        }
    }

    func useLibrary(_ url: URL) async {
        do { try LibraryPointer.remember(url) } catch {
            alert = "Couldn't save your library choice: \(error.localizedDescription)"
            return
        }
        engine.stop()
        library = url
        status = nil
        projects = []
        jobs = [:]
        await connect()
    }

    var env: [String: String] {
        AppPaths.environment(appRoot: appRoot ?? URL(fileURLWithPath: "/"), library: library)
    }

    func script(_ name: String) -> URL {
        (appRoot ?? URL(fileURLWithPath: "/")).appendingPathComponent("scripts/\(name)")
    }

    // MARK: Status

    func refresh() async {
        do {
            status = try await engine.call("app.status", as: AppStatus.self)
            projects = try await engine.call("projects.list", as: [Project].self)
        } catch {
            alert = error.localizedDescription
        }
    }

    func changed() async {
        revision += 1
        await refresh()
    }

    /// Run an engine command, show its error if it fails, refresh after.
    @discardableResult
    func perform<T: Decodable>(_ cmd: String, _ args: [String: Any] = [:], as type: T.Type) async -> T? {
        do {
            let r = try await engine.call(cmd, args, as: T.self)
            await changed()
            return r
        } catch {
            alert = error.localizedDescription
            return nil
        }
    }

    // MARK: Deleting footage (specs/10-undo-and-delete.md)

    /// Footage waiting for "Move to the Trash?" (shown by the window).
    var deleteRequest: DeleteRequest?

    /// Ask before deleting: how much, and anything that stops it.
    func askDelete(_ clipIDs: [String], then done: @escaping () -> Void = {}) async {
        do {
            let plan = try await engine.call("inbox.delete_plan", ["clip_ids": clipIDs], as: DeletePlan.self)
            let videos = Set(plan.usedInVideos.values.flatMap { $0 }).sorted()
            if !videos.isEmpty {
                alert = "This footage is used in \(videos.joined(separator: ", ")). Take it out of the video first."
            } else if !plan.offline.isEmpty {
                alert = "Connect the drive with this footage first, so it can go to the Trash:\n" + plan.offline.joined(separator: "\n")
            } else {
                deleteRequest = DeleteRequest(clipIDs: clipIDs, plan: plan, done: done)
            }
        } catch {
            alert = error.localizedDescription
        }
    }

    func confirmDelete(_ r: DeleteRequest) async {
        if await perform("inbox.delete", ["clip_ids": r.clipIDs], as: DeleteResult.self) != nil {
            r.done()
        }
    }

    // MARK: Undo (specs/10-undo-and-delete.md)

    /// Put an engine step on the undo list. Undoing it puts its reverse on
    /// the redo list straight away (under a name the app picks), so Undo and
    /// Redo keep working while the engine is still busy with it.
    private func registerUndo(step: String, label: String) {
        guard let um = undoManager else { return }
        um.registerUndo(withTarget: self) { m in
            let reverse = "app-\(UUID().uuidString)"
            m.registerUndo(step: reverse, label: label)
            Task { await m.applyUndo(step: step, recordAs: reverse) }
        }
        um.setActionName(label)
    }

    private func applyUndo(step: String, recordAs: String) async {
        do {
            try await engine.run("undo.apply", ["step": step, "record_as": recordAs])
            await changed()
        } catch {
            alert = error.localizedDescription
            undoManager?.removeAllActions()  // what's left on the list may no longer fit
        }
    }

    // MARK: Jobs

    var processing: FollowedJob? { jobs["process"] ?? jobs["scan"] }
    var isProcessing: Bool { processing.map { !$0.finished } ?? false }
    /// The run whose problems the Processing page has shown.
    var seenRunLog: String?
    /// The last run had problems and the Processing page hasn't been opened since.
    var unseenProblems: Bool {
        guard let j = processing, j.finished, !j.allProblems.isEmpty else { return false }
        return j.meta.log != seenRunLog
    }

    func startProcess() async {
        guard let meta = await perform("jobs.start", ["kind": "process"], as: JobMeta.self) else { return }
        jobs["process"] = FollowedJob(meta: meta)
    }

    func startScan() async {
        guard let meta = await perform("jobs.start", ["kind": "scan"], as: JobMeta.self) else { return }
        jobs["scan"] = FollowedJob(meta: meta)
    }

    func startDownload(repo: String) async {
        guard let meta = await perform("jobs.start", ["kind": "download", "repo": repo], as: JobMeta.self) else { return }
        jobs[meta.kind] = FollowedJob(meta: meta)
    }

    func stopJob(_ kind: String) async {
        _ = try? await engine.call("jobs.stop", ["kind": kind], as: Bool.self)
    }

    /// Stop processing and looking for footage, for quitting (specs/13-one-engine.md §6).
    func stopProcessing() async {
        for kind in ["process", "scan"] where jobs[kind].map({ !$0.finished }) ?? false {
            await stopJob(kind)
        }
    }

    func resumeRunningJobs() async {
        guard let running = try? await engine.call("jobs.running", as: [JobMeta].self) else { return }
        for meta in running where jobs[meta.kind] == nil {
            jobs[meta.kind] = FollowedJob(meta: meta)
        }
    }

    private func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            var ticks = 0
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                guard let self else { return }
                await self.pollJobs()
                ticks += 1
                if ticks % 15 == 0, !self.jobs.values.contains(where: { !$0.finished }) {
                    await self.refresh()  // notice sources coming and going
                }
            }
        }
    }

    private func pollJobs() async {
        for (kind, job) in jobs where !job.finished {
            guard let read = try? await engine.call(
                "jobs.read", ["log": job.meta.log, "offset": job.offset], as: JobRead.self) else { continue }
            var j = job
            j.offset = read.offset
            for e in read.events { j.apply(e) }
            if !j.finished, !(await isAlive(j.meta)) {
                j.finished = true  // stopped without a final word (e.g. stopped by you)
            }
            jobs[kind] = j
            if j.finished, kind == "resolve" {
                jobs[kind] = nil
                if j.ok { notice = j.summary ?? "Imported into Resolve." }
                else { alert = j.problems.joined(separator: "\n") }
            } else if j.finished {
                await changed()
            } else if read.events.contains(where: { $0.event == "stage_done" }) {
                await changed()  // new clips show up as each stage finishes
            }
        }
    }

    private func isAlive(_ meta: JobMeta) async -> Bool {
        let running = (try? await engine.call("jobs.running", as: [JobMeta].self)) ?? []
        return running.contains(meta)
    }

    /// A past run, read whole from its log.
    func readRun(_ log: String, kind: String) async -> FollowedJob? {
        let read: JobRead
        do { read = try await engine.call("jobs.read", ["log": log, "offset": 0], as: JobRead.self) }
        catch { alert = error.localizedDescription; return nil }
        var j = FollowedJob(meta: JobMeta(kind: kind, pid: 0, log: log, started: ""))
        for e in read.events { j.apply(e) }
        j.finished = true
        return j
    }

    /// Processing runs and footage scans, newest first.
    func runHistory() async -> [RunSummary] {
        do { return try await engine.call("jobs.history", as: [RunSummary].self) }
        catch { alert = error.localizedDescription; return [] }
    }

    func processingStatus() async -> ProcessingStatus? {
        do { return try await engine.call("processing.status", as: ProcessingStatus.self) }
        catch { alert = error.localizedDescription; return nil }
    }

    // MARK: Sources and drops

    func addSource(_ url: URL) async {
        if await perform("sources.add", ["path": url.path], as: Nothing.self) != nil {
            await startScan()
        }
    }

    // MARK: Helpers

    func projectTitle(_ slug: String) -> String {
        projects.first { $0.slug == slug }?.title ?? slug
    }

    /// "Example Studio › Stage Lighting"
    func projectPath(_ slug: String) -> String {
        var parts: [String] = []
        var s = ""
        for piece in slug.split(separator: "/") {
            s = s.isEmpty ? String(piece) : s + "/" + piece
            parts.append(projectTitle(s))
        }
        return parts.joined(separator: " › ")
    }
}
