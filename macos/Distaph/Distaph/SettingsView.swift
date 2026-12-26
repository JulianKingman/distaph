// Settings: footage sources, local models, Claude, AI assistants, and the library itself.

import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var model
    @State private var models: [ModelInfo] = []
    @State private var claude: ClaudeInfo?
    @State private var assistants: AssistantsInfo?
    @State private var imports: ImportsFolder?
    @State private var assistantsBusy = false
    @State private var confirmRemove: Source?
    @State private var renaming: Source?
    @State private var newName = ""
    @State private var restore: String?
    @State private var restoring = false
    @State private var restoreReady = false
    @State private var confirmRestore = false

    var body: some View {
        Form {
            Section {
                ForEach(model.status?.stats.sources ?? []) { s in
                    HStack {
                        Image(systemName: s.available ? "externaldrive.fill" : "externaldrive.badge.xmark")
                            .foregroundStyle(s.available ? Color.primary : Color.secondary)
                        VStack(alignment: .leading) {
                            Text(s.name)
                            Text(s.path + (s.available ? "" : " — not connected")).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Menu {
                            Button("Rename…") { newName = s.name; renaming = s }
                            Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: s.path)]) }
                                .disabled(!s.available)
                            Divider()
                            Button("Stop Watching…", role: .destructive) { confirmRemove = s }
                        } label: { Image(systemName: "ellipsis.circle") }
                            .menuStyle(.borderlessButton).fixedSize()
                    }
                }
                if let f = imports { importsRow(f) }
                HStack {
                    Button("Add a Folder or Drive…") { addSource() }
                    Spacer()
                    Button("Look for New Footage") { Task { await model.startScan() } }.disabled(model.isProcessing)
                }
            } header: {
                Text("Footage sources")
            } footer: {
                Text("Distaph catalogs footage where it is and never moves it. Only footage you choose to import when dropping it is copied, into the imports folder. Clips on a drive that isn't connected stay in your library; they just won't play until it's back.")
            }

            Section {
                ForEach(models) { m in
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(m.label)
                            Text(m.about).font(.caption).foregroundStyle(.secondary)
                            if let repo = m.repo { Text(repo).font(.caption2.monospaced()).foregroundStyle(.tertiary) }
                        }
                        Spacer()
                        modelState(m)
                    }
                }
            } header: {
                Text("Local models")
            } footer: {
                Text("These run on this Mac. Nothing leaves it.")
            }

            Section("Claude") {
                if let c = claude {
                    if c.installed && c.signedIn {
                        Label("Claude Code is ready\(c.method.map { " (\($0))" } ?? "")", systemImage: "checkmark.circle")
                    } else if c.installed {
                        Label("Claude Code is installed but not signed in. Run `claude` in Terminal to sign in.", systemImage: "person.crop.circle.badge.exclamationmark")
                    } else {
                        Label("Claude Code isn't installed. It's optional: it helps build videos.", systemImage: "info.circle")
                    }
                    if let p = c.problem { Text(p).font(.caption.monospaced()) }
                } else {
                    ProgressView().controlSize(.small)
                }
            }

            assistantsSection

            Section {
                LabeledContent("Library", value: model.library.path)
                HStack {
                    Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([model.library]) }
                    Button("Use a Different Library…") { model.phase = .needsLibrary }
                }
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text("Original file names")
                        Spacer()
                        Button("Check…") { Task { await restoreNames(apply: false) } }.disabled(restoring)
                    }
                    Text("Footage archived by older versions of Distaph was renamed to codes. This gives those files their original names back, using the old catalog kept when the library was updated. The drive must be connected.")
                        .font(.caption).foregroundStyle(.secondary)
                    if let restore {
                        Text(restore).font(.caption.monospaced()).textSelection(.enabled).lineLimit(12)
                    }
                    if restoreReady {
                        Button("Rename the Files…") { confirmRestore = true }.disabled(restoring)
                    }
                }
            } header: {
                Text("Library")
            }

            UpdateSettings()
        }
        .formStyle(.grouped)
        .navigationTitle("Settings")
        .task(id: model.revision) { await load() }
        .confirmationDialog("Stop watching \(confirmRemove?.name ?? "")?", isPresented: Binding(
            get: { confirmRemove != nil }, set: { if !$0 { confirmRemove = nil } }), presenting: confirmRemove) { s in
            Button("Stop Watching", role: .destructive) {
                Task { await model.perform("sources.remove", ["path": s.path], as: Nothing.self) }
            }
        } message: { _ in
            Text("Distaph stops looking in this folder for new footage. Clips already in your library stay, and nothing on disk changes.")
        }
        .confirmationDialog("Give archived files their original names?", isPresented: $confirmRestore) {
            Button("Rename") { Task { await restoreNames(apply: true) } }
        } message: {
            Text("Only file names change, as listed above. Distaph keeps track of each file through the rename.")
        }
        .alert("Rename source", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
            TextField("Name", text: $newName)
            Button("Rename") {
                if let s = renaming { Task { await model.perform("sources.rename", ["path": s.path, "name": newName], as: Nothing.self) } }
            }
            Button("Cancel", role: .cancel) {}
        }
    }

    @ViewBuilder
    private var assistantsSection: some View {
        Section {
            if let a = assistants {
                Toggle("Let AI assistants use this library", isOn: Binding(
                    get: { a.enabled },
                    set: { on in Task { await assistantsCall("assistants.set_enabled", ["enabled": on]) } }))
                    .disabled(assistantsBusy)
                if a.enabled, let problem = a.problem {
                    Label(problem, systemImage: "exclamationmark.triangle").font(.caption)
                } else if a.enabled, let command = a.command {
                    ForEach(a.clients.filter(\.installed)) { c in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(c.name)
                                if let note = c.note, c.connected || note.hasPrefix("Couldn") {
                                    Text(note).font(.caption).foregroundStyle(.secondary)
                                }
                            }
                            Spacer()
                            if c.connected {
                                Label("Connected", systemImage: "checkmark.circle").foregroundStyle(.secondary)
                                Button("Disconnect") { Task { await assistantsCall("assistants.disconnect", ["client": c.id]) } }
                                    .disabled(assistantsBusy)
                            } else {
                                Button("Connect") { Task { await assistantsCall("assistants.connect", ["client": c.id]) } }
                                    .disabled(assistantsBusy)
                            }
                        }
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Another assistant").font(.callout)
                        Text("Add an MCP server to its settings that runs this command:")
                            .font(.caption).foregroundStyle(.secondary)
                        HStack {
                            Text(command).font(.caption.monospaced()).textSelection(.enabled)
                                .lineLimit(1).truncationMode(.middle)
                            Spacer()
                            Button("Copy") {
                                NSPasteboard.general.clearContents()
                                NSPasteboard.general.setString(command, forType: .string)
                            }.controlSize(.small)
                        }
                    }
                    if a.sessions.isEmpty {
                        Text("No assistant is using the library right now.").font(.caption).foregroundStyle(.secondary)
                    } else {
                        let names = a.sessions.map { $0.client ?? "An assistant" }
                        Label("In use now: " + names.joined(separator: ", "), systemImage: "dot.radiowaves.left.and.right")
                            .font(.caption)
                    }
                }
            } else {
                ProgressView().controlSize(.small)
            }
        } header: {
            Text("Assistants")
        } footer: {
            Text("Assistants such as Claude Code and Codex can search your library, read transcripts and look at frames from your footage. Turned off, they get nothing. They never move, rename or delete footage.")
        }
    }

    private func assistantsCall(_ cmd: String, _ args: [String: Any]) async {
        assistantsBusy = true
        defer { assistantsBusy = false }
        if let r = await model.perform(cmd, args, as: AssistantsInfo.self) { assistants = r }
    }

    @ViewBuilder
    private func modelState(_ m: ModelInfo) -> some View {
        let kind = m.repo.map { "download-" + $0.replacingOccurrences(of: "/", with: "--") }
        if let kind, let job = model.jobs[kind], !job.finished {
            VStack(alignment: .trailing) {
                if let done = job.doneBytes, let total = job.totalBytes, total > 0 {
                    ProgressView(value: Double(done), total: Double(total)).frame(width: 140)
                    Text("\(Fmt.bytes(done)) of \(Fmt.bytes(total))").font(.caption).monospacedDigit()
                } else {
                    ProgressView().controlSize(.small)
                }
                Button("Stop") { Task { await model.stopJob(kind) } }.controlSize(.small)
            }
        } else if m.repo == nil {
            Text("Not set").foregroundStyle(.secondary)
        } else if m.installed {
            Label(Fmt.bytes(m.sizeBytes), systemImage: "checkmark.circle").foregroundStyle(.secondary)
        } else {
            VStack(alignment: .trailing) {
                if let kind, let job = model.jobs[kind], job.finished, !job.ok {
                    Text(job.problems.first ?? "Download failed").font(.caption).foregroundStyle(.red)
                }
                Button(m.partial ? "Finish Download" : "Download") {
                    if let repo = m.repo { Task { await model.startDownload(repo: repo) } }
                }
            }
        }
    }

    @ViewBuilder
    private func importsRow(_ f: ImportsFolder) -> some View {
        HStack {
            Image(systemName: "square.and.arrow.down").foregroundStyle(f.available ? Color.primary : Color.secondary)
            VStack(alignment: .leading) {
                Text("Imports folder")
                if let path = f.path {
                    Text(path + (f.chosen ? "" : " (inside the first watched folder)"))
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let problem = f.problem { Text(problem).font(.caption).foregroundStyle(.orange) }
            }
            Spacer()
            Menu {
                Button("Choose a Folder…") { chooseImports() }
                if f.chosen {
                    Button("Use the First Watched Folder") { Task { await setImports(nil) } }
                }
                if let path = f.path {
                    Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]) }
                        .disabled(!FileManager.default.fileExists(atPath: path))
                }
            } label: { Image(systemName: "ellipsis.circle") }
                .menuStyle(.borderlessButton).fixedSize()
        }
    }

    private func chooseImports() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        panel.prompt = "Import Here"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task { await setImports(url.path) }
    }

    private func setImports(_ path: String?) async {
        let args: [String: Any] = path.map { ["path": $0] } ?? [:]
        if let f = await model.perform("imports.set", args, as: ImportsFolder.self) { imports = f }
    }

    private func load() async {
        do {
            imports = try await model.engine.call("imports.folder", as: ImportsFolder.self)
            models = try await model.engine.call("settings.models", as: [ModelInfo].self)
            if claude == nil { claude = try await model.engine.call("settings.claude", as: ClaudeInfo.self) }
            if assistants == nil { assistants = try await model.engine.call("assistants.status", as: AssistantsInfo.self) }
        } catch { model.alert = error.localizedDescription }
    }

    private func addSource() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.prompt = "Watch This Folder"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        Task { await model.addSource(url) }
    }

    private func restoreNames(apply: Bool) async {
        restoring = true
        defer { restoring = false }
        let r = await runScript(model.script("restore-names"), apply ? ["--apply"] : [], env: model.env, cwd: model.library)
        restore = (r.stdout + r.stderr).trimmingCharacters(in: .whitespacesAndNewlines)
        restoreReady = !apply && r.status == 0
        if apply { await model.startScan() }
    }
}
