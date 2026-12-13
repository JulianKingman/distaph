// First run: choose or create a library. And the one-time upgrade for a
// library made before the app.

import SwiftUI

struct SetupView: View {
    @Environment(AppModel.self) private var model
    @State private var working = false
    @State private var output = ""

    var body: some View {
        VStack(spacing: 18) {
            Image(systemName: "film.stack").font(.system(size: 44)).foregroundStyle(.tint)
            Text("Choose your Distaph library").font(.largeTitle.bold())
            Text("The library is a small folder that holds Distaph's catalog, your projects and your videos. Your footage stays where it is — Distaph only keeps track of it.")
                .multilineTextAlignment(.center).frame(maxWidth: 520).foregroundStyle(.secondary)
            HStack(spacing: 12) {
                Button("Open an Existing Library…") { openExisting() }
                Button("Create a New Library…") { createNew() }.buttonStyle(.borderedProminent)
            }
            .disabled(working)
            if working { ProgressView() }
            if !output.isEmpty {
                Text(output).font(.callout.monospaced()).textSelection(.enabled).frame(maxWidth: 560)
            }
        }
        .padding(40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func openExisting() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.prompt = "Use This Library"
        panel.directoryURL = model.library.deletingLastPathComponent()
        guard panel.runModal() == .OK, let url = panel.url else { return }
        guard LibraryPointer.isLibrary(url) else {
            output = "\(url.path) isn't a Distaph library (it has no distaph.toml)."
            return
        }
        Task { await model.useLibrary(url) }
    }

    private func createNew() {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "Distaph"
        panel.prompt = "Create Library"
        panel.message = "Where should the library folder go? (Not on the footage drive — it's small, and it's backed up with git.)"
        guard panel.runModal() == .OK, let url = panel.url, let root = model.appRoot else { return }
        working = true
        Task {
            let r = await runScript(root.appendingPathComponent("bin/distaph"), ["init", url.path],
                                    env: AppPaths.environment(appRoot: root, library: url))
            working = false
            if r.status != 0 {
                output = (r.stderr + r.stdout).trimmingCharacters(in: .whitespacesAndNewlines)
                return
            }
            await model.useLibrary(url)
        }
    }
}

private struct UpgradePlan: Decodable {
    let needed: Bool
    let oldClips: Int?
    let oldDbKeptAt: String?
    let archiveSource: String?
    let archiveConnected: Bool?
    let projectsToImport: Int?
}

struct UpgradeView: View {
    @Environment(AppModel.self) private var model
    let message: String
    @State private var plan: UpgradePlan?
    @State private var working = false
    @State private var problem: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("This library was made before the app").font(.largeTitle.bold())
            Text("Distaph now keeps track of footage where it already is, instead of copying it into an archive. Your library needs a one-time update:")
                .foregroundStyle(.secondary)
            if let plan {
                VStack(alignment: .leading, spacing: 8) {
                    Label("Your \(plan.projectsToImport ?? 0) projects come across as they are.", systemImage: "folder")
                    if let src = plan.archiveSource {
                        Label("The old archive folder (\(src)) becomes a footage source\(plan.archiveConnected == true ? "" : " — it isn't connected right now; that's fine").", systemImage: "externaldrive")
                    }
                    Label("The catalog of \(plan.oldClips ?? 0) clips is rebuilt by looking at the footage again. The old catalog is kept at \(plan.oldDbKeptAt ?? "db/"), so archived files can get their original names back later.", systemImage: "arrow.triangle.2.circlepath")
                    Label("Nothing on your footage drive changes, and everything stays in git history.", systemImage: "lock")
                }
                .padding().background(.quaternary.opacity(0.5), in: .rect(cornerRadius: 8))
            } else if problem == nil {
                ProgressView()
            }
            if let problem {
                Text(problem).font(.callout.monospaced()).foregroundStyle(.red).textSelection(.enabled)
            }
            HStack {
                Button("Use a Different Library…") { model.phase = .needsLibrary }
                Spacer()
                if working { ProgressView().controlSize(.small) }
                Button("Update Library") { Task { await apply() } }
                    .buttonStyle(.borderedProminent)
                    .disabled(plan == nil || working)
            }
        }
        .padding(40)
        .frame(maxWidth: 720)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task { await preview() }
    }

    private func preview() async {
        let r = await runScript(model.script("upgrade-library"), ["--json"], env: model.env, cwd: model.library)
        guard r.status == 0 else { problem = r.stderr.isEmpty ? r.stdout : r.stderr; return }
        do {
            plan = try Engine.decoder.decode(UpgradePlan.self, from: Data(r.stdout.utf8))
        } catch {
            problem = "Couldn't read the upgrade plan: \(error)\n\(r.stdout)"
        }
        if plan?.needed == false { await model.connect() }
    }

    private func apply() async {
        working = true
        defer { working = false }
        let r = await runScript(model.script("upgrade-library"), ["--apply", "--json"], env: model.env, cwd: model.library)
        guard r.status == 0 else { problem = r.stderr.isEmpty ? r.stdout : r.stderr; return }
        await model.connect()
    }
}
