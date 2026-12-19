// The main window: sidebar, the Process button with its progress, and
// drag-and-drop of footage anywhere in the window.

import SwiftUI
import UniformTypeIdentifiers

struct MainView: View {
    @Environment(AppModel.self) private var model
    @State private var dropTargeted = false
    @State private var showProgress = false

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
            .safeAreaInset(edge: .bottom) { LibraryFooter() }
        } detail: {
            Group {
                switch model.section {
                case .inbox: InboxView()
                case .library: LibraryView()
                case .narratives: NarrativesView()
                case .videos: VideosView()
                case .projects: ProjectsView()
                case .settings: SettingsView()
                }
            }
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    ProcessButton(showProgress: $showProgress)
                }
            }
        }
        .overlay {
            if dropTargeted {
                RoundedRectangle(cornerRadius: 12).strokeBorder(.tint, style: StrokeStyle(lineWidth: 3, dash: [8]))
                    .background(.tint.opacity(0.06))
                    .overlay(Text("Drop to add this footage — it stays where it is").font(.title2.bold()))
                    .padding(8)
                    .allowsHitTesting(false)
            }
        }
        .onDrop(of: [.fileURL], isTargeted: $dropTargeted) { providers in
            Task { await handleDrop(providers) }
            return true
        }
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
        default: return 0
        }
    }

    private func handleDrop(_ providers: [NSItemProvider]) async {
        var urls: [URL] = []
        for p in providers {
            if let url = try? await p.loadItem(forTypeIdentifier: UTType.fileURL.identifier) as? Data,
               let u = URL(dataRepresentation: url, relativeTo: nil) {
                urls.append(u)
            }
        }
        if !urls.isEmpty { await model.drop(urls) }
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
struct ProcessButton: View {
    @Environment(AppModel.self) private var model
    @Binding var showProgress: Bool

    var body: some View {
        let pending = model.status?.pending
        let job = model.processing
        Button {
            if model.isProcessing || job != nil { showProgress.toggle() }
            else { Task { await model.startProcess(); showProgress = true } }
        } label: {
            HStack(spacing: 6) {
                if model.isProcessing {
                    ProgressView().controlSize(.small)
                    Text(job.flatMap { $0.stage.map { Fmt.stageNames[$0] ?? $0 } } ?? "Working…")
                    if let j = job, j.total > 0 { Text("\(j.done)/\(j.total)").monospacedDigit().foregroundStyle(.secondary) }
                } else {
                    Image(systemName: "gearshape.2")
                    Text("Process")
                    if let n = pending?.total, n > 0 {
                        Text("\(n)").font(.caption.bold()).padding(.horizontal, 6).padding(.vertical, 1)
                            .background(.red, in: Capsule()).foregroundStyle(.white)
                    }
                }
            }
        }
        .help(helpText(pending))
        .shortcutHint("⇧⌘P", alignment: .center)
        .popover(isPresented: $showProgress, arrowEdge: .bottom) { JobPanel() }
    }

    private func helpText(_ p: Pending?) -> String {
        guard let p else { return "" }
        var parts: [String] = []
        if p.thumbnails > 0 { parts.append("\(p.thumbnails) need thumbnails") }
        if p.transcribe > 0 { parts.append("\(p.transcribe) to transcribe") }
        if p.caption > 0 { parts.append("\(p.caption) to describe") }
        if p.summarize > 0 { parts.append("\(p.summarize) to summarize") }
        if p.suggest > 0 { parts.append("\(p.suggest) waiting for project suggestions") }
        if let i = p.index, i > 0 { parts.append("\(i) to index for search") }
        return parts.isEmpty ? "Everything is processed." : parts.joined(separator: ", ")
    }
}

struct JobPanel: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let j = model.processing {
                Text(j.finished ? (j.ok ? "Done" : "Finished with problems") : "Processing").font(.headline)
                ForEach(Array(j.stageSummaries.enumerated()), id: \.offset) { _, s in
                    Label("\(Fmt.stageNames[s.stage] ?? s.stage): \(s.summary)",
                          systemImage: s.ok ? "checkmark.circle" : "exclamationmark.triangle")
                        .foregroundStyle(s.ok ? Color.primary : Color.orange)
                        .font(.callout)
                }
                if !j.finished {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(j.stage.map { Fmt.stageNames[$0] ?? $0 } ?? "Starting…").font(.callout.bold())
                        if j.total > 0 {
                            ProgressView(value: Double(j.done), total: Double(max(j.total, 1)))
                            HStack {
                                Text("\(j.done) of \(j.total)").monospacedDigit()
                                Spacer()
                                Text(Fmt.eta(j.etaS))
                            }.font(.caption).foregroundStyle(.secondary)
                        } else {
                            ProgressView().progressViewStyle(.linear)
                        }
                        if let item = j.item { Text(item).font(.caption).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle) }
                    }
                    Button("Stop") { Task { await model.stopJob(j.meta.kind) } }
                }
                if !j.problems.isEmpty {
                    Divider()
                    Text("Problems").font(.callout.bold())
                    ScrollView {
                        VStack(alignment: .leading) {
                            ForEach(j.problems, id: \.self) { Text($0).font(.caption.monospaced()).textSelection(.enabled) }
                        }
                    }.frame(maxHeight: 160)
                }
                if j.finished {
                    HStack {
                        Button("Close") { model.jobs[j.meta.kind] = nil }
                        if (model.status?.pending.total ?? 0) > 0 {
                            Button("Process Again") { Task { await model.startProcess() } }
                        }
                    }
                }
            } else {
                Text("Nothing running.")
            }
        }
        .padding()
        .frame(width: 360)
    }
}
