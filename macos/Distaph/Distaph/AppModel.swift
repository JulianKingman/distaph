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
    case inbox, library, videos, projects, settings
    var id: String { rawValue }
    var title: String {
        switch self {
        case .inbox: "Inbox"
        case .library: "Library"
        case .videos: "Videos"
        case .projects: "Projects"
        case .settings: "Settings"
        }
    }
    var icon: String {
        switch self {
        case .inbox: "tray"
        case .library: "square.grid.2x2"
        case .videos: "film.stack"
        case .projects: "folder"
        case .settings: "gearshape"
        }
    }
}

/// A job the app is following (processing, a scan, a model download).
struct FollowedJob: Equatable {
    var meta: JobMeta
    var offset = 0
    var stage: String?
    var done = 0
    var total = 0
    var item: String?
    var etaS: Int?
    var stageSummaries: [(stage: String, summary: String, ok: Bool)] = []
    var problems: [String] = []
    var summary: String?
    var finished = false
    var ok = true
    var doneBytes: Int?
    var totalBytes: Int?

    static func == (a: FollowedJob, b: FollowedJob) -> Bool {
        a.meta == b.meta && a.offset == b.offset && a.finished == b.finished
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
    /// Bumped after anything changes the library, so screens reload.
    var revision = 0
    /// Library filter requested from elsewhere (e.g. a project's "Show clips").
    var libraryProjectFilter: String?

    let engine = Engine()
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

    // MARK: Jobs

    var processing: FollowedJob? { jobs["process"] ?? jobs["scan"] }
    var isProcessing: Bool { processing.map { !$0.finished } ?? false }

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

    private func resumeRunningJobs() async {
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
            for e in read.events { apply(e, to: &j) }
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

    private func apply(_ e: JobEvent, to j: inout FollowedJob) {
        switch e.event {
        case "stage":
            j.stage = e.stage; j.done = 0; j.total = 0; j.item = nil; j.etaS = nil
        case "progress":
            if let s = e.stage { j.stage = s }
            j.done = e.done ?? j.done
            j.total = e.total ?? j.total
            j.item = e.item ?? j.item
            j.etaS = e.etaS
            j.doneBytes = e.doneBytes ?? j.doneBytes
            j.totalBytes = e.totalBytes ?? j.totalBytes
        case "start":
            j.totalBytes = e.totalBytes ?? j.totalBytes
        case "stage_done":
            j.stageSummaries.append((e.stage ?? "", e.summary ?? "", e.ok ?? true))
        case "done":
            j.finished = true
            j.ok = e.ok ?? true
            j.problems = e.problems ?? []
            j.summary = e.summary
        default:
            break
        }
    }

    // MARK: Sources and drops

    func addSource(_ url: URL) async {
        if await perform("sources.add", ["path": url.path], as: Nothing.self) != nil {
            await startScan()
        }
    }

    func drop(_ urls: [URL]) async {
        guard let plan = await perform("sources.drop", ["paths": urls.map(\.path)], as: DropPlan.self) else { return }
        jobs["scan"] = FollowedJob(meta: plan.job)
        if !plan.newSources.isEmpty {
            notice = "Added as a source: " + plan.newSources.map { ($0 as NSString).lastPathComponent }.joined(separator: ", ")
                + ". Distaph is cataloging it where it is — nothing is copied."
        }
    }

    // MARK: Helpers

    func projectTitle(_ slug: String) -> String {
        projects.first { $0.slug == slug }?.title ?? slug
    }

    /// "Kingman Studios › Mask Projections"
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
