// Before Photos exports a dragged video, check Photos' own records for it:
// the original file name, size and recording date, which need no download
// (specs/19-skip-photos-exports.md). The engine then says whether a clip in
// the library is that video, and if so the export is skipped.
//
// A drag from Photos names each video exactly: its pasteboard item carries
// "com.apple.photos.object-reference.asset", whose localIdentifier is the
// video's ID in the Photos library. SwiftUI's drop doesn't show it, so the
// drag pasteboard is read directly when the drop happens.

import AppKit
import Foundation
import Photos

enum PhotosLookup {
    /// One video in the Photos library, as Photos describes it.
    struct Info: Sendable {
        let name: String        // original file name, e.g. IMG_1234.MOV
        let bytes: Int
        let recorded: Date?
        let edited: Bool        // Photos would export the edited version
    }

    enum Failure: Error { case notAllowed, sizesUnreadable }

    /// What's being dropped, one entry per dragged item in order: its Photos
    /// ID if it comes from Photos, its file if it's already on disk. Read
    /// while the drop is happening, before the drag pasteboard changes.
    @MainActor static func dragItems() -> [DragItem] {
        let ref = NSPasteboard.PasteboardType("com.apple.photos.object-reference.asset")
        return (NSPasteboard(name: .drag).pasteboardItems ?? []).map { item in
            let types = item.types.map(\.rawValue)
            var id: String?
            if let data = item.data(forType: ref),
               let plist = (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any] {
                id = plist["localIdentifier"] as? String
            }
            // A file already on disk, not one an app has yet to write. (Photos
            // also puts a file URL on the drag, but it points at a preview.)
            var file: URL?
            if AppModel.isFileOnDisk(types), let s = item.string(forType: .fileURL) {
                // Finder hands over a reference ("file:///.file/id=…"); turn
                // it into the file's path.
                file = URL(string: s).flatMap { ($0 as NSURL).filePathURL }
            }
            return DragItem(photosID: id, file: file)
        }
    }

    /// Read access, asking the first time.
    static func allowed() async -> Bool {
        switch PHPhotoLibrary.authorizationStatus(for: .readWrite) {
        case .authorized, .limited: return true
        case .notDetermined:
            let s = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
            return s == .authorized || s == .limited
        default: return false
        }
    }

    /// What Photos knows about these videos, by Photos ID. An ID Photos
    /// doesn't find is left out.
    ///
    /// The size comes from an undocumented property of the original file
    /// ("fileSize"). If it's missing, this fails rather than guess.
    static func videos(ids: [String]) async throws -> [String: Info] {
        guard await allowed() else { throw Failure.notAllowed }
        return try await Task.detached(priority: .userInitiated) { () throws -> [String: Info] in
            var out: [String: Info] = [:]
            var unreadable = false
            let assets = PHAsset.fetchAssets(withLocalIdentifiers: ids, options: nil)
            assets.enumerateObjects { asset, _, stop in
                let resources = PHAssetResource.assetResources(for: asset)
                guard let original = resources.first(where: { $0.type == .video }) else { return }
                guard let size = (original.value(forKey: "fileSize") as? NSNumber)?.intValue, size > 0 else {
                    unreadable = true
                    stop.pointee = true
                    return
                }
                let edited = resources.contains { $0.type == .fullSizeVideo || $0.type == .adjustmentData }
                out[asset.localIdentifier] = Info(name: original.originalFilename, bytes: size,
                                                  recorded: asset.creationDate, edited: edited)
            }
            if unreadable { throw Failure.sizesUnreadable }
            return out
        }.value
    }
}

/// One item on the drag pasteboard, in the order the drop lists them.
struct DragItem: Sendable {
    var photosID: String?
    var file: URL?
}
