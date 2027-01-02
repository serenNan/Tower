import AppKit
import WebKit
import os

@MainActor
final class MacDropProbeWebView: WKWebView {
    private let dropProbe = MacFileDropProbe()
    var onFileDrop: ((NSPasteboard) -> Void)?

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        onFileDrop?(sender.draggingPasteboard)
        let startRead = dropProbe.prepare(sender.draggingPasteboard)
        defer { startRead?() }
        return super.performDragOperation(sender)
    }
}

@MainActor
private final class MacFileDropProbe {
    private let logger = Logger(subsystem: "com.serennan.towermirror", category: "FileDropProbe")
    private let queue = DispatchQueue(label: "tower.file-drop-probe", qos: .utility)
    private var running = false

    func prepare(_ pasteboard: NSPasteboard) -> (() -> Void)? {
        let types = pasteboard.types ?? []
        let promise = types.contains { NSFilePromiseReceiver.readableDraggedTypes.contains($0.rawValue) }
        let objects = pasteboard.readObjects(forClasses: [NSURL.self],
                                             options: [.urlReadingFileURLsOnly: true]) as? [NSURL] ?? []
        logger.notice("stage=drop types=\(types.count, privacy: .public) file_url=\(types.contains(.fileURL), privacy: .public) promise=\(promise, privacy: .public) urls=\(objects.count, privacy: .public)")
        logDeclaredTypes(pasteboard)
        guard !running else {
            logger.notice("stage=skip reason=busy")
            return nil
        }
        running = true
        let deadline = ProcessInfo.processInfo.systemUptime + 2
        let files = objects.prefix(3).enumerated().compactMap { open($0.element, index: $0.offset) }
        guard !files.isEmpty else { running = false; return nil }
        let logger = logger
        let queue = queue
        return { [weak self] in
            queue.async { [weak self] in
                for file in files {
                    let result = MacFileDropReader.read(deadline: deadline, chunk: {
                        try file.handle.read(upToCount: $0) ?? Data()
                    }, cleanup: {
                        try? file.handle.close()
                        if file.scoped { file.url.stopAccessingSecurityScopedResource() }
                    })
                    logger.notice("stage=read index=\(file.index, privacy: .public) scoped=\(file.scoped, privacy: .public) status=\(result.status.rawValue, privacy: .public) bytes=\(result.bytes, privacy: .public) domain=\(result.domain, privacy: .public) code=\(result.code, privacy: .public)")
                }
                Task { @MainActor in self?.running = false }
            }
        }
    }

    /// 只读声明的类型标识与 item 列表，不调用任何取数据的 API，不影响原有返回值。
    private func logDeclaredTypes(_ pasteboard: NSPasteboard) {
        let board = (pasteboard.types ?? []).map(\.rawValue)
        let allItems = pasteboard.pasteboardItems ?? []
        // 只取前 4 个 item 的声明类型做元数据，溢出计数交给 line 的 prefix 负责。
        let items = allItems.prefix(MacDropTypeSummary.maximumItems).map { $0.types.map(\.rawValue) }
        let images = MacDropTypeSummary.imageIdentifiers.filter {
            pasteboard.availableType(from: [NSPasteboard.PasteboardType($0)]) != nil
        }
        logger.notice("stage=drop-types \(MacDropTypeSummary.line(boardTypes: board, itemTypes: items, itemCount: allItems.count, availableImages: images), privacy: .public)")
    }

    private struct OpenFile {
        let url: NSURL
        let handle: FileHandle
        let scoped: Bool
        let index: Int
    }

    private func open(_ url: NSURL, index: Int) -> OpenFile? {
        let scoped = url.startAccessingSecurityScopedResource()
        let descriptor = Darwin.open(url.fileSystemRepresentation, O_RDONLY | O_NONBLOCK | O_CLOEXEC)
        var info = stat()
        let valid = descriptor >= 0 && fstat(descriptor, &info) == 0
        guard valid, info.st_mode & mode_t(S_IFMT) == mode_t(S_IFREG) else {
            let code = valid ? EINVAL : errno
            if descriptor >= 0 { Darwin.close(descriptor) }
            if scoped { url.stopAccessingSecurityScopedResource() }
            let result = MacFileDropResult.failure(NSError(domain: NSPOSIXErrorDomain, code: Int(code)))
            logger.notice("stage=open index=\(index, privacy: .public) scoped=\(scoped, privacy: .public) domain=\(result.domain, privacy: .public) code=\(result.code, privacy: .public)")
            return nil
        }
        return OpenFile(url: url, handle: FileHandle(fileDescriptor: descriptor, closeOnDealloc: true),
                        scoped: scoped, index: index)
    }
}
