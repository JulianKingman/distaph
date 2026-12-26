// What the engine sends back, as Swift types. Field names follow the engine's
// JSON (snake_case converted to camelCase).

import Foundation

// MARK: Status

struct AppStatus: Decodable {
    let library: String
    let stats: LibraryStats
    let pending: Pending
    let inbox: Int
    let jobs: [JobMeta]
}

struct LibraryStats: Decodable {
    let clips: Int
    let untagged: Int
    let undated: Int
    let hours: Double
    let sources: [Source]
}

struct Source: Decodable, Identifiable, Hashable {
    let path: String
    let name: String
    let available: Bool
    let onExternalDrive: Bool
    var id: String { path }
}

struct Pending: Decodable {
    let thumbnails: Int
    let transcribe: Int
    let caption: Int
    let summarize: Int
    let suggest: Int
    let index: Int?
    let newClips: Int

    var total: Int { thumbnails + transcribe + caption + summarize + suggest + (index ?? 0) }
}

struct JobMeta: Decodable, Hashable {
    let kind: String
    let pid: Int
    let log: String
    let started: String
}

struct JobEvent: Decodable {
    let event: String
    let stage: String?
    let stages: [String]?
    let done: Int?
    let total: Int?
    let item: String?
    let etaS: Int?
    let ok: Bool?
    let summary: String?
    let problems: [String]?
    let text: String?
    let doneBytes: Int?
    let totalBytes: Int?
    let saved: String?
    let at: Double?
}

/// A processing run or footage scan, from its log (jobs.history).
struct RunSummary: Decodable, Identifiable, Hashable {
    struct Step: Decodable, Hashable {
        let step: String?
        let ok: Bool
        let summary: String?
        let problems: [String]
    }
    let kind: String
    let log: String
    let started: Double
    let ended: Double?
    let result: String
    let steps: [Step]
    let problems: [String]
    var id: String { log }
}

/// processing.status: what's waiting, and what can't be done until a drive is back.
struct ProcessingStatus: Decodable {
    struct Drive: Decodable, Hashable {
        let name: String
        let connected: Bool
    }
    let waitingButDriveNotConnected: Int
    let drives: [Drive]
}

struct JobRead: Decodable {
    let events: [JobEvent]
    let offset: Int
}

// MARK: Library

/// The Library, a take at a time: `total` counts takes, `clips` their clips.
struct TakePage: Decodable {
    let total: Int
    let clips: Int
    let takes: [Take]
}

/// Clips recorded at the same time (specs/22-angles-together.md); most hold one.
struct Take: Decodable, Identifiable {
    let id: String
    let clips: [ClipSummary]
}

struct ClipSummary: Decodable, Identifiable, Hashable {
    let id: String
    let name: String?
    let path: String
    let captureDate: String?
    let ingestedAt: String   // when it was added to the library
    let durationS: Double?
    let width: Int?
    let height: Int?
    let thumb: String?
    let available: Bool
    let projects: [String]
    let visualSummary: String?
    let about: String?
}

struct ClipDetail: Decodable {
    let id: String
    let sourceName: String?
    let path: String
    let captureDate: String?
    let ingestedAt: String   // when it was added to the library
    let captureDateSource: String?
    let durationS: Double?
    let fps: Double?
    let codec: String?
    let width: Int?
    let height: Int?
    let sizeBytes: Int
    let visualSummary: String?
    let clipAbout: String?
    let clipSummary: String?   // what's said
    let clipShows: String?
    let thumb: String?
    let playPath: String?
    let files: [ClipFile]
    let projects: [ProjectRef]
    let segments: [Segment]
    let keyframes: [Keyframe]
    let proposals: [ClipProposal]
    let angles: [OtherAngle]
}

struct OtherAngle: Decodable, Identifiable, Hashable {
    let id: String
    let name: String?
    let durationS: Double?
    let offset: Double   // added to a time in the open clip: the same instant in this one
    let thumb: String?
    let available: Bool
}

struct ClipFile: Decodable, Hashable {
    let path: String
    let status: String
    let sizeBytes: Int
    let available: Bool
    let source: String?
}

struct ProjectRef: Decodable, Hashable {
    let slug: String
    let title: String
}

struct Segment: Decodable, Identifiable, Hashable {
    let id: String
    let tIn: Double
    let tOut: Double
    let text: String
}

struct Keyframe: Decodable, Identifiable, Hashable {
    let id: String
    let t: Double
    let caption: String
}

struct ClipProposal: Decodable, Hashable {
    let project: String
    let title: String
    let isNew: Int
    let reason: String
}

// MARK: Inbox

struct InboxData: Decodable {
    let shoots: [Shoot]
    let undated: [UndatedItem]
    let dupes: [DupeItem]
    let copies: [CopiesItem]
    let count: Int
}

struct ClipCard: Decodable, Identifiable, Hashable {
    let id: String
    let name: String?
    let path: String
    let durationS: Double?
    let captureDate: String?
    let thumb: String?
    let available: Bool
    let transcribed: Bool?
    let about: String?
    let said: String?
    let shows: String?
}

struct Shoot: Decodable, Identifiable {
    let key: String
    let folder: String
    let folderLabel: String
    let source: String?
    let day: String?
    let clips: [ClipCard]
    let suggested: [Suggestion]
    let waitingForSuggestion: Bool
    var id: String { key }
    var clipIDs: [String] { clips.map(\.id) }
    func sameDay(as o: Shoot) -> Bool { day == o.day && folder == o.folder }
}

struct Suggestion: Decodable, Hashable {
    let project: String
    let title: String
    let isNew: Bool
    let reason: String
    let clips: Int
    /// Offered because footage filmed within a few days is in this project.
    let nearby: Bool
}

struct UndatedItem: Decodable, Identifiable {
    let clip: ClipCard
    let suggestions: [DateSuggestion]
    var id: String { clip.id }
}

struct DateSuggestion: Decodable, Hashable {
    let date: String
    let why: String
}

struct CompareCard: Decodable, Identifiable, Hashable {
    let id: String
    let name: String?
    let path: String
    let durationS: Double?
    let captureDate: String?
    let thumb: String?
    let available: Bool
    let width: Int?
    let height: Int?
    let codec: String?
    let fps: Double?
    let sizeBytes: Int
    let projects: [String]
    let inVideos: [String]
}

struct DupeItem: Decodable, Identifiable {
    let a: CompareCard
    let b: CompareCard
    let distance: Double
    var id: String { a.id + "~" + b.id }
}

struct CopiesItem: Decodable, Identifiable {
    let clip: CompareCard
    let files: [CopyFile]
    var id: String { clip.id }
}

struct CopyFile: Decodable, Hashable {
    let path: String
    let sizeBytes: Int
    let available: Bool
    let source: String?
}

struct AssignResult: Decodable {
    let assigned: Int
    let projects: [String]
    let created: [String]
}

struct DupeResult: Decodable {
    let kept: String
    let removed: String
    let trashed: [String]
}

struct CopiesResult: Decodable {
    let kept: String
    let trashed: [String]
    let notIdentical: [String]
}

// MARK: Projects

struct Project: Decodable, Identifiable, Hashable {
    let slug: String
    let title: String
    let notes: String?
    let parent: String?
    let depth: Int
    let clips: Int
    let clipsIncludingChildren: Int
    var id: String { slug }
}

struct CreatedProject: Decodable {
    let slug: String
    let title: String
}

// MARK: Videos

struct VideoSummary: Decodable, Identifiable, Hashable {
    let id: String
    let title: String
    let prompt: String?
    let createdAt: String
    let updatedAt: String
    let moments: Int
    let durationS: Double
}

struct Video: Decodable {
    let id: String
    let title: String
    let prompt: String?
    let items: [VideoItem]
}

/// What a moment card shows: something said or a stretch of picture, and its
/// clip (engine/moments.py describes them the same way everywhere).
protocol MomentDisplay {
    var note: String? { get }
    var segmentId: String? { get }
    var tIn: Double { get }
    var tOut: Double { get }
    var text: String? { get }
    var clipId: String { get }
    var sourceName: String? { get }
    var captureDate: String? { get }
    var path: String { get }
    var visualSummary: String? { get }
    var clipDurationS: Double? { get }
    var thumb: String? { get }
    var available: Bool { get }
    var shot: String? { get }
}

extension MomentDisplay {
    /// How the engine takes it back (videos.normalize).
    var engineRef: [String: Any] {
        segmentId.map { ["segment_id": $0] } ?? ["clip_id": clipId, "t_in": tIn, "t_out": tOut]
    }
    var title: String { text ?? shot ?? sourceName ?? "" }
}

/// One moment: something said (segmentId) or a stretch of picture (clipId +
/// tIn/tOut, from a described frame or picked by hand).
struct VideoItem: Decodable, Identifiable, Hashable, MomentDisplay {
    let idx: Int
    let note: String?
    let kind: String          // "speech" | "picture"
    let segmentId: String?
    let tIn: Double
    let tOut: Double
    let text: String?
    let clipId: String
    let sourceName: String?
    let captureDate: String?
    let path: String
    let visualSummary: String?
    let clipDurationS: Double?
    let thumb: String?
    let available: Bool
    let shot: String?
    var id: String { "\(idx)-\(segmentId ?? "\(clipId)@\(tIn)")" }
    var isPicture: Bool { segmentId == nil }

    /// How the engine takes it back (videos.normalize).
    var asEngineItem: [String: Any] {
        var d: [String: Any] = segmentId.map { ["segment_id": $0] }
            ?? ["clip_id": clipId, "t_in": tIn, "t_out": tOut]
        if let note { d["note"] = note }
        return d
    }
}

// MARK: Narratives and stories (specs/12-stories.md)

struct NarrativeSummary: Decodable, Identifiable, Hashable {
    let id: String
    let title: String
    let meaning: String?
    let status: String        // "suggested" | "kept" | "dismissed"
    let reason: String?
    let suggestedBy: String?
    let moments: Int
    let turns: Int
    let stories: Int
}

struct Narrative: Decodable {
    let id: String
    let title: String
    let meaning: String?
    let status: String
    let reason: String?
    let suggestedBy: String?
    let moments: [NarrativeMoment]
    let stories: [StoryRef]
}

struct StoryRef: Decodable, Identifiable, Hashable {
    let id: String
    let title: String
}

/// A moment that is evidence for a narrative, with its role.
struct NarrativeMoment: Decodable, Identifiable, Hashable, MomentDisplay {
    let n: Int
    let role: String          // "event" | "turn" | "reflection"
    let note: String?
    let kind: String
    let segmentId: String?
    let tIn: Double
    let tOut: Double
    let text: String?
    let clipId: String
    let sourceName: String?
    let captureDate: String?
    let path: String
    let visualSummary: String?
    let clipDurationS: Double?
    let thumb: String?
    let available: Bool
    let shot: String?
    var id: Int { n }
}

enum MomentRole: String, CaseIterable, Identifiable {
    case event, turn, reflection
    var id: String { rawValue }
    var title: String {
        switch self {
        case .event: "Event"
        case .turn: "Turn"
        case .reflection: "Reflection"
        }
    }
    var help: String {
        switch self {
        case .event: "Something that happened"
        case .turn: "Where the meaning shifts"
        case .reflection: "Saying what it meant"
        }
    }
    var icon: String {
        switch self {
        case .event: "circle.fill"
        case .turn: "arrow.turn.up.right"
        case .reflection: "text.bubble"
        }
    }
}

struct Created: Decodable {
    let id: String
    let title: String
}

struct CreatedVideo: Decodable {
    let id: String
    let title: String
}

struct ExportResult: Decodable {
    let fcpxml: String
    let cut: String
    let moments: Int
    let offlineFiles: [String]
    let job: JobMeta?
}

// MARK: Search

struct SearchResults: Decodable {
    let level: String
    let query: String
    let candidates: Int
    let results: [SearchHit]
}

struct SearchHit: Decodable, Identifiable, Hashable {
    let id: String
    let clipId: String
    let tIn: Double?
    let tOut: Double?
    let echo: String?
    let captureDate: String?
    let sourceName: String?
    let score: Double
}

// MARK: Settings

struct ModelInfo: Decodable, Identifiable, Hashable {
    let role: String
    let label: String
    let about: String
    let repo: String?
    let installed: Bool
    let partial: Bool
    let sizeBytes: Int
    var id: String { role }
}

struct ClaudeInfo: Decodable {
    let installed: Bool
    let signedIn: Bool
    let path: String?
    let method: String?
    let problem: String?
}

/// AI assistants and the library (specs/11-mcp-server.md).
struct AssistantsInfo: Decodable {
    let enabled: Bool
    let command: String?
    let problem: String?
    let clients: [AssistantClient]
    let sessions: [AssistantSession]
}

struct AssistantClient: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let installed: Bool
    let connected: Bool
    let note: String?
}

struct AssistantSession: Decodable, Hashable {
    let pid: Int
    let started: String
    let client: String?
}

// MARK: Dropping footage (specs/16-drop-and-import.md)

/// Where imported copies go, and whether that works right now.
struct ImportsFolder: Decodable, Equatable {
    let path: String?
    let chosen: Bool
    let available: Bool
    let problem: String?
    let insideSource: String?
}

/// A dropped video whose footage is already a clip (specs/18).
struct KnownVideo: Decodable, Identifiable, Equatable {
    let path: String
    let clipId: String
    let name: String?
    var id: String { path }
    var label: String { name ?? (path as NSString).lastPathComponent }
}

/// Dropped footage from one folder outside every watched folder. `videos`
/// and `bytes` count only footage new to the library.
struct DropGroup: Decodable, Identifiable, Equatable {
    let folder: String
    let dropped: [String]
    let videos: Int
    let bytes: Int
    let canWatch: Bool
    let known: [KnownVideo]
    let deleted: [KnownVideo]
    var id: String { folder }
}

/// A Photos video the library already has, found before export (specs/19).
struct PhotosMatch: Decodable, Equatable {
    let clipId: String
    let name: String?
}

/// The same check for videos an app handed over.
struct ReceivedCheck: Decodable, Equatable {
    let videos: Int
    let bytes: Int
    let known: [KnownVideo]
    let deleted: [KnownVideo]
}

struct DropPlan: Decodable {
    let scan: [String]
    let outside: [DropGroup]
    let skipped: [String]
    let received: ReceivedCheck
    let imports: ImportsFolder

    var known: [KnownVideo] { outside.flatMap(\.known) + received.known }
    var deleted: [KnownVideo] { outside.flatMap(\.deleted) + received.deleted }
    var newVideos: Int { outside.reduce(0) { $0 + $1.videos } + received.videos }
}

struct TakenDrop: Decodable {
    let newSources: [String]
    let job: JobMeta
}

struct IncomingFolder: Decodable {
    let path: String
}

// MARK: Formatting

enum Fmt {
    static func duration(_ s: Double?) -> String {
        guard let s, s.isFinite else { return "" }
        let total = Int(s.rounded())
        let h = total / 3600, m = (total % 3600) / 60, sec = total % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, sec) : String(format: "%d:%02d", m, sec)
    }

    static func timecode(_ s: Double) -> String {
        let total = Int(s)
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    static func bytes(_ n: Int) -> String {
        ByteCountFormatter.string(fromByteCount: Int64(n), countStyle: .file)
    }

    /// The day it was filmed, the way the engine's local_day counts it: in the
    /// date's own time zone, or this Mac's when the date is in UTC.
    /// "2026-01-25T03:41:46+00:00" → "24 Jan 2026" (in the US).
    static func day(_ iso: String?) -> String {
        guard let iso, iso.count >= 10 else { return "No date" }
        var ymd = String(iso.prefix(10))
        if iso.hasSuffix("+00:00") || iso.hasSuffix("Z"),
           let instant = ISO8601DateFormatter().date(from: iso.replacingOccurrences(of: "+00:00", with: "Z")) {
            let c = Calendar.current.dateComponents([.year, .month, .day], from: instant)
            ymd = String(format: "%04d-%02d-%02d", c.year ?? 0, c.month ?? 0, c.day ?? 0)
        }
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        f.locale = Locale(identifier: "en_US_POSIX")
        guard let d = f.date(from: ymd) else { return ymd }
        return d.formatted(date: .abbreviated, time: .omitted)
    }

    /// The time of day it was filmed (see `day`), or nil when only the day is known.
    static func time(_ iso: String?) -> String? {
        guard let iso, iso.count > 10 else { return nil }
        if iso.hasSuffix("+00:00") || iso.hasSuffix("Z"),
           let instant = ISO8601DateFormatter().date(from: iso.replacingOccurrences(of: "+00:00", with: "Z")) {
            return instant.formatted(date: .omitted, time: .shortened)
        }
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        f.locale = Locale(identifier: "en_US_POSIX")
        return f.date(from: String(iso.dropFirst(11).prefix(5)))?.formatted(date: .omitted, time: .shortened)
    }

    static func eta(_ s: Int?) -> String {
        guard let s, s > 0 else { return "" }
        if s < 60 { return "under a minute left" }
        if s < 3600 { return "about \(s / 60) min left" }
        return String(format: "about %.1f h left", Double(s) / 3600)
    }

    static let stageNames: [String: String] = [
        "import": "Importing", "scan": "Finding footage", "thumbnails": "Making thumbnails",
        "transcribe": "Transcribing", "caption": "Describing frames",
        "summarize": "Summarizing clips",
        "suggest": "Suggesting projects", "duplicates": "Looking for duplicates",
        "index": "Indexing for search",
    ]
}

struct DeletePlan: Decodable {
    let clips: Int
    let files: Int
    let bytes: Int
    let usedInVideos: [String: [String]]
    let offline: [String]
}

struct DeleteResult: Decodable {
    let deleted: Int
    let trashed: [String]
}
