import AppKit
import UniformTypeIdentifiers

/// 网页对要上传的文件写的限制。
enum FileLimits {
    /// 拆成一条条：「.pdf」「image/*」「*.pdf;*.doc」「图片|.png;.jpg」都会出现。
    /// 写了不限、或有系统不认识的类型时返回空，和浏览器一样不拦，由网页自己查。
    static func rules(_ accepts: [String]) -> [String] {
        var seen = Set<String>()
        let all = accepts.flatMap { ($0.split(separator: "|").last ?? "").split(separator: ";") }
            .map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
            .map { $0.hasPrefix("*.") ? String($0.dropFirst()) : $0 }
            .filter { !$0.isEmpty && seen.insert($0).inserted }
        return all.contains { ["*", "*/*", ".*"].contains($0) || strange($0) } ? [] : all
    }

    static func fits(_ file: String, _ rule: String) -> Bool {
        let file = URL(fileURLWithPath: file)
        if rule.hasPrefix(".") { return file.lastPathComponent.lowercased().hasSuffix(rule) }
        guard let type = UTType(filenameExtension: file.pathExtension) else { return false }
        if rule.hasSuffix("/*") { return type.preferredMIMEType?.hasPrefix(String(rule.dropLast())) == true }
        return UTType(mimeType: rule).map(type.conforms(to:)) == true
    }

    private static func strange(_ rule: String) -> Bool {
        !rule.hasPrefix(".") && !rule.hasSuffix("/*") && UTType(mimeType: rule)?.isDynamic != false
    }
}

#if TOWER_CHROMIUM
/// upload 登记下的文件：等网页来要，对得上它的限制才交。
@MainActor
final class BrowserAgentUpload {
    let files: [String]
    private(set) var asked = false
    private(set) var refusal: String?

    init(_ files: [String]) { self.files = files }

    /// -> 交给网页的文件；空数组是不交。只答一次。
    func answer(_ mode: TowerFileMode, _ accepts: [String]) -> [String] {
        guard !asked else { return [] }
        asked = true
        refusal = Self.refusal(files, mode, accepts)
        return refusal == nil ? files : []
    }

    static func refusal(_ files: [String], _ mode: TowerFileMode, _ accepts: [String]) -> String? {
        if mode == .folder { return "网页要的是整个文件夹，upload 只能传文件，请用户自己选" }
        if mode == .save { return "网页要的是保存位置，不是上传" }
        if mode == .one, files.count > 1 { return "网页这里只收一个文件，给了 \(files.count) 个" }
        let rules = FileLimits.rules(accepts)
        let odd = files.filter { file in !rules.isEmpty && !rules.contains { FileLimits.fits(file, $0) } }
        guard !odd.isEmpty else { return nil }
        let wanted = rules.prefix(30).map { kinds[$0] ?? $0 }.joined(separator: " ")
        return "网页只收 \(wanted)，\(odd.map { URL(fileURLWithPath: $0).lastPathComponent }.joined(separator: "、")) 不符合"
    }

    /// 内核头一次问的时候还没把大类展开成扩展名，说给会话 AI 听要写明白。
    private static let kinds = ["image/*": "图片（.png .jpg 等）", "video/*": "视频（.mp4 .mov 等）", "audio/*": "声音（.mp3 .m4a 等）"]
}

/// 每一页最后是谁动的：网页要文件时，用户自己点出来的照常弹框，会话 AI 点出来的不弹。
@MainActor
final class BrowserAgentHands {
    private var agent: [ObjectIdentifier: ContinuousClock.Instant] = [:]
    private var user: [ObjectIdentifier: ContinuousClock.Instant] = [:]
    private var monitor: Any?

    /// 只有真人的鼠标键盘走系统事件；会话 AI 的点击直接送进内核，这里看不到。
    func watch() {
        guard monitor == nil else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown, .leftMouseUp, .keyDown]) { [weak self] event in
            MainActor.assumeIsolated { self?.note(event) }
            return event
        }
    }

    private func note(_ event: NSEvent) {
        guard let window = event.window else { return }
        var view = window.firstResponder as? NSView
        if event.type != .keyDown, let content = window.contentView {
            view = content.hitTest(content.superview?.convert(event.locationInWindow, from: nil) ?? event.locationInWindow)
        }
        while let here = view, !(here is TowerChromiumView) { view = here.superview }
        if let view { user[ObjectIdentifier(view)] = .now }
    }

    func agentTouched(_ view: NSView) { agent[ObjectIdentifier(view)] = .now }

    /// 网页只在被点过几秒内要得出文件框，过了这会儿的不算它的。
    func agentCaused(_ view: NSView) -> Bool {
        let key = ObjectIdentifier(view)
        guard let at = agent[key], .now - at < .seconds(6) else { return false }
        return user[key].map { $0 < at } ?? true
    }
}

extension BrowserAgentControl {
    /// 网页要文件了。nil：用户自己点的，照旧弹系统面板；空数组：取消。
    func filesWanted(_ mode: TowerFileMode, _ accepts: [String], from view: TowerChromiumView,
                     tab: UUID, in group: MacBrowserRuntimeGroup) -> [String]? {
        guard hands.agentCaused(view) else {
            if hidesDialogs { panelsHeld += 1; return [] }
            return nil
        }
        let driver = group.pane.flatMap { selections[$0] === group && group.state.selectedID == tab ? sessions[$0]?.driver : nil }
        if let upload = driver?.upload, !upload.asked { return upload.answer(mode, accepts) }
        driver?.chooserBlocked = true
        return []
    }
}

extension BrowserAgentPage {
    /// 登记文件、真点一下，等网页来要；几秒没来要就作废。
    func deliver(files: [String], to target: Ref) async throws -> [String: Any] {
        guard !files.isEmpty, files.allSatisfy({ FileManager.default.fileExists(atPath: $0) }) else {
            throw BrowserAgentFailure("要传的文件不在了，请核对路径")
        }
        guard !files.contains(where: withheld) else { throw BrowserAgentFailure("这是 Tower 的账号密码文件，不传") }
        let pending = BrowserAgentUpload(files)
        upload = pending
        defer { upload = nil }
        _ = try await click(target, chooser: true, status: "正在传文件")
        feedback.note("正在传文件")
        let end = ContinuousClock.now.advanced(by: .seconds(4))
        while !pending.asked, .now < end { try await pause(60) }
        guard pending.asked else {
            return ["ok": false, "error": "点了但网页没有要文件，它可能不是上传按钮；登记的文件已作废"]
        }
        if let refusal = pending.refusal { return ["ok": false, "error": refusal] }
        return ["ok": true, "uploaded": files.map { URL(fileURLWithPath: $0).lastPathComponent }]
    }

    /// 这一步里网页要过文件、被取消了，答复里提一句改用 upload。
    func noted(_ result: [String: Any]) -> [String: Any] {
        guard chooserBlocked else { return result }
        chooserBlocked = false
        let hint = "网页要选文件，没有弹系统框；传文件改用 upload（ref 指上传按钮，files 给绝对路径）"
        return result.merging(["note": [result["note"] as? String, hint].compactMap { $0 }.joined(separator: "；")]) { $1 }
    }
}
#endif
