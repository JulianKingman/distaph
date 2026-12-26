// Distaph — a home for your footage. Files stay where they are; Distaph keeps
// a catalog of them, helps you file them into projects, and builds videos.

import SwiftUI

@main
struct DistaphApp: App {
    @State private var model = AppModel()
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        Window("Distaph", id: "main") {
            RootView()
                .environment(model)
                .frame(minWidth: 980, minHeight: 640)
                .task {
                    appDelegate.model = model
                    ShortcutHints.shared.start()
                    await model.start()
                }
        }
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandGroup(after: .appInfo) {
                Button("Check for Updates…") { model.updater.checkNow() }
                    .disabled(!model.updater.available)
            }
            CommandGroup(before: .sidebar) {
                ForEach(AppSection.allCases) { s in
                    Button(s.title) { model.section = s }
                        .keyboardShortcut(s.shortcutKey, modifiers: .command)
                        .disabled(model.phase != .ready)
                }
                Divider()
            }
            CommandMenu("Library") {
                Button("Process New Footage") { Task { await model.startProcess() } }
                    .keyboardShortcut("p", modifiers: [.command, .shift])
                    .disabled(model.phase != .ready || model.isProcessing)
                Button("Look for New Footage") { Task { await model.startScan() } }
                    .keyboardShortcut("r", modifiers: [.command])
                    .disabled(model.phase != .ready || model.isProcessing)
                Divider()
                Button("Show Library in Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting([model.library])
                }
                Button("Use a Different Library…") { model.phase = .needsLibrary }
            }
        }
    }
}

/// Quitting while processing runs asks whether to keep it going: it outlives
/// the app, which isn't obvious (specs/13-one-engine.md §6).
final class AppDelegate: NSObject, NSApplicationDelegate {
    weak var model: AppModel?

    /// A prepared update goes in once the app has quit (specs/23-updating.md).
    @MainActor
    func applicationWillTerminate(_ notification: Notification) {
        model?.updater.installOnQuit()
    }

    @MainActor
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let model, model.isProcessing else { return .terminateNow }
        let alert = NSAlert()
        alert.messageText = "Processing is still running."
        alert.informativeText = "It can keep going after Distaph closes, and Distaph will pick it up again when you reopen it."
        alert.addButton(withTitle: "Keep Processing")
        alert.addButton(withTitle: "Stop Processing")
        alert.addButton(withTitle: "Cancel")
        switch alert.runModal() {
        case .alertFirstButtonReturn:
            return .terminateNow
        case .alertSecondButtonReturn:
            Task { @MainActor in
                await model.stopProcessing()
                sender.reply(toApplicationShouldTerminate: true)
            }
            return .terminateLater
        default:
            return .terminateCancel
        }
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    @Environment(\.undoManager) private var undoManager

    var body: some View {
        @Bindable var model = model
        Group {
            switch model.phase {
            case .starting:
                ProgressView("Opening your library…").frame(maxWidth: .infinity, maxHeight: .infinity)
            case .noInstall:
                Problem(title: "Distaph's scripts weren't found",
                        detail: "The app needs to sit in the Distaph folder (next to bin/ and scripts/), or Distaph must be installed at /Applications/Distaph.")
            case .needsLibrary:
                SetupView()
            case .needsUpgrade(let message):
                UpgradeView(message: message)
            case .ready:
                MainView()
            case .failed(let message):
                Problem(title: "Distaph's engine stopped", detail: message) {
                    Button("Try Again") { Task { await model.start() } }
                }
            }
        }
        .confirmationDialog(model.deleteRequest?.question ?? "", isPresented: Binding(
            get: { model.deleteRequest != nil }, set: { if !$0 { model.deleteRequest = nil } }),
            presenting: model.deleteRequest) { r in
            Button("Move to Trash", role: .destructive) { Task { await model.confirmDelete(r) } }
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("You can undo this with ⌘Z while Distaph is open, or put the files back from the Trash.")
        }
        .sheet(isPresented: Binding(
            get: { model.updater.showSheet }, set: { model.updater.showSheet = $0 })) { UpdateSheet() }
        .onAppear { model.undoManager = undoManager }
        .onChange(of: undoManager) { _, um in model.undoManager = um }
        .alert("Something went wrong", isPresented: Binding(
            get: { model.alert != nil }, set: { if !$0 { model.alert = nil } })) {
            Button("OK") { model.alert = nil }
        } message: {
            Text(model.alert ?? "")
        }
    }
}

struct Problem<Actions: View>: View {
    let title: String
    let detail: String
    @ViewBuilder var actions: Actions

    init(title: String, detail: String, @ViewBuilder actions: () -> Actions = { EmptyView() }) {
        self.title = title
        self.detail = detail
        self.actions = actions()
    }

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: "exclamationmark.triangle").font(.system(size: 36)).foregroundStyle(.orange)
            Text(title).font(.title2.bold())
            Text(detail).font(.callout.monospaced()).textSelection(.enabled)
                .frame(maxWidth: 620).multilineTextAlignment(.leading)
            actions
        }
        .padding(40)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}
