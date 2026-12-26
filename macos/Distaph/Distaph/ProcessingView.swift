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
        .task(id: model.processing?.finished) {
            model.seenRunLog = model.processing?.meta.log
            await reload()
        }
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
                Image(systemName: icon).foregroundStyle(color).help(iconHelp)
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
    private var iconHelp: String {
        switch run.result {
        case "finished": "Finished without problems"
        case "running": "Running"
        case "stopped": "Stopped before it finished"
        default: run.problems.isEmpty ? "Finished with problems"
            : "Finished with \(ProcessingFmt.count(run.problems.count, "problem")). Select it to see them."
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
                if !strayProblems.isEmpty { ProblemsSection(problems: strayProblems) }
                if !job.worked.isEmpty { WorkedSection(job: job) }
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

    /// Problems that belong to no step (the steps list their own).
    private var strayProblems: [String] {
        let inSteps = Set(job.stageSummaries.flatMap(\.problems))
        return job.allProblems.filter { !inSteps.contains($0) }
    }
}

private struct StepsSection: View {
    @Environment(AppModel.self) private var model
    let job: FollowedJob
    let live: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Steps").font(.headline)
                Spacer()
                if !job.allProblems.isEmpty {
                    Button("Copy All Problems") { ProcessingFmt.copy(job.allProblems) }
                }
            }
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
            let bad = !r.ok || !r.problems.isEmpty
            VStack(alignment: .leading, spacing: 6) {
                HStack(alignment: .firstTextBaseline) {
                    Image(systemName: bad ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                        .foregroundStyle(bad ? Color.orange : Color.green)
                        .help(bad ? problemHelp(r.problems.count) : "Finished without problems")
                    Text(name).bold()
                    Text(r.summary).foregroundStyle(.secondary)
                    if bad {
                        Text("· " + ProcessingFmt.failed(stage, r.problems.count)).foregroundStyle(.orange)
                    }
                    Spacer()
                    if let a = job.stageStartedAt[stage], let b = r.endedAt {
                        Text(ProcessingFmt.span(b - a)).foregroundStyle(.secondary).monospacedDigit()
                    }
                }
                if !r.problems.isEmpty {
                    StepProblems(problems: r.problems)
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

    private func problemHelp(_ n: Int) -> String {
        n == 0 ? "This step didn't finish cleanly."
            : "\(ProcessingFmt.count(n, "problem")) in this step, listed below it."
    }
}

/// A step's problems, right under its row; open until folded.
private struct StepProblems: View {
    let problems: [String]
    @State private var open = true

    var body: some View {
        DisclosureGroup(isExpanded: $open) {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(problems, id: \.self) { p in
                    Text(p).font(.callout).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .padding(.top, 4)
        } label: {
            Text(open ? "Problems" : "Show \(ProcessingFmt.count(problems.count, "problem"))")
                .font(.callout).foregroundStyle(.secondary)
        }
        .padding(.leading, 24)
        .padding(10)
        .background(Color.orange.opacity(0.08), in: .rect(cornerRadius: 8))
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

/// Problems that belong to no step.
private struct ProblemsSection: View {
    let problems: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Problems").font(.headline)
                Text("\(problems.count)").foregroundStyle(.secondary)
            }
            ForEach(problems, id: \.self) { p in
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
    static let order = ["scan", "thumbnails", "duplicates", "transcribe", "caption", "summarize",
                        "suggest", "index"]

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

    /// "1 problem", "3 problems".
    static func count(_ n: Int, _ noun: String) -> String { "\(n) \(noun)\(n == 1 ? "" : "s")" }

    /// What a step's problems mean, in words: "2 couldn't be described".
    static func failed(_ stage: String, _ n: Int) -> String {
        let what: [String: String] = [
            "thumbnails": "couldn't get pictures",
            "transcribe": "couldn't be transcribed",
            "caption": "couldn't be described",
            "summarize": "couldn't be summarized",
            "suggest": "couldn't get suggestions",
            "duplicates": "couldn't be compared",
            "index": "couldn't be indexed",
        ]
        if n == 0 { return "didn't finish cleanly" }
        guard let w = what[stage] else { return count(n, "problem") }
        return "\(n) \(w)"
    }

    static func copy(_ lines: [String]) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(lines.joined(separator: "\n"), forType: .string)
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
