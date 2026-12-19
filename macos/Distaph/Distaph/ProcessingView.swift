// Processing: what the current run is doing step by step, the clips it has
// gone through, its problems, what's waiting, and earlier runs
// (specs/14-processing-page.md).

import AppKit
import SwiftUI

struct ProcessingView: View {
    @Environment(AppModel.self) private var model
    @State private var history: [RunSummary] = []
    @State private var selected: String = ProcessingView.now  // "now" or a log path
    @State private var past: FollowedJob?
    @State private var status: ProcessingStatus?

    static let now = "now"

    var body: some View {
        HSplitView {
            List(selection: $selected) {
                Label(model.isProcessing ? "Now: running" : "Now", systemImage: "gearshape.2")
                    .tag(Self.now)
                Section("Earlier runs") {
                    ForEach(earlier) { r in
                        RunRow(run: r).tag(r.log)
                    }
                }
            }
            .frame(minWidth: 220, idealWidth: 260, maxWidth: 360)

            Group {
                if selected == Self.now {
                    if let j = model.processing {
                        RunDetail(job: j, live: true, status: status)
                    } else {
                        IdleDetail(status: status)
                    }
                } else if let past, past.meta.log == selected {
                    RunDetail(job: past, live: false, status: nil, back: { selected = Self.now })
                } else {
                    ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
            .frame(minWidth: 420, maxWidth: .infinity, maxHeight: .infinity)
        }
        .task(id: model.revision) { await reload() }
        .task(id: model.processing?.finished) { await reload() }
        .task(id: selected) {
            guard selected != Self.now, let r = history.first(where: { $0.log == selected }) else { return }
            past = await model.readRun(r.log, kind: r.kind)
        }
    }

    /// Runs other than the one shown under "Now".
    private var earlier: [RunSummary] {
        history.filter { $0.log != model.processing?.meta.log }
    }

    private func reload() async {
        history = await model.runHistory()
        status = await model.processingStatus()
    }
}

private struct RunRow: View {
    let run: RunSummary

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Image(systemName: icon).foregroundStyle(color)
                Text(ProcessingFmt.when(run.started))
            }
            Text(line).font(.caption).foregroundStyle(.secondary).lineLimit(1)
        }
        .padding(.vertical, 2)
    }

    private var line: String {
        var bits = [run.kind == "scan" ? "Looked for footage" : "Processed"]
        if let end = run.ended { bits.append(ProcessingFmt.span(end - run.started)) }
        bits.append(run.result)
        if !run.problems.isEmpty { bits.append("\(run.problems.count) problem(s)") }
        return bits.joined(separator: " · ")
    }
    private var icon: String {
        switch run.result {
        case "finished": "checkmark.circle"
        case "running": "gearshape.2"
        case "stopped": "stop.circle"
        default: "exclamationmark.triangle"
        }
    }
    private var color: Color {
        switch run.result {
        case "finished": .green
        case "stopped", "running": .secondary
        default: .orange
        }
    }
}

/// One run: the steps, the clips it went through, its problems.
private struct RunDetail: View {
    @Environment(AppModel.self) private var model
    let job: FollowedJob
    let live: Bool
    let status: ProcessingStatus?
    var back: (() -> Void)? = nil

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                header
                StepsSection(job: job, live: live)
                if !job.worked.isEmpty { WorkedSection(job: job) }
                if !allProblems.isEmpty { ProblemsSection(groups: problemGroups, all: allProblems) }
                if live, let status { DrivesSection(status: status) }
            }
            .padding(20)
            .frame(maxWidth: 760, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let back {
                Button("‹ Back to the current run", action: back).buttonStyle(.link)
            }
            HStack(alignment: .firstTextBaseline) {
                Text(title).font(.title2.bold())
                Spacer()
                if live && !job.finished {
                    Button("Stop") { Task { await model.stopJob(job.meta.kind) } }
                } else if live, (model.status?.pending.total ?? 0) > 0 {
                    Button("Process") { Task { await model.startProcess() } }
                        .buttonStyle(.borderedProminent)
                }
            }
            TimelineView(.periodic(from: .now, by: 1)) { ctx in
                Text(timing(now: ctx.date)).foregroundStyle(.secondary)
            }
        }
    }

    private var title: String {
        let what = job.meta.kind == "scan" ? "Looking for footage" : "Processing"
        if !job.finished { return what }
        if job.stopped { return "Stopped" }
        return job.ok ? "Finished" : "Finished with problems"
    }

    private func timing(now: Date) -> String {
        guard let start = job.startedAt else {
            return job.finished ? "" : "Started earlier (this run's log has no times)"
        }
        var s = "Started \(ProcessingFmt.when(start))"
        if !job.finished {
            s += " · running for \(ProcessingFmt.span(now.timeIntervalSince1970 - start))"
        } else if let end = job.endedAt ?? job.stageSummaries.last?.endedAt {
            s += " · took \(ProcessingFmt.span(end - start))"
        }
        return s
    }

    private var problemGroups: [(stage: String, problems: [String])] {
        job.stageSummaries.filter { !$0.problems.isEmpty }.map { ($0.stage, $0.problems) }
    }
    private var allProblems: [String] {
        var seen = Set<String>()
        return (problemGroups.flatMap(\.problems) + job.problems).filter { seen.insert($0).inserted }
    }
}

private struct StepsSection: View {
    @Environment(AppModel.self) private var model
    let job: FollowedJob
    let live: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Steps").font(.headline)
            ForEach(stages, id: \.self) { stage in
                row(stage)
            }
        }
    }

    /// Every step of the run in order; older logs only know the ones reached.
    private var stages: [String] {
        var out = job.stages
        for s in job.stageSummaries.map(\.stage) + [job.stage].compactMap({ $0 }) where !out.contains(s) {
            out.append(s)
        }
        return out
    }

    @ViewBuilder private func row(_ stage: String) -> some View {
        let name = Fmt.stageNames[stage] ?? stage
        if let r = job.stageSummaries.last(where: { $0.stage == stage }) {
            HStack(alignment: .firstTextBaseline) {
                Image(systemName: r.ok ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                    .foregroundStyle(r.ok ? Color.green : Color.orange)
                Text(name).bold()
                Text(r.summary).foregroundStyle(.secondary)
                Spacer()
                if let a = job.stageStartedAt[stage], let b = r.endedAt {
                    Text(ProcessingFmt.span(b - a)).foregroundStyle(.secondary).monospacedDigit()
                }
            }
        } else if stage == job.stage && !job.finished {
            VStack(alignment: .leading, spacing: 4) {
                HStack(alignment: .firstTextBaseline) {
                    ProgressView().controlSize(.small)
                    Text(name).bold()
                    Spacer()
                    if job.total > 0 {
                        Text("\(job.done) of \(job.total)").monospacedDigit()
                        Text(Fmt.eta(job.etaS)).foregroundStyle(.secondary)
                    }
                }
                if job.total > 0 {
                    ProgressView(value: Double(job.done), total: Double(max(job.total, 1)))
                } else {
                    ProgressView().progressViewStyle(.linear)
                }
                if let item = job.item {
                    Text(item).font(.caption).foregroundStyle(.secondary)
                        .lineLimit(1).truncationMode(.middle)
                }
            }
            .padding(10)
            .background(.tint.opacity(0.08), in: .rect(cornerRadius: 8))
        } else {
            HStack(alignment: .firstTextBaseline) {
                Image(systemName: stage == job.stage ? "stop.circle" : "circle")
                Text(name)
                Spacer()
                if live && !job.finished, let n = ProcessingFmt.waiting(stage, model.status?.pending), n > 0 {
                    Text("\(n) waiting").monospacedDigit()
                } else if stage == job.stage {
                    Text("stopped here")
                } else if job.finished {
                    Text("not reached")
                }
            }
            .foregroundStyle(.secondary)
        }
    }
}

private struct WorkedSection: View {
    let job: FollowedJob
    private let shown = 200

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Worked through").font(.headline)
                Text("\(job.worked.count)\(job.worked.count >= 400 ? "+" : "")")
                    .foregroundStyle(.secondary).monospacedDigit()
            }
            VStack(alignment: .leading, spacing: 0) {
                ForEach(job.worked.suffix(shown).reversed()) { w in
                    HStack(alignment: .firstTextBaseline) {
                        Text(Fmt.stageNames[w.stage] ?? w.stage)
                            .foregroundStyle(.secondary).frame(width: 150, alignment: .leading)
                        Text(w.item).lineLimit(1).truncationMode(.middle).textSelection(.enabled)
                        Spacer()
                        if let at = w.at { Text(ProcessingFmt.clock(at)).foregroundStyle(.secondary).monospacedDigit() }
                    }
                    .font(.callout)
                    .padding(.vertical, 3)
                    Divider()
                }
            }
            if job.worked.count > shown {
                Text("Showing the latest \(shown).").font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

private struct ProblemsSection: View {
    let groups: [(stage: String, problems: [String])]
    let all: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Problems").font(.headline)
                Text("\(all.count)").foregroundStyle(.secondary)
                Spacer()
                Button("Copy All") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(all.joined(separator: "\n"), forType: .string)
                }
            }
            ForEach(groups, id: \.stage) { g in
                VStack(alignment: .leading, spacing: 4) {
                    Text(Fmt.stageNames[g.stage] ?? g.stage).font(.callout.bold())
                    ForEach(g.problems, id: \.self) { p in
                        Label(p, systemImage: "exclamationmark.triangle")
                            .foregroundStyle(.orange).font(.callout).textSelection(.enabled)
                    }
                }
            }
            let grouped = Set(groups.flatMap(\.problems))
            ForEach(all.filter { !grouped.contains($0) }, id: \.self) { p in
                Label(p, systemImage: "exclamationmark.triangle")
                    .foregroundStyle(.orange).font(.callout).textSelection(.enabled)
            }
        }
    }
}

private struct DrivesSection: View {
    let status: ProcessingStatus

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Drives").font(.headline)
            if status.waitingButDriveNotConnected > 0 {
                Label("\(status.waitingButDriveNotConnected) clip(s) have work waiting but their drive isn't connected. They'll be processed once it's back.",
                      systemImage: "externaldrive.badge.xmark")
                    .foregroundStyle(.orange)
            }
            ForEach(status.drives, id: \.self) { d in
                Label("\(d.name) — \(d.connected ? "connected" : "not connected")",
                      systemImage: d.connected ? "externaldrive.fill" : "externaldrive.badge.xmark")
                    .foregroundStyle(d.connected ? .primary : .secondary)
            }
        }
    }
}

/// Nothing has run since the app opened: what's waiting, and a Process button.
private struct IdleDetail: View {
    @Environment(AppModel.self) private var model
    let status: ProcessingStatus?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                HStack(alignment: .firstTextBaseline) {
                    Text("Nothing running").font(.title2.bold())
                    Spacer()
                    if (model.status?.pending.total ?? 0) > 0 {
                        Button("Process") { Task { await model.startProcess() } }
                            .buttonStyle(.borderedProminent)
                    }
                }
                VStack(alignment: .leading, spacing: 8) {
                    Text("Waiting").font(.headline)
                    let pending = model.status?.pending
                    let rows = ProcessingFmt.order.compactMap { s in
                        ProcessingFmt.waiting(s, pending).flatMap { $0 > 0 ? (s, $0) : nil }
                    }
                    if rows.isEmpty {
                        Text("Everything is processed.").foregroundStyle(.secondary)
                    }
                    ForEach(rows, id: \.0) { s, n in
                        HStack {
                            Text(Fmt.stageNames[s] ?? s)
                            Spacer()
                            Text("\(n)").monospacedDigit().foregroundStyle(.secondary)
                        }
                    }
                }
                if let status { DrivesSection(status: status) }
            }
            .padding(20)
            .frame(maxWidth: 760, alignment: .leading)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

enum ProcessingFmt {
    static let order = ["scan", "thumbnails", "transcribe", "caption", "summarize", "suggest",
                        "duplicates", "index"]

    /// How many are waiting for a step, where the engine counts it.
    static func waiting(_ stage: String, _ p: Pending?) -> Int? {
        guard let p else { return nil }
        switch stage {
        case "thumbnails": return p.thumbnails
        case "transcribe": return p.transcribe
        case "caption": return p.caption
        case "summarize": return p.summarize
        case "suggest": return p.suggest
        case "index": return p.index
        default: return nil
        }
    }

    static func when(_ t: Double) -> String {
        let d = Date(timeIntervalSince1970: t)
        let f = DateFormatter()
        f.doesRelativeDateFormatting = true
        f.dateStyle = .medium
        f.timeStyle = .short
        return f.string(from: d)
    }

    static func clock(_ t: Double) -> String {
        Date(timeIntervalSince1970: t).formatted(date: .omitted, time: .standard)
    }

    /// "45 s", "12 min", "1 h 20 min".
    static func span(_ s: Double) -> String {
        let total = max(0, Int(s.rounded()))
        if total < 60 { return "\(total) s" }
        let h = total / 3600, m = (total % 3600) / 60
        if h == 0 { return "\(m) min" }
        return m == 0 ? "\(h) h" : "\(h) h \(m) min"
    }
}
