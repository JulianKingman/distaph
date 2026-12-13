// Where things are: the Distaph install (scripts, skill) and your library.

import Foundation

enum AppPaths {
    /// The Distaph install: a folder with bin/distaph and scripts/.
    /// Debug builds prefer the checkout they were built from, so running from
    /// Xcode uses the scripts you're editing.
    static func appRoot() -> URL? {
        var candidates: [URL] = []
        #if DEBUG
        candidates.append(URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()   // Distaph/
            .deletingLastPathComponent()   // Distaph (project folder)
            .deletingLastPathComponent()   // macos/
            .deletingLastPathComponent())  // checkout root
        #endif
        candidates.append(Bundle.main.bundleURL.deletingLastPathComponent())
        candidates.append(URL(fileURLWithPath: "/Applications/Distaph"))
        return candidates.first {
            FileManager.default.isExecutableFile(atPath: $0.appendingPathComponent("bin/distaph").path)
                && FileManager.default.fileExists(atPath: $0.appendingPathComponent("scripts/engine-server").path)
        }
    }

    /// Environment for the engine and jobs. Apps opened from Finder get a
    /// minimal PATH, so the usual install places for uv, ffmpeg and claude are
    /// added explicitly.
    static func environment(appRoot: URL, library: URL) -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let extra = [appRoot.appendingPathComponent("bin").path,
                     "\(home)/.local/bin", "/opt/homebrew/bin", "/usr/local/bin"]
        let existing = (env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin")
        env["PATH"] = (extra + [existing]).joined(separator: ":")
        env["DISTAPH_LIBRARY"] = library.path
        env["DISTAPH_HOME"] = appRoot.path
        env["PYTHONUNBUFFERED"] = "1"
        return env
    }
}

enum LibraryPointer {
    static let configName = "distaph.toml"
    static let pointer = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent(".config/distaph/library")
    static let defaultLocation = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Distaph")

    /// The library the command line would use: $DISTAPH_LIBRARY, else the
    /// saved choice, else ~/Distaph.
    static func current() -> URL {
        if let env = ProcessInfo.processInfo.environment["DISTAPH_LIBRARY"], !env.isEmpty {
            return URL(fileURLWithPath: (env as NSString).expandingTildeInPath)
        }
        if let text = try? String(contentsOf: pointer, encoding: .utf8) {
            let path = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if !path.isEmpty {
                return URL(fileURLWithPath: (path as NSString).expandingTildeInPath)
            }
        }
        return defaultLocation
    }

    static func isLibrary(_ url: URL) -> Bool {
        FileManager.default.fileExists(atPath: url.appendingPathComponent(configName).path)
    }

    static func remember(_ url: URL) throws {
        try FileManager.default.createDirectory(
            at: pointer.deletingLastPathComponent(), withIntermediateDirectories: true)
        try (url.path + "\n").write(to: pointer, atomically: true, encoding: .utf8)
    }

    /// Keep <library>/.claude/skills/distaph pointing at this install's skill,
    /// so Claude Code in the library knows how to work with it.
    static func linkSkill(appRoot: URL, library: URL) {
        let fm = FileManager.default
        let target = appRoot.appendingPathComponent("skill")
        let link = library.appendingPathComponent(".claude/skills/distaph")
        try? fm.createDirectory(at: link.deletingLastPathComponent(), withIntermediateDirectories: true)
        if let dest = try? fm.destinationOfSymbolicLink(atPath: link.path), dest == target.path { return }
        var isDir: ObjCBool = false
        if fm.fileExists(atPath: link.path, isDirectory: &isDir), isDir.boolValue,
           (try? fm.destinationOfSymbolicLink(atPath: link.path)) == nil {
            return  // someone keeps their own copy there on purpose
        }
        try? fm.removeItem(at: link)
        try? fm.createSymbolicLink(at: link, withDestinationURL: target)
    }
}

/// Run a script to completion and collect its output (for one-off commands
/// like init and upgrade; everything else goes through the engine server).
struct ScriptResult {
    let status: Int32
    let stdout: String
    let stderr: String
}

func runScript(_ executable: URL, _ args: [String], env: [String: String], cwd: URL? = nil) async -> ScriptResult {
    await withCheckedContinuation { cont in
        let p = Process()
        p.executableURL = executable
        p.arguments = args
        p.environment = env
        if let cwd { p.currentDirectoryURL = cwd }
        let out = Pipe(), err = Pipe()
        p.standardOutput = out
        p.standardError = err
        p.standardInput = FileHandle.nullDevice
        final class Box: @unchecked Sendable { var out = Data(), err = Data() }
        let box = Box()
        let group = DispatchGroup()
        group.enter(); group.enter()
        DispatchQueue.global().async { box.out = out.fileHandleForReading.readDataToEndOfFile(); group.leave() }
        DispatchQueue.global().async { box.err = err.fileHandleForReading.readDataToEndOfFile(); group.leave() }
        p.terminationHandler = { proc in
            group.notify(queue: .global()) {
                cont.resume(returning: ScriptResult(
                    status: proc.terminationStatus,
                    stdout: String(decoding: box.out, as: UTF8.self),
                    stderr: String(decoding: box.err, as: UTF8.self)))
            }
        }
        do { try p.run() } catch {
            cont.resume(returning: ScriptResult(status: -1, stdout: "", stderr: error.localizedDescription))
        }
    }
}
