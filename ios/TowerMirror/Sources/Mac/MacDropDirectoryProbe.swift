#if TOWER_DROP_DIR_PROBE
import AppKit
import Foundation
import os

/// 只在 TOWER_DROP_DIR_PROBE 构建里编译。测的是「同沙盒原生对一个被拖入文件的可读性」，
/// 不读一个字节内容，不枚举目录，不碰上传/发送链路。
@MainActor
final class MacDropDirectoryProbe {
    static let shared = MacDropDirectoryProbe()
    static let bookmarkKey = "tower.dropdir.probe.bookmark"

    private let logger = Logger(subsystem: "com.serennan.towermirror", category: "DropDirProbe")
    private let bookmark = ScopedBookmarkFile(key: MacDropDirectoryProbe.bookmarkKey)
    private var target = MacDropProbeTarget()
    /// NSOpenPanel.delegate 是 weak，必须由这里强持有，否则校验回调不会生效。
    private var gate: DirectoryGate?

    private init() {}

    /// 菜单按钮用：是否有 30 秒内的真实 drop 捕获。
    var hasFreshTarget: Bool {
        target.valid(now: ProcessInfo.processInfo.systemUptime) != nil
    }

    /// 唯一写入捕获时刻的入口：由 MacWebController 的真实 drop 回调调用。
    func capture(_ pasteboard: NSPasteboard) {
        let urls = pasteboard.readObjects(forClasses: [NSURL.self],
                                          options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        target.capture(urls, now: ProcessInfo.processInfo.systemUptime)
        emit("stage=capture files=\(max(0, urls.count)) kept=\(target.url != nil)")
    }

    // MARK: - 三个入口

    /// 授权验证：baseline（面板之前）→ 面板 → 存 bookmark → scoped 复测。
    func authorize() {
        guard let url = freshTarget() else { return }
        measure(stage: .beforePicker, url: url)
        guard let candidate = MacDropProbeTarget.candidateDirectory(for: url) else {
            emit(MacDropProbeLog.choice("rejected"))
            return notice("这个文件不在微信拖拽临时区域，请重新从微信拖一次。")
        }
        // 面板内校验（selector 未通过就点不了「授权验证」），返回后再 guard 一次作防御。
        guard let directory = pickDirectory(startingAt: candidate) else {
            return emit(MacDropProbeLog.choice("cancelled"))
        }
        guard MacDropProbeTarget.sameDirectory(directory, candidate) else {
            emit(MacDropProbeLog.choice("not-candidate"))
            return notice("所选目录不是本次允许的临时目录。")
        }
        guard MacDropProbeTarget.contained(url, in: directory) else {
            emit(MacDropProbeLog.choice("outside"))
            return notice("所选目录不含刚才那个文件，请重新从微信拖一次。")
        }
        do {
            try bookmark.save(directory)
        } catch {
            emit(MacDropProbeLog.choice("save-failed"))
            return notice("授权保存失败，请重试。")
        }
        // 面板已给该目录授权，这次只记「面板后」客观结果，不作可复用证据。
        scopedMeasure(url: url, stage: .afterPicker)
    }

    /// 重测：不弹面板，靠 bookmark 复用授权；越界即拒。
    func replay() {
        guard let url = freshTarget() else { return }
        guard bookmark.hasBookmark else {
            emit(MacDropProbeLog.choice("no-bookmark"))
            return notice("还没有验证授权，请先点「授权验证最近拖入文件」。")
        }
        scopedMeasure(url: url, stage: .bookmarkReplay)
    }

    func revoke() {
        let had = bookmark.hasBookmark
        bookmark.clear()
        target.clear()
        emit("stage=bookmark had=\(had) cleared=\(!bookmark.hasBookmark)")
        notice(had ? "验证授权已清除。进程已获得的系统授权可能到进程退出才完全释放。"
                   : "本来就没有验证授权，无需清除。")
    }

    // MARK: - 内部

    private func freshTarget() -> URL? {
        guard let url = target.valid(now: ProcessInfo.processInfo.systemUptime) else {
            emit(MacDropProbeLog.choice("no-target"))
            notice("请重新从微信拖一次文件，再点这个菜单。")
            return nil
        }
        return url
    }

    /// 走已保存的 bookmark：书签缺失才记 denied；无沙盒时不再依据 scope 返回值判定。
    private func scopedMeasure(url: URL, stage: MacDropProbeStage) {
        guard MacDropProbeTarget.inWechatTempArea(url) else {
            emit(MacDropProbeLog.choice("outside"))
            return notice("这个文件不在微信拖拽临时区域，请重新从微信拖一次。")
        }
        do {
            let lease = try bookmark.openAccess()
            defer { lease.release() }
            let directory = lease.url
            guard MacDropProbeTarget.contained(url, in: directory) else {
                emit(MacDropProbeLog.choice("outside"))
                return notice("所选目录不含刚才那个文件，请重新从微信拖一次。")
            }
            // 无沙盒时 scope 返回值不代表权限，started 必须按真实读取结果写，否则日志不再是证据。
            let readable = FileManager.default.isReadableFile(atPath: url.path)
            emit(MacDropProbeLog.scope(stage: stage, started: readable))
            guard readable else {
                emit(MacDropProbeLog.choice("scope-denied"))
                return notice("这个文件读不了，请重新从微信拖一次。")
            }
            measure(stage: stage, url: url)
        } catch {
            emit(MacDropProbeLog.scope(stage: stage, started: false))
            emit(MacDropProbeLog.choice("scope-denied"))
        }
    }

    private func pickDirectory(startingAt candidate: URL) -> URL? {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        panel.directoryURL = candidate
        panel.message = "请选择提示里定位的那个临时目录本身。只测能否打开该文件的句柄，不读取内容、不上传、不发送。"
        panel.prompt = "授权验证"
        // 可自由导航，但只有等于本次候选的目录才能被提交/选中，OS 不会为被拒的目录授予权限。
        let gate = DirectoryGate(expected: candidate)
        self.gate = gate
        panel.delegate = gate
        defer {
            panel.delegate = nil
            self.gate = nil
        }
        guard panel.runModal() == .OK else { return nil }
        return panel.url
    }

    /// stat + open + close，不读字节。open 与 regular 分开记，非普通文件按失败计。
    private func measure(stage: MacDropProbeStage, url: URL) {
        var info = stat()
        let descriptor = url.withUnsafeFileSystemRepresentation { path -> Int32 in
            guard let path else { return -1 }
            return Darwin.open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC)
        }
        let opened = descriptor >= 0
        var regular = false
        var size: Int64 = -1
        var code: Int32 = opened ? 0 : errno
        if opened {
            if fstat(descriptor, &info) == 0, info.st_mode & mode_t(S_IFMT) == mode_t(S_IFREG) {
                regular = true
                size = Int64(info.st_size)
            } else {
                code = EINVAL // 打开成功但不是普通文件：按失败记
            }
            Darwin.close(descriptor)
        }
        emit(MacDropProbeLog.measure(stage: stage, prefix: "file_index=0 ", opened: opened,
                                    regular: regular, errno: code, size: size))
    }

    private func emit(_ line: String) {
        guard MacDropProbeLog.safe(line) else { return logger.notice("stage=emit-blocked") }
        logger.notice("\(line, privacy: .public)")
    }

    private func notice(_ text: String) {
        let alert = NSAlert()
        alert.messageText = text
        alert.alertStyle = .informational
        alert.addButton(withTitle: "好")
        alert.runModal()
    }
}

/// 面板内提交校验：只放行与预期候选解析后完全相同的目录。
@MainActor
private final class DirectoryGate: NSObject, NSOpenSavePanelDelegate {
    private let expected: URL

    init(expected: URL) {
        self.expected = expected
    }

    /// 只启用候选目录本身，别的一律置灰：不扩到祖先或子目录，杜绝「选中更宽目录」这条路。
    /// 面板用 `directoryURL` 直接预置在候选目录，不依赖目录项点击导航。
    func panel(_ sender: Any, shouldEnable url: URL) -> Bool {
        MacDropProbeTarget.sameDirectory(url, expected)
    }

    /// SDK 导入的精确签名：返回即通过，throw 即拒绝（错误文案通用，不带路径/文件名）。
    func panel(_ sender: Any, validate url: URL) throws {
        guard MacDropProbeTarget.sameDirectory(url, expected) else {
            throw NSError(domain: "TowerDropDirProbe", code: 1, userInfo: [
                NSLocalizedDescriptionKey: "只能选择提示里的那个临时目录本身。"
            ])
        }
    }
}
#endif
