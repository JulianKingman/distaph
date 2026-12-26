// Updating from inside the app (specs/23-updating.md). scripts/update does
// the work; this decides when, and shows how it's going.

import AppKit
import SwiftUI

struct UpdateStatus: Decodable {
    struct Version: Decodable {
        let commit: String
        let date: String
    }
    struct Change: Decodable {
        let kind: String?
        let text: String
    }
    let state: String  // up_to_date, available, ready, blocked, failed
    let reason: String?
    let installed: Version?
    let latest: Version?
    let changes: [Change]
}

private struct UpdateResult: Decodable {
    let ok: Bool?
    let message: String?
}

private struct InstallerStarted: Decodable {
    let started: Bool
}

@MainActor
@Observable
final class Updater {
    enum Activity { case checking, preparing }

    private(set) var status: UpdateStatus?
    private(set) var activity: Activity?
    /// Why the last check or build couldn't run (no connection, say).
    private(set) var problem: String?
    private(set) var lastChecked = UserDefaults.standard.object(forKey: "updates.lastChecked") as? Date
    var showSheet = false
    var automatic = UserDefaults.standard.object(forKey: "updates.automatic") as? Bool ?? true {
        didSet {
            UserDefaults.standard.set(automatic, forKey: "updates.automatic")
            if automatic { Task { await check(automatically: true) } }
        }
    }
    /// Off in debug builds, and when the app isn't inside its checkout.
    private(set) var available = false

    @ObservationIgnored private weak var model: AppModel?
    @ObservationIgnored private var reopenAfterQuit = false

    var isReady: Bool { status?.state == "ready" && activity == nil }

    /// On opening: say how the last install went, then check now and daily.
    func start(model: AppModel) {
        guard self.model == nil else { return }  // "Try Again" starts the app model again
        self.model = model
        #if !DEBUG
        guard let root = model.appRoot,
              Bundle.main.bundleURL.deletingLastPathComponent().resolvingSymlinksInPath().path
                == root.resolvingSymlinksInPath().path else { return }
        available = true
        Task { [weak self] in
            await self?.reportLastInstall()
            await self?.refresh()
            var firstTime = true
            while let self {
                let due = self.lastChecked.map { Date.now.timeIntervalSince($0) > 24 * 3600 } ?? true
                if self.automatic, firstTime || due { await self.check(automatically: true) }
                firstTime = false
                try? await Task.sleep(for: .seconds(3600))
            }
        }
        #endif
    }

    /// Distaph › Check for Updates…
    func checkNow() {
        showSheet = true
        guard !isReady else { return }
        Task { await check(automatically: false) }
    }

    private func check(automatically: Bool) async {
        guard available, activity == nil else { return }
        defer { activity = nil }
        do {
            activity = .checking
            status = try await run("check", as: UpdateStatus.self)
            lastChecked = .now
            UserDefaults.standard.set(lastChecked, forKey: "updates.lastChecked")
            problem = nil
            // A version that didn't build is only tried again when asked.
            let state = status?.state
            if state == "available" || (state == "failed" && !automatically) {
                activity = .preparing
                status = try await run("prepare", as: UpdateStatus.self)
            }
        } catch {
            problem = error.localizedDescription
        }
    }

    private func refresh() async {
        do { status = try await run("status", as: UpdateStatus.self) }
        catch { problem = error.localizedDescription }
    }

    private func reportLastInstall() async {
        do {
            let r = try await run("result", as: UpdateResult.self)
            if r.ok == true { model?.notice = r.message }
            else if r.ok == false { model?.alert = r.message }
        } catch {
            problem = error.localizedDescription
        }
    }

    // MARK: Installing

    func restart() {
        reopenAfterQuit = true
        showSheet = false
        // Let the sheet close first: a window showing one refuses to quit.
        Task {
            try? await Task.sleep(for: .milliseconds(400))
            NSApp.terminate(nil)
            reopenAfterQuit = false  // still here: quitting was cancelled
        }
    }

    /// Hand a prepared update to the installer, which waits for Distaph to
    /// be gone. Called as the app quits, so this waits for the handover.
    func installOnQuit() {
        guard available, isReady, let model else { return }
        let p = Process()
        p.executableURL = model.script("update")
        p.arguments = ["install", "--pid", String(ProcessInfo.processInfo.processIdentifier)]
            + (reopenAfterQuit ? ["--reopen"] : [])
        p.environment = model.env
        p.standardOutput = FileHandle.nullDevice
        p.standardInput = FileHandle.nullDevice
        do {
            try p.run()
            p.waitUntilExit()
        } catch {
            NSLog("Distaph couldn't start its installer: %@", error.localizedDescription)
        }
    }

    private func run<T: Decodable>(_ command: String, as type: T.Type) async throws -> T {
        guard let model, let root = model.appRoot else { throw EngineError(message: "Distaph's scripts weren't found.") }
        let r = await runScript(model.script("update"), [command], env: model.env, cwd: root)
        guard r.status == 0 else {
            throw EngineError(message: r.stderr.trimmingCharacters(in: .whitespacesAndNewlines))
        }
        return try Engine.decoder.decode(T.self, from: Data(r.stdout.utf8))
    }
}

// MARK: - Views

/// At the bottom of the sidebar, once an update only needs a restart.
struct UpdateReadyButton: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        if model.updater.isReady {
            Button { model.updater.showSheet = true } label: {
                Label("Update ready", systemImage: "arrow.down.circle.fill").frame(maxWidth: .infinity)
            }
            .controlSize(.large)
            .padding(.horizontal, 10).padding(.top, 8)
        }
    }
}

struct UpdateSheet: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let u = model.updater
        VStack(alignment: .leading, spacing: 14) {
            Text(title(u)).font(.title2.bold())
            if u.activity == .checking {
                ProgressView().controlSize(.small)
            } else if u.activity == .preparing {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small)
                    Text("Building the new version. You can keep working; closing this doesn't stop it.")
                        .foregroundStyle(.secondary)
                }
                changes(u.status)
            } else if let problem = u.problem {
                detail(problem)
            } else if let s = u.status {
                if let reason = s.reason { detail(reason) }
                else if s.state == "up_to_date", let v = s.installed {
                    Text("Version from \(v.date) (\(v.commit)).").foregroundStyle(.secondary)
                }
                else { changes(s) }
            }
            if u.isReady, model.isProcessing {
                Text("Footage is being processed. You can restart once that's finished.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            HStack {
                Spacer()
                if u.isReady {
                    Button("Later") { u.showSheet = false }.keyboardShortcut(.cancelAction)
                        .help("The update is installed when you next quit Distaph.")
                    Button("Restart to Update") { u.restart() }.keyboardShortcut(.defaultAction)
                        .disabled(model.isProcessing)
                } else {
                    if u.activity == nil, u.problem != nil || u.status?.state == "failed" {
                        Button("Try Again") { u.checkNow() }
                    }
                    Button("Close") { u.showSheet = false }.keyboardShortcut(.cancelAction)
                }
            }
        }
        .padding(20)
        .frame(width: 480)
    }

    private func title(_ u: Updater) -> String {
        switch u.activity {
        case .checking: return "Checking for updates…"
        case .preparing: return "Getting the update ready…"
        case nil: break
        }
        if u.problem != nil { return "Couldn't check for updates" }
        switch u.status?.state {
        case "up_to_date": return "Distaph is up to date"
        case "ready": return "An update is ready"
        case "available": return "An update is available"
        case "failed": return "The update couldn't be built"
        default: return "Distaph can't update itself"
        }
    }

    private func detail(_ text: String) -> some View {
        ScrollView {
            Text(text).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxHeight: 220).fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func changes(_ s: UpdateStatus?) -> some View {
        if let list = s?.changes {
            if list.isEmpty {
                Text("Nothing you'd notice: this one only changes how Distaph works inside.").foregroundStyle(.secondary)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(Array(list.enumerated()), id: \.offset) { _, c in
                            VStack(alignment: .leading, spacing: 1) {
                                if let kind = c.kind { Text(kind).font(.caption.bold()).foregroundStyle(.secondary) }
                                Text(c.text)
                            }
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 300).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

struct UpdateSettings: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var u = model.updater
        Section {
            if u.available {
                Toggle("Update automatically", isOn: $u.automatic)
                if let v = u.status?.installed {
                    LabeledContent("Installed version", value: "\(v.date) (\(v.commit))")
                }
                LabeledContent("Last checked", value: u.lastChecked.map { $0.formatted(date: .abbreviated, time: .shortened) } ?? "Never")
                if let why = u.problem ?? u.status?.reason {
                    Label(why, systemImage: "exclamationmark.triangle").font(.caption).lineLimit(6).textSelection(.enabled)
                }
                Button(u.isReady ? "Update Ready…" : "Check for Updates…") { u.checkNow() }
            } else {
                Text("This copy of Distaph was built for development, so it doesn't update itself.").foregroundStyle(.secondary)
            }
        } header: {
            Text("Updates")
        } footer: {
            Text("New versions are built in the background, and installed when you restart or quit Distaph.")
        }
    }
}
