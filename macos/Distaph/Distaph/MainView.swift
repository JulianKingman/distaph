// The main window: sidebar, the Process button with its progress, and
// drag-and-drop of footage anywhere in the window (DropImport.swift). The
// details of a run are on the Processing page (ProcessingView.swift).

import SwiftUI
import UniformTypeIdentifiers

struct MainView: View {
    @Environment(AppModel.self) private var model
    @State private var dropTargeted = false

    var body: some View {
        @Bindable var model = model
        NavigationSplitView {
            List(selection: $model.section) {
                ForEach(AppSection.allCases) { s in
                    Label(s.title, systemImage: s.icon)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .shortcutHint("⌘\(s.number)")
                        .badge(badge(for: s))
                        .tag(s)
                }
                if let st = model.status {
                    Section("Sources") {
                        ForEach(st.stats.sources) { src in
                            Label(src.name, systemImage: src.available ? "externaldrive.fill" : "externaldrive.badge.xmark")
                                .foregroundStyle(src.available ? .primary : .secondary)
                                .help(src.available ? src.path : "\(src.path) — not connected; its clips won't play until it is.")
                        }
                    }
                }
            }
            .navigationSplitViewColumnWidth(min: 180, ideal: 210)
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 0) {
                    UpdateReadyButton()
                    LibraryFooter()
                }
            }
        } detail: {
            Group {
                switch model.section {
                case .inbox: InboxView()
                case .library: LibraryView()
                case .narratives: NarrativesView()
                case .videos: VideosView()
                case .projects: ProjectsView()
                case .processing: ProcessingView()
                case .settings: SettingsView()
                }
            }
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    ProcessButton()
                }
            }
        }
        .overlay {
            if dropTargeted {
                RoundedRectangle(cornerRadius: 12).strokeBorder(.tint, style: StrokeStyle(lineWidth: 3, dash: [8]))
                    .background(.tint.opacity(0.06))
                    .overlay(Text("Drop to add this footage").font(.title2.bold()))
                    .padding(8)
                    .allowsHitTesting(false)
            }
        }
        .onDrop(of: [.fileURL, .movie], isTargeted: $dropTargeted) { providers in
            let items = PhotosLookup.dragItems()  // now, before the drag pasteboard changes
            Task { await model.receiveDrop(providers, dragItems: items) }
            return true
        }
        .overlay {
            if let r = model.receiving { ReceivingCard(r: r) }
            else if let c = model.checking, c.shown { CheckingCard(c: c) }
        }
        .sheet(item: $model.pendingDrop) { DropSheet(drop: $0) }
        .overlay(alignment: .bottom) {
            if let notice = model.notice {
                HStack {
                    Text(notice)
                    Button { model.notice = nil } label: { Image(systemName: "xmark") }.buttonStyle(.plain)
                }
                .padding(12).background(.regularMaterial, in: .rect(cornerRadius: 10)).padding()
                .task(id: notice) {
                    try? await Task.sleep(for: .seconds(8))
                    if model.notice == notice { model.notice = nil }
                }
            }
        }
    }

    private func badge(for s: AppSection) -> Int {
        guard let st = model.status else { return 0 }
        switch s {
        case .inbox: return st.inbox
        case .processing: return st.pending.total
        default: return 0
        }
    }

}

private struct LibraryFooter: View {
    @Environment(AppModel.self) private var model
    var body: some View {
        if let st = model.status?.stats {
            VStack(alignment: .leading, spacing: 2) {
                Text("\(st.clips) clips · \(String(format: "%.1f", st.hours)) h").font(.caption)
                Text(model.library.lastPathComponent).font(.caption2).foregroundStyle(.secondary)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
        }
    }
}

/// "Process" with a badge for what's waiting, and the running job's progress.
/// Clicking starts a run or opens the Processing page; resting the pointer
/// on it shows a quick look (specs/17-processing-clarity.md).
struct ProcessButton: View {
    @Environment(AppModel.self) private var model
    @State private var overButton = false
    @State private var overPanel = false
    @State private var showPanel = false

    var body: some View {
        let pending = model.status?.pending
        let job = model.processing
        Button {
            showPanel = false
            if model.isProcessing || job != nil { model.section = .processing }
            else { Task { await model.startProcess(); model.section = .processing } }
        } label: {
            HStack(spacing: 6) {
                if model.isProcessing {
                    ProgressView().controlSize(.small)
                    Text(job.flatMap { $0.stage.map { Fmt.stageNames[$0] ?? $0 } } ?? "Working…")
                    if let j = job, j.total > 0 { Text("\(j.done)/\(j.total)").monospacedDigit().foregroundStyle(.secondary) }
                } else {
                    Image(systemName: "gearshape.2")
                        .overlay(alignment: .topTrailing) {
                            if model.unseenProblems {
                                Circle().fill(.orange).frame(width: 7, height: 7).offset(x: 3, y: -2)
                            }
                        }
                    Text("Process")
                    if let n = pending?.total, n > 0 {
                        Text("\(n)").font(.caption.bold()).padding(.horizontal, 6).padding(.vertical, 1)
                            .background(.red, in: Capsule()).foregroundStyle(.white)
                    }
                }
            }
        }
        .onHover { overButton = $0 }
        .shortcutHint("⇧⌘P", alignment: .center)
        .popover(isPresented: $showPanel, arrowEdge: .bottom) {
            ProcessQuickLook(close: { showPanel = false })
                .onHover { overPanel = $0 }
        }
        // Open after the pointer rests half a second; close a moment after
        // it leaves both the button and the panel.
        .task(id: overButton || overPanel) {
            let over = overButton || overPanel
            try? await Task.sleep(for: .milliseconds(over ? 500 : 300))
            guard !Task.isCancelled else { return }
            if over != showPanel { showPanel = over }
        }
    }
}

/// The panel under the Process button: the current step while running, the
/// result and its problems after a run, what's waiting otherwise.
private struct ProcessQuickLook: View {
    @Environment(AppModel.self) private var model
    let close: () -> Void
    private let shownProblems = 5

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let j = model.processing, !j.finished {
                running(j)
            } else if let j = model.processing {
                finished(j)
            } else {
                waiting
            }
            Divider()
            Button("Open the Processing Page") {
                close()
                model.section = .processing
            }
            .buttonStyle(.link)
        }
        .padding(14)
        .frame(width: 340, alignment: .leading)
    }

    @ViewBuilder private func running(_ j: FollowedJob) -> some View {
        Text(j.stage.map { Fmt.stageNames[$0] ?? $0 } ?? "Starting…").font(.headline)
        if j.total > 0 {
            ProgressView(value: Double(j.done), total: Double(max(j.total, 1)))
            HStack {
                Text("\(j.done) of \(j.total)").monospacedDigit()
                Spacer()
                Text(Fmt.eta(j.etaS)).foregroundStyle(.secondary)
            }
            .font(.callout)
        } else {
            ProgressView().progressViewStyle(.linear)
        }
        if let item = j.item {
            Text(item).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
        }
        problems(j.allProblems)
    }

    @ViewBuilder private func finished(_ j: FollowedJob) -> some View {
        let all = j.allProblems
        Label(j.stopped ? "Stopped" : all.isEmpty && j.ok ? "Finished" : "Finished with problems",
              systemImage: j.stopped ? "stop.circle" : all.isEmpty && j.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
            .font(.headline)
            .foregroundStyle(j.stopped ? Color.secondary : all.isEmpty && j.ok ? Color.green : Color.orange)
        if let s = j.summary { Text(s).font(.callout).foregroundStyle(.secondary) }
        problems(all)
        if !j.stopped { waiting }
    }

    @ViewBuilder private func problems(_ all: [String]) -> some View {
        if !all.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(all.prefix(shownProblems), id: \.self) { p in
                    Text(p).font(.callout).lineLimit(3)
                }
                if all.count > shownProblems {
                    Text("and \(all.count - shownProblems) more").font(.callout).foregroundStyle(.secondary)
                }
            }
        }
    }

    @ViewBuilder private var waiting: some View {
        let lines = ProcessQuickLook.waitingLines(model.status?.pending)
        if lines.isEmpty {
            Text("Everything is processed.").foregroundStyle(.secondary)
        } else {
            VStack(alignment: .leading, spacing: 2) {
                Text("Waiting").font(.callout.bold())
                ForEach(lines, id: \.self) { Text($0).font(.callout) }
            }
        }
    }

    static func waitingLines(_ p: Pending?) -> [String] {
        guard let p else { return [] }
        var parts: [String] = []
        if p.thumbnails > 0 { parts.append("\(p.thumbnails) need thumbnails") }
        if p.transcribe > 0 { parts.append("\(p.transcribe) to transcribe") }
        if p.caption > 0 { parts.append("\(p.caption) to describe") }
        if p.summarize > 0 { parts.append("\(p.summarize) to summarize") }
        if p.suggest > 0 { parts.append("\(p.suggest) waiting for project suggestions") }
        if let i = p.index, i > 0 { parts.append("\(i) to index for search") }
        return parts
    }
}
