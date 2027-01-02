import Foundation
import SQLite3

struct ChromeHistoryEntry: Equatable, Sendable {
    let url: URL
    let title: String
    let visitCount: Int
    let lastVisitTime: Int64
}

/// 只接触明确的 History 文件；读取发生在唯一临时副本中。
enum ChromeHistoryReader {
    enum ReadError: Error { case invalidDatabase }
    static let profiles = ["Default"] + (1...7).map { "Profile \($0)" }

    static func load(directory: URL, limit: Int = 5_000) throws -> [ChromeHistoryEntry] {
        try read(directory: directory, limit: limit).entries
    }

    static func read(directory: URL, limit: Int = 5_000) throws -> ChromeHistorySnapshot {
        let manager = FileManager.default
        let root = try validatedRoot(directory)
        let temporary = manager.temporaryDirectory.appendingPathComponent("tower-chrome-\(UUID())", isDirectory: true)
        do { try manager.createDirectory(at: temporary, withIntermediateDirectories: true) }
        catch { throw ChromeHistoryReadError(diagnostics: ChromeHistoryDiagnostics(stage: .copy)) }
        defer { try? manager.removeItem(at: temporary) }
        var entries: [URL: ChromeHistoryEntry] = [:]
        var profileCount = 0, readCount = 0, failureCount = 0
        var failedStage = ChromeHistoryDiagnostics.Stage.profiles
        for (index, profile) in profiles.enumerated() {
            let copy = temporary.appendingPathComponent("History-\(index)")
            switch readProfile(root.appendingPathComponent(profile), root: root, copy: copy, limit: limit) {
            case .absent: continue
            case .failed(let stage): profileCount += 1; failureCount += 1; failedStage = stage
            case .success(let rows):
                profileCount += 1; readCount += 1
                merge(rows, into: &entries)
            }
        }
        let diagnostics = ChromeHistoryDiagnostics(stage: readCount > 0 ? .ready : failedStage, profileCount: profileCount,
            readCount: readCount, failureCount: failureCount, entryCount: entries.count)
        guard readCount > 0 else { throw ChromeHistoryReadError(diagnostics: diagnostics) }
        return ChromeHistorySnapshot(entries: entries.values.sorted(by: ranksBefore), diagnostics: diagnostics)
    }

    private enum ProfileRead {
        case absent, failed(ChromeHistoryDiagnostics.Stage), success([ChromeHistoryEntry])
    }

    private static func readProfile(_ folder: URL, root: URL, copy: URL, limit: Int) -> ProfileRead {
        let source: URL
        do {
            guard let validated = try validatedSource(folder, root: root) else { return .absent }
            source = validated
        } catch let error as ChromeHistoryReadError { return .failed(error.diagnostics.stage) }
        catch { return .failed(metadataStage(error)) }
        do { try copySnapshot(from: source, to: copy) }
        catch { return .failed(.copy) }
        do { return .success(try read(database: copy, limit: limit)) }
        catch { return .failed(.database) }
    }

    private static func validatedRoot(_ directory: URL) throws -> URL {
        let root = directory.resolvingSymlinksInPath().standardizedFileURL
        do {
            let values = try root.resourceValues(forKeys: [.isDirectoryKey])
            guard values.isDirectory == true else {
                throw ChromeHistoryReadError(diagnostics: ChromeHistoryDiagnostics(stage: .profiles))
            }
        } catch let error as ChromeHistoryReadError { throw error }
        catch { throw ChromeHistoryReadError(diagnostics: ChromeHistoryDiagnostics(stage: metadataStage(error))) }
        return root
    }

    private static func validatedSource(_ folder: URL, root: URL) throws -> URL? {
        let values: URLResourceValues
        do { values = try folder.resourceValues(forKeys: [.isDirectoryKey, .isSymbolicLinkKey]) }
        catch { if isMissing(error) { return nil }; throw error }
        guard values.isDirectory == true, values.isSymbolicLink == false else {
            throw ChromeHistoryReadError(diagnostics: ChromeHistoryDiagnostics(stage: .profiles))
        }
        let source = folder.appendingPathComponent("History")
        let file = try source.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
        guard file.isRegularFile == true, file.isSymbolicLink == false,
              source.resolvingSymlinksInPath().standardizedFileURL.path.hasPrefix(root.path + "/") else {
            throw ChromeHistoryReadError(diagnostics: ChromeHistoryDiagnostics(stage: .profiles))
        }
        return source
    }

    private static func isMissing(_ error: Error) -> Bool {
        let error = error as NSError
        return (error.domain == NSCocoaErrorDomain && [NSFileNoSuchFileError, NSFileReadNoSuchFileError].contains(error.code))
            || (error.domain == NSPOSIXErrorDomain && error.code == Int(ENOENT))
    }

    private static func metadataStage(_ error: Error) -> ChromeHistoryDiagnostics.Stage {
        let error = error as NSError
        let denied = (error.domain == NSCocoaErrorDomain && error.code == NSFileReadNoPermissionError)
            || (error.domain == NSPOSIXErrorDomain && [Int(EACCES), Int(EPERM)].contains(error.code))
        return denied ? .access : .profiles
    }

    private static func merge(_ rows: [ChromeHistoryEntry], into entries: inout [URL: ChromeHistoryEntry]) {
        for row in rows {
            if let prior = entries[row.url] {
                entries[row.url] = ChromeHistoryEntry(url: row.url,
                    title: row.lastVisitTime >= prior.lastVisitTime ? row.title : prior.title,
                    visitCount: max(row.visitCount, prior.visitCount), lastVisitTime: max(row.lastVisitTime, prior.lastVisitTime))
            } else { entries[row.url] = row }
        }
    }

    /// SQLite 必须看到与副本主库同名的 WAL / journal，才能读到尚未 checkpoint 的记录。
    static func copySnapshot(from source: URL, to destination: URL) throws {
        let manager = FileManager.default
        for suffix in ["", "-wal", "-journal"] {
            let file = URL(fileURLWithPath: source.path + suffix)
            if !suffix.isEmpty, !manager.fileExists(atPath: file.path) { continue }
            let values = try file.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
            guard values.isRegularFile == true, values.isSymbolicLink == false else { throw ReadError.invalidDatabase }
            let copy = URL(fileURLWithPath: destination.path + suffix)
            try manager.copyItem(at: file, to: copy)
            let copied = try copy.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
            guard copied.isRegularFile == true, copied.isSymbolicLink == false else { throw ReadError.invalidDatabase }
        }
    }

    static func suggestions(in entries: [ChromeHistoryEntry], for query: String, limit: Int = 12) -> [ChromeHistoryEntry] {
        let text = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, limit > 0 else { return [] }
        return Array(entries.filter {
            $0.url.absoluteString.range(of: text, options: [.caseInsensitive, .diacriticInsensitive]) != nil
                || $0.title.range(of: text, options: [.caseInsensitive, .diacriticInsensitive]) != nil
        }.sorted(by: ranksBefore).prefix(limit))
    }

    private static func ranksBefore(_ lhs: ChromeHistoryEntry, _ rhs: ChromeHistoryEntry) -> Bool {
        if lhs.visitCount != rhs.visitCount { return lhs.visitCount > rhs.visitCount }
        if lhs.lastVisitTime != rhs.lastVisitTime { return lhs.lastVisitTime > rhs.lastVisitTime }
        return lhs.url.absoluteString < rhs.url.absoluteString
    }

    private static func read(database file: URL, limit: Int) throws -> [ChromeHistoryEntry] {
        var database: OpaquePointer?
        guard sqlite3_open_v2(file.path, &database, SQLITE_OPEN_READONLY, nil) == SQLITE_OK else {
            if let database { sqlite3_close(database) }
            throw ReadError.invalidDatabase
        }
        defer { sqlite3_close(database) }
        var statement: OpaquePointer?
        let sql = "SELECT url, title, visit_count, last_visit_time FROM urls ORDER BY visit_count DESC, last_visit_time DESC LIMIT ?"
        guard sqlite3_prepare_v2(database, sql, -1, &statement, nil) == SQLITE_OK else { throw ReadError.invalidDatabase }
        defer { sqlite3_finalize(statement) }
        sqlite3_bind_int(statement, 1, Int32(min(max(limit, 0), 10_000)))
        var rows: [ChromeHistoryEntry] = []
        var result = sqlite3_step(statement)
        while result == SQLITE_ROW {
            if let rawURL = sqlite3_column_text(statement, 0),
               let url = BrowserURL.webURL(String(cString: rawURL)) {
                let title = sqlite3_column_text(statement, 1).map { String(cString: $0) } ?? ""
                rows.append(ChromeHistoryEntry(url: url, title: title,
                    visitCount: Int(sqlite3_column_int64(statement, 2)), lastVisitTime: sqlite3_column_int64(statement, 3)))
            }
            result = sqlite3_step(statement)
        }
        guard result == SQLITE_DONE else { throw ReadError.invalidDatabase }
        return rows
    }
}

/// 一次性导入的资料索引。网址记录只从当前选中的资料文件读取。
struct ImportedChromeProfiles {
    struct Index: Decodable {
        let defaultProfile: String
        let profiles: [String: String]
    }
    private struct Row: Decodable {
        let url: String
        let title: String
        let visitCount: Int
        let lastVisitTime: Int64
    }
    let directory: URL
    let index: Index

    init(directory: URL) throws {
        self.directory = directory
        index = try JSONDecoder().decode(Index.self, from: Data(contentsOf: directory.appendingPathComponent("profiles.json")))
        guard index.profiles[index.defaultProfile] != nil,
              index.profiles.values.allSatisfy({ $0 == "Default" || $0.range(of: #"^Profile [0-9]+$"#, options: .regularExpression) != nil })
        else { throw ChromeHistoryReader.ReadError.invalidDatabase }
    }

    func entries(for name: String?) throws -> [ChromeHistoryEntry] {
        guard let name, let folder = index.profiles[name] else { return [] }
        let data = try Data(contentsOf: directory.appendingPathComponent(folder + ".json"))
        return try JSONDecoder().decode([Row].self, from: data).compactMap { row in
            guard let url = BrowserURL.webURL(row.url), url.user == nil, url.password == nil else { return nil }
            return ChromeHistoryEntry(url: url, title: row.title, visitCount: row.visitCount, lastVisitTime: row.lastVisitTime)
        }
    }
}
