// The main window: sidebar, the Process button with its progress, and
// drag-and-drop of footage anywhere in the window. The details of a run are on
// the Processing page (ProcessingView.swift).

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
            .safeAreaInset(edge: .bottom) { LibraryFooter() }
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
        case .processing: return st.pending.total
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
/// During or after a run it opens the Processing page.
struct ProcessButton: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let pending = model.status?.pending
        let job = model.processing
        Button {
            if model.isProcessing { model.section = .processing }
            else { Task { await model.startProcess(); model.section = .processing } }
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
