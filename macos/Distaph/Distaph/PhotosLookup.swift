// Before Photos exports a dragged video, check Photos' own records for it:
// the original file name, size and recording date, which need no download
// (specs/19-skip-photos-exports.md). The engine then says whether a clip in
// the library is that video, and if so the export is skipped.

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

    /// The videos whose original file name (without extension, any case) is
    /// one of `stems`, by that stem.
    ///
    /// The size comes from an undocumented property of the original file
    /// ("fileSize"). If it's missing, this fails rather than guess: a match
    /// by name alone isn't enough to skip an export.
    static func videos(named stems: Set<String>) async throws -> [String: [Info]] {
        guard await allowed() else { throw Failure.notAllowed }
        return try await Task.detached(priority: .userInitiated) { () throws -> [String: [Info]] in
            var out: [String: [Info]] = [:]
            var unreadable = false
            let assets = PHAsset.fetchAssets(with: .video, options: nil)
            assets.enumerateObjects { asset, _, stop in
                let resources = PHAssetResource.assetResources(for: asset)
                guard let original = resources.first(where: { $0.type == .video }) else { return }
                let stem = (original.originalFilename as NSString).deletingPathExtension.lowercased()
                guard stems.contains(stem) else { return }
                guard let size = (original.value(forKey: "fileSize") as? NSNumber)?.intValue, size > 0 else {
                    unreadable = true
                    stop.pointee = true
                    return
                }
                let edited = resources.contains { $0.type == .fullSizeVideo || $0.type == .adjustmentData }
                out[stem, default: []].append(Info(name: original.originalFilename, bytes: size,
                                                   recorded: asset.creationDate, edited: edited))
            }
            if unreadable { throw Failure.sizesUnreadable }
            return out
        }.value
    }
}
