#if TOWER_CHROMIUM
import AppKit

extension BrowserAgentPage {
    /// 单次最多返回的条目；超出时先舍文字、保控件，并说明少了多少。
    private static let limit = 400

    func tree() async throws -> BrowserAgentTree {
        BrowserAgentTree(try await command("Accessibility.getFullAXTree")["nodes"] as? [[String: Any]] ?? [])
    }

    func names() async throws -> [String] {
        try await visible().map(\.name).filter { !$0.isEmpty }
    }

    func snapshot(filter: String) async throws -> [String: Any] {
        feedback.note("正在读取页面")
        // 只等主要内容：图片、统计脚本迟迟不完不算，读到什么先给什么。
        let start = ContinuousClock.now
        var count = -1
        while loading(), ContinuousClock.now - start < .seconds(5) {
            // 这一页早就到了，只是一直在转圈。
            if ContinuousClock.now - arrived > .seconds(3) { break }
            try await pause(50)
            guard ContinuousClock.now - start > .milliseconds(1000) else { continue }
            let now = try await self.tree().items.count
            if now == count, now > 0 { break }
            count = now
            try await pause(400)
        }
        try await sync()
        pin(true)
        let tree = try await tree()
        var items = try await redact(tree.items)
        known = Set(items.map(\.name))
        let wanted = filter.lowercased()
        var verdicts: [Int: [String: Any]] = [:]
        if !wanted.isEmpty {
            // 不是凭名称命中的输入框先问清楚：敏感的一律当没找到，连数量都不反映，免得靠筛选猜出验证码。
            func named(_ item: BrowserAgentTree.Item) -> Bool { item.name.lowercased().contains(wanted) }
            items = items.filter { named($0) || ($0.kind == .field && ($0.name.isEmpty || $0.value.lowercased().contains(wanted))) }
            verdicts = try await survey(items.filter { !named($0) })
            items = items.filter { item in
                if named(item) { return true }
                guard let verdict = verdicts[item.node] else { return false }
                if (verdict["hint"] as? String)?.lowercased().contains(wanted) == true { return true }
                return verdict["sensitive"] as? Bool == false && (verdict["value"] as? String ?? item.value).lowercased().contains(wanted)
            }
        }
        let total = items.count
        items = Self.trim(items)
        verdicts.merge(try await survey(items.filter { $0.kind != .text && verdicts[$0.node] == nil })) { $1 }
        var rows: [(ref: Ref, row: [String: Any])] = []
        for item in items {
            guard item.kind != .text else {
                rows.append((Ref(node: item.node, kind: .text, role: item.role, name: item.name), ["role": item.role, "name": hide(item.name)]))
                continue
            }
            guard let verdict = verdicts[item.node] else { continue }
            let (ref, row) = describe(item, verdict)
            // 名称取自前面那段文字时，文字本身就不用再列一遍。
            if item.name.isEmpty, let last = rows.last, last.ref.kind == .text, last.ref.name == ref.name { rows.removeLast() }
            rows.append((ref, row))
        }
        return try await publish(rows, omitted: total - items.count, frames: tree.frames)
    }

    /// 页面别处回显的敏感值一起遮掉。
    func hide(_ text: String) -> String { BrowserAgentTree.hide(filled().hide(text), secrets) }

    /// 先遮再截；反过来的话，恰好被截断的验证码认不出来，会漏出前几位。
    func clip(_ text: String, _ limit: Int) -> String { String(hide(text).prefix(limit)) }

    /// 先收齐页面上所有敏感字段的当前值，再产出任何文字。
    func learn() async throws {
        let closed = try await enclosed().inputs
        let found = try await relate(nil, BrowserAgentScript.secrets, closed).compactMap { $0 as? String }
        // 页面文字读出来时空白已合并，多行内容要按合并后的样子也认一遍。
        secrets.formUnion(found + found.map { BrowserAgentTree.clean($0) })
    }

    private func redact(_ items: [BrowserAgentTree.Item]) async throws -> [BrowserAgentTree.Item] {
        try await learn()
        return items.map { var item = $0; item.name = clip(item.name, 200); item.value = clip(item.value, 500); return item }
    }

    /// 页面脚本走不进封闭组件，用内核的全页快照补上：里面的输入类控件，以及没法逐项检查的框架。
    private func enclosed() async throws -> (inputs: [Int], frames: [Int]) {
        let shot = try await command("DOMSnapshot.captureSnapshot", ["computedStyles": [String]()])
        guard let found = BrowserAgentTree.enclosed(shot) else { throw BrowserAgentFailure("页面正在变化，请重新读取") }
        return found
    }

    /// 页面上现在有什么；回显的敏感值已遮掉。
    func visible() async throws -> [BrowserAgentTree.Item] { try await redact(try await tree().items) }

    private static func trim(_ items: [BrowserAgentTree.Item]) -> [BrowserAgentTree.Item] {
        guard items.count > limit else { return items }
        var room = max(0, limit - items.filter { $0.kind != .text }.count)
        return Array(items.filter { item in
            guard item.kind == .text else { return true }
            room -= 1
            return room >= 0
        }.prefix(limit))
    }

    private func describe(_ item: BrowserAgentTree.Item, _ verdict: [String: Any]) -> (Ref, [String: Any]) {
        // 输入类控件必须明确判过「不敏感」才给值。
        let sensitive = verdict["sensitive"] as? Bool ?? (item.kind == .field)
        var row = item.states
        row["role"] = item.role
        let name = item.name.isEmpty ? verdict["hint"] as? String ?? "" : item.name
        let shownName = sensitive ? hide(name).replacingOccurrences(of: #"\d{3,}"#, with: "…", options: .regularExpression) : hide(name)
        row["name"] = name.isEmpty ? "（无名称）" : shownName
        if sensitive { row["sensitive"] = true }
        else if item.kind == .field { row["value"] = verdict["value"] as? String ?? item.value }
        if let on = verdict["checked"] { row["checked"] = on }
        if let line = verdict["row"] as? String, !line.isEmpty, line != row["name"] as? String { row["row"] = line }
        let readonly = item.states["readonly"] != nil || verdict["readonly"] != nil
        if readonly { row["readonly"] = true }
        if let shown = verdict["shown"] as? String, !shown.isEmpty { row["shown"] = shown }
        if let options = verdict["options"] as? [String] { row["options"] = options }
        return (Ref(node: item.node, kind: item.kind, role: item.role, name: name,
                    print: verdict["print"] as? String ?? "", sensitive: sensitive, readonly: readonly, popup: item.popup,
                    password: verdict["password"] != nil), row)
    }

    private func publish(_ rows: [(ref: Ref, row: [String: Any])], omitted: Int, frames: Int) async throws -> [String: Any] {
        let info = try await evaluate(BrowserAgentScript.page) as? [String: Any] ?? [:]
        refs = rows.map(\.ref)
        stamp = String(UUID().uuidString.lowercased().filter(\.isHexDigit).prefix(6))
        var result: [String: Any] = ["ok": true, "url": shownAddress, "title": hide(info["title"] as? String ?? ""),
            "items": rows.enumerated().map { index, row in row.row.merging(["ref": "\(stamp):\(index + 1)"]) { _, new in new } }]
        if omitted > 0 { result["omitted"] = "还有 \(omitted) 项没列出，用 text 筛选" }
        if info["paper"] as? Bool == true { result["note"] = "这是 PDF，文字列不出来：用 screenshot 看画面，scroll 传 x、y 翻页" }
        else if frames > 0 { result["frames"] = "页面有 \(frames) 个内嵌框架，里面的内容读不到，其他网站的截图也看不到" }
        if loading() { result["loading"] = true }
        if info["guarded"] as? Bool == true {
            result["verify"] = "网站要求真人验证，内容被挡在后面：请用户在 Mac 右侧网页里自己完成，完成后再读取。别反复刷新或重开，会越拦越严"
        }
        if rows.contains(where: \.ref.password) { result["login"] = loginHint() }
        if let note = opened() { result["opened"] = note }
        result.merge(try await saved(within: 0)) { $1 }
        return result
    }

    /// 一次问清所有控件的指纹、敏感与否和真实值；已消失的控件不返回。
    func survey(_ items: [BrowserAgentTree.Item]) async throws -> [Int: [String: Any]] {
        guard !items.isEmpty else { return [:] }
        let context = try await world()
        let handles = try await handles(items.map(\.node))
        let found = items.indices.filter { handles[$0] != nil }
        guard !found.isEmpty else { return [:] }
        let result = try await command("Runtime.callFunctionOn", [
            "executionContextId": context, "functionDeclaration": BrowserAgentScript.survey, "returnByValue": true,
            "arguments": [["value": found.map { items[$0].name }], ["value": found.map { items[$0].kind == .field }]] + found.map { ["objectId": handles[$0]!] },
        ])
        let values = (result["result"] as? [String: Any])?["value"] as? [Any] ?? []
        guard values.count == found.count else { throw BrowserAgentFailure("页面正在变化，请重新读取") }
        var verdicts: [Int: [String: Any]] = [:]
        for (index, value) in zip(found, values) {
            guard var value = value as? [String: Any] else { continue }
            // 提示和选项直接取自页面原文，先遮掉回显再参与筛选和输出。
            let texts = ["hint", "near", "tag"].map { hide(value[$0] as? String ?? "") }
            value["hint"] = [String(texts[0].prefix(60)), String(texts[1].suffix(60)), texts[2]].first { !$0.isEmpty }
            for (key, limit) in [("value", 500), ("shown", 100), ("row", 60)] { value[key] = (value[key] as? String).map { clip($0, limit) } }
            value["options"] = (value["options"] as? [String])?.map { clip($0, 100) }
            verdicts[items[index].node] = value
        }
        return verdicts
    }

    func wait(_ text: String, gone: Bool) async throws -> [String: Any] {
        feedback.note(gone ? "正在等待消失" : "正在等待出现")
        let wanted = BrowserAgentTree.clean(text, 200)
        let end = ContinuousClock.now.advanced(by: .seconds(15))
        repeat {
            let start = ContinuousClock.now
            // 换页途中读不到树不算失败，下一轮再看。
            if let names = try? await names(), !loading() || !gone, names.contains(where: { $0.contains(wanted) }) != gone {
                known.formUnion(names)
                return ["ok": true, "url": shownAddress]
            }
            // 大页面读一次要更久，间隔跟着放宽，避免一直占着主线程。
            let cost = ContinuousClock.now - start
            try await pause(max(300, Int(cost / .milliseconds(1)) * 3))
        } while ContinuousClock.now < end
        return ["ok": false, "error": "15 秒内没有等到「\(wanted)」\(gone ? "消失" : "出现")"]
    }

    // MARK: 截图

    /// 图片按网页坐标的尺寸保存，图上的像素就是点击用的 x、y。密码、验证码的明文会先遮住。
    func screenshot() async throws -> [String: Any] {
        feedback.note("正在截图")
        pin(true)
        for _ in 1...3 {
            let hidden = try await conceal()
            let shot = try await command("Page.captureScreenshot", ["format": "png"])
            // 截图的工夫可能冒出新的敏感字段；再查一遍，有就作废重截。
            guard try await conceal() == 0 else { continue }
            guard let info = try await evaluate(BrowserAgentScript.page) as? [String: Any],
                  let width = (info["width"] as? NSNumber)?.intValue, let height = (info["height"] as? NSNumber)?.intValue,
                  let text = shot["data"] as? String, let data = Data(base64Encoded: text),
                  let path = try Self.store(data, width: width, height: height) else { throw BrowserAgentFailure("截图失败，请稍后再试") }
            var result: [String: Any] = ["ok": true, "path": path, "width": width, "height": height,
                                         "url": shownAddress]
            if hidden > 0 { result["note"] = "密码、验证码类字段和其他网站的内嵌框架在图里是空白" }
            return result
        }
        throw BrowserAgentFailure("页面一直在变，没法保证遮住密码、验证码，没有截图")
    }

    /// 遮住所有敏感字段和查不了的框架，返回新遮住几处；有一处遮不住就不给截图。
    private func conceal() async throws -> Int {
        let closed = try await enclosed()
        guard let fresh = try await relate(nil, BrowserAgentScript.veil, closed.inputs + closed.frames).first as? Int, fresh >= 0
        else { throw BrowserAgentFailure("有密码、验证码类字段遮不住，没有截图") }
        return fresh
    }

    /// 把一批节点一起交给页面函数；target 是函数里的 this。有节点已消失就报错，不悄悄跳过。
    @discardableResult
    func relate(_ target: Int?, _ function: String, values: [Any] = [], _ nodes: [Int]) async throws -> [Any] {
        var call: [String: Any] = ["functionDeclaration": function, "returnByValue": true]
        if let target { call["objectId"] = try await handle(target) } else { call["executionContextId"] = try await world() }
        let handles = try await handles(nodes)
        guard !handles.contains(nil) else { throw BrowserAgentFailure("页面正在变化，请重新读取") }
        call["arguments"] = values.map { ["value": $0] } + handles.map { ["objectId": $0!] }
        let value = (try await command("Runtime.callFunctionOn", call)["result"] as? [String: Any])?["value"]
        return value as? [Any] ?? value.map { [$0] } ?? []
    }

    private func handles(_ nodes: [Int]) async throws -> [String?] {
        var handles = [String?](repeating: nil, count: nodes.count)
        try await withThrowingTaskGroup(of: (Int, String?).self) { group in
            for (index, node) in nodes.enumerated() {
                group.addTask { @MainActor in (index, try? await self.handle(node)) }
            }
            for try await (index, handle) in group { handles[index] = handle }
        }
        return handles
    }

    private static func store(_ data: Data, width: Int, height: Int) throws -> String? {
        guard let image = NSBitmapImageRep(data: data)?.cgImage, width > 0, height > 0,
              let canvas = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                     space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
        canvas.interpolationQuality = .high
        canvas.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
        guard let scaled = canvas.makeImage(),
              let jpeg = NSBitmapImageRep(cgImage: scaled).representation(using: .jpeg, properties: [.compressionFactor: 0.75]) else { return nil }
        let files = FileManager.default
        let folder = files.homeDirectoryForCurrentUser.appendingPathComponent(".tower-browser/shots")
        try files.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        // 只留一天内的最近 40 张。
        let old = try files.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.contentModificationDateKey]).map {
            ($0, (try? $0.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast)
        }.sorted { $0.1 > $1.1 }
        for (index, entry) in old.enumerated() where index >= 39 || entry.1.timeIntervalSinceNow < -86400 { try? files.removeItem(at: entry.0) }
        let file = folder.appendingPathComponent("\(UUID().uuidString.lowercased().prefix(12)).jpg")
        guard files.createFile(atPath: file.path, contents: jpeg, attributes: [.posixPermissions: 0o600]) else { return nil }
        return file.path
    }
}
#endif
