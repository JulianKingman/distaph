// Claude inside Distaph: runs your own `claude` command in the library folder
// (structured streaming output), with the Distaph skill. Claude may only run
// `distaph` commands and read files; the video's cards refresh as it works.

import SwiftUI

struct ChatLine: Identifiable {
    enum Kind { case you, claude, tool, problem }
    let id = UUID()
    let kind: Kind
    var text: String
}

@MainActor
@Observable
final class ClaudeSession {
    var lines: [ChatLine] = []
    var running = false
    var sessionID: String?
    private var process: Process?
    private var buffer = Data()
    var onToolResult: (() -> Void)?

    static let allowed = ["Bash(distaph:*)", "Read", "Grep", "Glob"]

    func send(_ text: String, video: Video, model: AppModel) {
        guard !running, let root = model.appRoot else { return }
        lines.append(ChatLine(kind: .you, text: text))
        var prompt = text
        if sessionID == nil {
            prompt = """
            You're helping build the video “\(video.title)” (video ID \(video.id)) in this Distaph library. \
            Use the distaph skill. Put moments into this video with `distaph video set \(video.id) ...` or \
            `distaph video add \(video.id) ...`; check it with `distaph video show \(video.id)`. \
            The person sees the cards update as you go.
            \(video.prompt.map { "What the video is about: \($0)\n" } ?? "")
            \(text)
            """
        }
        var args = ["-p", prompt, "--output-format", "stream-json", "--verbose",
                    "--allowedTools"] + Self.allowed
        if let sessionID { args += ["--resume", sessionID] }

        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        p.arguments = ["claude"] + args
        p.environment = AppPaths.environment(appRoot: root, library: model.library)
        p.currentDirectoryURL = model.library
        p.standardInput = FileHandle.nullDevice
        let out = Pipe(), err = Pipe()
        p.standardOutput = out
        p.standardError = err
        out.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            if d.isEmpty { h.readabilityHandler = nil; return }
            Task { @MainActor in self?.receive(d) }
        }
        p.terminationHandler = { [weak self] proc in
            let errText = String(decoding: err.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
            Task { @MainActor in
                guard let self else { return }
                self.running = false
                self.process = nil
                if proc.terminationStatus != 0 {
                    let why = errText.trimmingCharacters(in: .whitespacesAndNewlines)
                    self.lines.append(ChatLine(kind: .problem, text: why.isEmpty ? "Claude stopped (exit \(proc.terminationStatus))." : why))
                }
            }
        }
        do {
            try p.run()
            process = p
            running = true
        } catch {
            lines.append(ChatLine(kind: .problem, text: "Couldn't start Claude: \(error.localizedDescription)"))
        }
    }

    func stop() { process?.terminate() }

    func reset() {
        stop()
        lines = []
        sessionID = nil
    }

    private func receive(_ data: Data) {
        buffer.append(data)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = Data(buffer[buffer.startIndex..<nl])
            buffer.removeSubrange(buffer.startIndex...nl)
            handle(line)
        }
    }

    private func handle(_ line: Data) {
        guard let obj = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any],
              let type = obj["type"] as? String else { return }
        if let sid = obj["session_id"] as? String { sessionID = sid }
        switch type {
        case "assistant":
            let content = (obj["message"] as? [String: Any])?["content"] as? [[String: Any]] ?? []
            for block in content {
                switch block["type"] as? String {
                case "text":
                    if let t = block["text"] as? String, !t.isEmpty { lines.append(ChatLine(kind: .claude, text: t)) }
                case "tool_use":
                    lines.append(ChatLine(kind: .tool, text: Self.describe(block)))
                default: break
                }
            }
        case "user":
            let content = (obj["message"] as? [String: Any])?["content"] as? [[String: Any]] ?? []
            if content.contains(where: { $0["type"] as? String == "tool_result" }) { onToolResult?() }
        case "result":
            if obj["is_error"] as? Bool == true {
                lines.append(ChatLine(kind: .problem, text: obj["result"] as? String ?? "Claude ran into a problem."))
            }
            onToolResult?()
        default:
            break
        }
    }

    private static func describe(_ block: [String: Any]) -> String {
        let name = block["name"] as? String ?? "tool"
        let input = block["input"] as? [String: Any] ?? [:]
        if name == "Bash", let cmd = input["command"] as? String { return cmd }
        if let path = input["file_path"] as? String { return "\(name) \(path)" }
        if let pattern = input["pattern"] as? String { return "\(name) \(pattern)" }
        return name
    }
}

struct ClaudePanel: View {
    @Environment(AppModel.self) private var model
    let video: Video
    @State private var session = ClaudeSession()
    @State private var draft = ""
    @State private var claude: ClaudeInfo?

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Label("Claude", systemImage: "sparkles").font(.headline)
                Spacer()
                if session.running { ProgressView().controlSize(.small) }
                Button("New Chat") { session.reset() }.disabled(session.lines.isEmpty)
            }
            .padding(10)
            Divider()
            if let claude, !claude.installed || !claude.signedIn {
                VStack(alignment: .leading, spacing: 8) {
                    Text(claude.installed ? "Claude Code isn't signed in." : "Claude Code isn't installed.").font(.headline)
                    Text(claude.installed
                         ? "Open Terminal and run `claude`, then sign in. Distaph uses your own login."
                         : "Install Claude Code (claude.com/claude-code), sign in, then come back. The local shortlist works without it.")
                        .foregroundStyle(.secondary)
                    if let p = claude.problem { Text(p).font(.caption.monospaced()) }
                    Button("Check Again") { Task { await check() } }
                }
                .padding().frame(maxHeight: .infinity, alignment: .top)
            } else {
                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(alignment: .leading, spacing: 8) {
                            if session.lines.isEmpty {
                                Text("Ask Claude to find the moments for this video — for example, “Pick the best explanation of each restoration step, in order.” It searches your library with Distaph's commands and fills in the cards.")
                                    .foregroundStyle(.secondary).font(.callout)
                            }
                            ForEach(session.lines) { line in bubble(line).id(line.id) }
                        }
                        .padding(10)
                    }
                    .onChange(of: session.lines.count) {
                        if let last = session.lines.last { proxy.scrollTo(last.id, anchor: .bottom) }
                    }
                }
                Divider()
                HStack(alignment: .bottom) {
                    TextField("Message Claude", text: $draft, axis: .vertical)
                        .lineLimit(1...6).textFieldStyle(.plain)
                        .onSubmit(send)
                    if session.running {
                        Button("Stop") { session.stop() }
                    } else {
                        Button("Send", action: send).disabled(draft.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
                .padding(10)
            }
        }
        .background(.background.secondary)
        .task {
            session.onToolResult = { [model] in Task { await model.changed() } }
            await check()
        }
        .onDisappear { session.stop() }
    }

    private func check() async {
        claude = try? await model.engine.call("settings.claude", as: ClaudeInfo.self)
    }

    private func send() {
        let t = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty, !session.running else { return }
        draft = ""
        session.send(t, video: video, model: model)
    }

    @ViewBuilder
    private func bubble(_ line: ChatLine) -> some View {
        switch line.kind {
        case .you:
            Text(line.text).padding(8).background(.tint.opacity(0.15), in: .rect(cornerRadius: 8))
                .frame(maxWidth: .infinity, alignment: .trailing)
        case .claude:
            Text((try? AttributedString(markdown: line.text, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(line.text))
                .textSelection(.enabled)
        case .tool:
            Label(line.text, systemImage: "terminal").font(.caption.monospaced()).foregroundStyle(.secondary).lineLimit(3)
        case .problem:
            Text(line.text).font(.callout).foregroundStyle(.red).textSelection(.enabled)
        }
    }
}
