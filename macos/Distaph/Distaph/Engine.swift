// The connection to Distaph's engine (scripts/engine-server): one long-running
// process, JSON Lines in and out. It is the only engine: assistants and the
// command line reach it through its socket, and it tells the app when they
// change something (specs/13-one-engine.md).

import Foundation

struct EngineError: LocalizedError {
    let message: String
    var errorDescription: String? { message }
}

enum EngineStart {
    case ready
    case needsUpgrade(String)
}

@MainActor
final class Engine {
    private var process: Process?
    private var input: FileHandle?
    private var nextID = 1
    private var pending: [Int: CheckedContinuation<Data, Error>] = [:]
    private var buffer = Data()
    private var startContinuation: CheckedContinuation<EngineStart, Error>?
    private var stderrTail: [String] = []
    private var upgradeNeeded = false

    /// Called when the engine stops on its own (a crash): the message says why.
    var onStopped: ((String) -> Void)?
    /// Called when a change can be undone: the engine's name for the undo
    /// step, and what Edit › Undo should call it.
    var onUndoable: ((String, String) -> Void)?
    /// Called when an assistant or the command line changed the library
    /// through the engine (specs/13-one-engine.md), after any undo step it
    /// made has been passed to onUndoable.
    var onChangedElsewhere: (() -> Void)?
    /// How far along a slow request is: command, done, total.
    var onProgress: ((String, Int, Int) -> Void)?

    static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    func start(appRoot: URL, library: URL) async throws -> EngineStart {
        stop()
        let p = Process()
        p.executableURL = appRoot.appendingPathComponent("scripts/engine-server")
        p.environment = AppPaths.environment(appRoot: appRoot, library: library)
        p.currentDirectoryURL = library
        let inPipe = Pipe(), outPipe = Pipe(), errPipe = Pipe()
        p.standardInput = inPipe
        p.standardOutput = outPipe
        p.standardError = errPipe
        outPipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            if data.isEmpty { h.readabilityHandler = nil; return }
            Task { @MainActor in self?.receive(data) }
        }
        errPipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let data = h.availableData
            if data.isEmpty { h.readabilityHandler = nil; return }
            let text = String(decoding: data, as: UTF8.self)
            Task { @MainActor in self?.noteStderr(text) }
        }
        p.terminationHandler = { [weak self] proc in
            Task { @MainActor in self?.terminated(proc) }
        }
        try p.run()
        process = p
        input = inPipe.fileHandleForWriting
        return try await withCheckedThrowingContinuation { cont in
            startContinuation = cont
        }
    }

    func stop() {
        guard let p = process else { return }
        process = nil
        try? input?.close()  // the server saves and exits when its input closes
        input = nil
        DispatchQueue.global().asyncAfter(deadline: .now() + 10) {
            if p.isRunning { p.terminate() }
        }
    }

    // MARK: Calls

    /// Send a command; decode its result.
    func call<T: Decodable>(_ cmd: String, _ args: [String: Any] = [:], as type: T.Type = T.self) async throws -> T {
        let data = try await send(cmd, args)
        do {
            return try Engine.decoder.decode(T.self, from: data)
        } catch {
            throw EngineError(message: "Distaph sent back something the app didn't understand (\(cmd)): \(error)")
        }
    }

    /// Send a command whose result doesn't matter.
    func run(_ cmd: String, _ args: [String: Any] = [:]) async throws {
        _ = try await send(cmd, args)
    }

    private func send(_ cmd: String, _ args: [String: Any]) async throws -> Data {
        guard let input else { throw EngineError(message: "Distaph's engine isn't running.") }
        let id = nextID
        nextID += 1
        let msg: [String: Any] = ["id": id, "cmd": cmd, "args": args]
        var line = try JSONSerialization.data(withJSONObject: msg)
        line.append(0x0A)
        return try await withCheckedThrowingContinuation { cont in
            pending[id] = cont
            do { try input.write(contentsOf: line) } catch {
                pending[id] = nil
                cont.resume(throwing: EngineError(message: "Couldn't reach Distaph's engine: \(error.localizedDescription)"))
            }
        }
    }

    // MARK: Receiving

    private func receive(_ data: Data) {
        guard !data.isEmpty else { return }
        buffer.append(data)
        while let nl = buffer.firstIndex(of: 0x0A) {
            let line = buffer[buffer.startIndex..<nl]
            buffer.removeSubrange(buffer.startIndex...nl)
            handleLine(Data(line))
        }
    }

    private func handleLine(_ line: Data) {
        guard let obj = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any] else { return }
        if let event = obj["event"] as? String {
            if event == "changed" {
                if let u = obj["undo"] as? [String: Any], let step = u["step"] as? String,
                   let label = u["label"] as? String {
                    onUndoable?(step, label)
                }
                onChangedElsewhere?()
                return
            }
            if event == "progress" {
                if let cmd = obj["cmd"] as? String, let done = obj["done"] as? Int,
                   let total = obj["total"] as? Int {
                    onProgress?(cmd, done, total)
                }
                return
            }
            switch event {
            case "ready":
                startContinuation?.resume(returning: .ready)
            case "needs_upgrade":
                // The engine exits right after saying this; that exit is expected.
                upgradeNeeded = true
                startContinuation?.resume(returning: .needsUpgrade(obj["message"] as? String ?? ""))
            default:
                break
            }
            startContinuation = nil
            return
        }
        guard let id = obj["id"] as? Int, let cont = pending.removeValue(forKey: id) else { return }
        if obj["ok"] as? Bool == true {
            if let u = obj["undo"] as? [String: Any], let step = u["step"] as? String,
               let label = u["label"] as? String {
                onUndoable?(step, label)
            }
            let result = obj["result"] ?? NSNull()
            let data = (try? JSONSerialization.data(withJSONObject: result, options: [.fragmentsAllowed])) ?? Data("null".utf8)
            cont.resume(returning: data)
        } else {
            cont.resume(throwing: EngineError(message: obj["error"] as? String ?? "Something went wrong."))
        }
    }

    private func noteStderr(_ text: String) {
        stderrTail = Array((stderrTail + text.split(separator: "\n").map(String.init)).suffix(12))
    }

    private func terminated(_ proc: Process) {
        // Exit 3 = "this library needs upgrading" (scripts/engine-server). Its
        // message may not have been read yet when the exit is noticed.
        if upgradeNeeded || proc.terminationStatus == 3 {
            if let start = startContinuation {
                startContinuation = nil
                start.resume(returning: .needsUpgrade("This library was made by an older Distaph. Upgrade it first."))
            }
            upgradeNeeded = false
            if process === proc { process = nil; input = nil }
            return
        }
        let why = stderrTail.suffix(4).joined(separator: "\n")
        let message = why.isEmpty ? "Distaph's engine stopped (exit \(proc.terminationStatus))." : why
        if let start = startContinuation {
            startContinuation = nil
            start.resume(throwing: EngineError(message: message))
        }
        for (_, cont) in pending {
            cont.resume(throwing: EngineError(message: "Distaph's engine stopped: \(message)"))
        }
        pending.removeAll()
        if process === proc {
            process = nil
            input = nil
            onStopped?(message)
        }
    }
}

/// For commands that return nothing useful.
struct Nothing: Decodable {
    init(from decoder: Decoder) throws {}
}
