import Foundation

struct ShareInbox {
    let root: URL
    static let limit = 20 << 20
    static func shared() throws -> ShareInbox {
        guard let container = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: "group.com.serennan.towermirror") else {
            throw CocoaError(.fileWriteNoPermission)
        }
        return ShareInbox(root: container.appendingPathComponent("IncomingFiles", isDirectory: true))
    }

    enum Failure: LocalizedError {
        case invalid, full
        var errorDescription: String? {
            switch self {
            case .invalid: return "请选择非空文件，单个文件不能超过 20 MB。"
            case .full: return "已有 10 个待导入文件，请先在 Tower 处理。"
            }
        }
    }

    private static let route = ".tower-destination.json"

    func destination(_ file: URL) throws -> ShareSession? {
        let route = file.deletingLastPathComponent().appendingPathComponent(Self.route)
        guard FileManager.default.fileExists(atPath: route.path) else { return nil }
        return try JSONDecoder().decode(ShareSession.self, from: Data(contentsOf: route))
    }

    func stage(_ source: URL, destination: ShareSession? = nil) throws -> URL {
        guard source.lastPathComponent.lowercased() != Self.route else { throw Failure.invalid }
        guard source.isFileURL, try pending().count < 10 else {
            throw source.isFileURL ? Failure.full : Failure.invalid
        }
        let values = try source.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey, .fileSizeKey])
        guard values.isRegularFile == true, values.isSymbolicLink != true,
              let size = values.fileSize, (1...Self.limit).contains(size) else { throw Failure.invalid }
        let handle = try FileHandle(forReadingFrom: source)
        defer { try? handle.close() }
        guard let data = try handle.read(upToCount: Self.limit + 1), data.count == size else { throw Failure.invalid }
        let id = UUID().uuidString
        let staging = root.appendingPathComponent("." + id, isDirectory: true)
        let final = root.appendingPathComponent(id, isDirectory: true)
        let manager = FileManager.default
        try manager.createDirectory(at: staging, withIntermediateDirectories: true)
        do {
            if let destination {
                try JSONEncoder().encode(destination).write(to: staging.appendingPathComponent(Self.route), options: .completeFileProtection)
            }
            try data.write(to: staging.appendingPathComponent(source.lastPathComponent), options: .completeFileProtection)
            try manager.moveItem(at: staging, to: final)
        } catch {
            try? manager.removeItem(at: staging)
            throw error
        }
        return final.appendingPathComponent(source.lastPathComponent)
    }

    func pending() throws -> [URL] {
        let manager = FileManager.default
        try manager.createDirectory(at: root, withIntermediateDirectories: true)
        var directory = root
        var flags = URLResourceValues()
        flags.isExcludedFromBackup = true
        try directory.setResourceValues(flags)
        var items: [(Date, URL)] = []
        for entry in try manager.contentsOfDirectory(at: root, includingPropertiesForKeys: [.creationDateKey]) {
            let name = entry.lastPathComponent
            guard UUID(uuidString: name.hasPrefix(".") ? String(name.dropFirst()) : name) != nil else { continue }
            let values = try entry.resourceValues(forKeys: [.creationDateKey, .isDirectoryKey, .isSymbolicLinkKey])
            guard values.isDirectory == true, values.isSymbolicLink != true, let date = values.creationDate else { continue }
            if date.timeIntervalSinceNow < -86400 { try manager.removeItem(at: entry); continue }
            if name.hasPrefix(".") { continue }
            let files = try manager.contentsOfDirectory(at: entry, includingPropertiesForKeys: nil)
                .filter { $0.lastPathComponent != Self.route }
            if files.count == 1 { items.append((date, files[0])) }
        }
        return items.sorted { $0.0 < $1.0 }.map(\.1)
    }

    func remove(_ file: URL) throws {
        let folder = file.deletingLastPathComponent()
        guard UUID(uuidString: folder.lastPathComponent) != nil,
              folder.deletingLastPathComponent().standardizedFileURL.path == root.standardizedFileURL.path else {
            throw Failure.invalid
        }
        try FileManager.default.removeItem(at: folder)
    }
}
