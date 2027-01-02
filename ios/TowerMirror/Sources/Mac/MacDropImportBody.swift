import Foundation
import os

/// 授权 scope 内的 body 准备：把源文件按精确大小复制成本进程私有的临时文件（0600），
/// 再交给 `uploadTask(fromFile:)` 发送。这样 raw body 有确定的字节数与长度，
/// 不依赖自写 InputStream、也不依赖猜 `sent == size` 证明 payload 正确。
/// 临时文件只在本次导入存活，收尾即删；不是缓存，也不进 JS。
enum MacDropImportBody {
    private static let logger = Logger(subsystem: "com.serennan.towermirror", category: "DropImport")
    enum Failure: Error { case notRegular, empty, disk, shortRead, shortWrite, changed }

    /// 源文件一次性快照：描述符 + 用于前后核对的元信息（纯值，可交给 worker）。
    struct Source: Sendable {
        let descriptor: Int32
        let size: Int64
        let modified: TimeInterval
        let inode: UInt64
    }

    static func open(_ url: URL) -> Source? {
        var openError: Int32 = 0
        let descriptor = url.withUnsafeFileSystemRepresentation { path -> Int32 in
            guard let path else { openError = EINVAL; return -1 }
            let result = Darwin.open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC)
            if result < 0 { openError = errno }
            return result
        }
        guard descriptor >= 0 else {
            logger.notice("stage=body step=open errno=\(openError, privacy: .public)")
            return nil
        }
        var info = stat()
        guard fstat(descriptor, &info) == 0 else {
            let statError = errno
            Darwin.close(descriptor)
            logger.notice("stage=body step=fstat errno=\(statError, privacy: .public)")
            return nil
        }
        guard info.st_mode & mode_t(S_IFMT) == mode_t(S_IFREG) else {
            Darwin.close(descriptor)
            logger.notice("stage=body step=not_regular errno=0")
            return nil
        }
        guard info.st_size > 0 else {
            Darwin.close(descriptor)
            logger.notice("stage=body step=empty errno=0")
            return nil
        }
        let modified = TimeInterval(info.st_mtimespec.tv_sec) + TimeInterval(info.st_mtimespec.tv_nsec) / 1e9
        return Source(descriptor: descriptor, size: Int64(info.st_size),
                      modified: modified, inode: UInt64(info.st_ino))
    }

    /// 复制完成后再看一眼源文件：大小 / mtime / inode 任一变化就判失败（不拿变了的字节冒充附件）。
    static func unchanged(_ url: URL, since source: Source) -> Bool {
        guard let again = open(url) else { return false }
        defer { Darwin.close(again.descriptor) }
        return again.size == source.size && again.modified == source.modified && again.inode == source.inode
    }

    /// 分块复制到私有临时文件；返回的 URL 由调用方负责删除。
    static func copy(_ source: Source, from url: URL) throws -> URL {
        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("TowerDropImport", isDirectory: true)
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        try ensureCapacity(source.size, at: directory)
        let target = directory.appendingPathComponent(UUID().uuidString + ".body")
        let descriptor = target.withUnsafeFileSystemRepresentation { path -> Int32 in
            guard let path else { return -1 }
            return Darwin.open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0o600)
        }
        guard descriptor >= 0 else { throw Failure.disk }
        var buffer = [UInt8](repeating: 0, count: 256 * 1024)
        var total: Int64 = 0
        do {
            try url.withUnsafeFileSystemRepresentation { _ in
                while total < source.size {
                    // 取消（用户删卡片 / 切会话 / 超时 / 页面卸载）在每个分块边界生效，不跑完整个文件。
                    if Task.isCancelled { throw CancellationError() }
                    let want = Int(min(Int64(buffer.count), source.size - total))
                    let read = buffer.withUnsafeMutableBytes { Darwin.read(source.descriptor, $0.baseAddress, want) }
                    if read <= 0 { throw Failure.shortRead }
                    var written = 0
                    while written < read {
                        let step = buffer.withUnsafeBytes {
                            Darwin.write(descriptor, $0.baseAddress!.advanced(by: written), read - written)
                        }
                        if step <= 0 { throw Failure.shortWrite }
                        written += step
                    }
                    total += Int64(read)
                }
            }
        } catch {
            Darwin.close(descriptor)
            try? FileManager.default.removeItem(at: target)
            throw error
        }
        guard Darwin.close(descriptor) == 0, total == source.size else {
            try? FileManager.default.removeItem(at: target)
            throw Failure.shortWrite
        }
        return target
    }

    /// 本机可用空间要能放下这一份临时副本（留一倍余量），不够就直接回退，不落半个文件。
    private static func ensureCapacity(_ size: Int64, at directory: URL) throws {
        let values = try? directory.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey])
        if let available = values?.volumeAvailableCapacityForImportantUsage, available < size * 2 {
            throw Failure.disk
        }
    }

    static func remove(_ url: URL?) {
        guard let url else { return }
        try? FileManager.default.removeItem(at: url)
    }
}
