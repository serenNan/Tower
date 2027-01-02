#if TOWER_CHROMIUM
import Foundation

extension BrowserAgentPage {
    struct Plan {
        let geometry: [Double]
        let x: Double
        let y: Double
        let segmented: Bool
    }

    /// 代填存好的账号时放行到哪一步：密码框只给密码，账号、公司框仍然不许是验证码、卡号。
    enum Grant: String { case none = "", account, password }

    /// 复核控件并移动光标到位；身份核对后再算一次位置，目标挪动过就不点。
    func aim(_ target: Ref, typing: Bool = false, granted: Grant = .none, press: Bool = true, button: Bool = false,
             chooser: Bool = false, status: String) async throws -> Plan {
        if typing, target.sensitive, granted == .none { throw BrowserAgentFailure(Self.secret) }
        let request: [String: Any] = ["print": target.print, "name": target.name, "typing": typing, "granted": granted.rawValue, "press": press, "button": button, "chooser": chooser]
        // 页面还在排版（弹出菜单、内容补载）时目标会挪位；还没点，重新对准最多三次。
        for attempt in 1...3 {
            let first = try await prepare(target, request.merging(["preview": true]) { $1 })!
            guard let view else { throw CancellationError() }
            try await feedback.approach(view, geometry: first.geometry, status: status)
            try await authorize()
            if let plan = try await prepare(target, request.merging(["expected": first.geometry]) { $1 }, mayShift: attempt < 3) { return plan }
        }
        throw BrowserAgentFailure("控件一直在移动，没有点")
    }

    /// 组合填写提交前先看按钮合不合格，不合格就连填都不填。
    func inspect(_ button: Ref) async throws {
        _ = try await prepare(button, ["print": button.print, "name": button.name, "press": true, "button": true, "preview": true])
    }

    /// mayShift 时目标挪了位返回 nil，由调用方重新对准。
    private func prepare(_ target: Ref, _ request: [String: Any], mayShift: Bool = false) async throws -> Plan? {
        if target.kind == .text, try await call(target.node, BrowserAgentScript.contains, [target.name]) as? Bool != true {
            throw BrowserAgentFailure("这段文字已变化，请重新读取页面")
        }
        let value = try await call(target.node, BrowserAgentScript.prepare, [request]) as? [String: Any]
        if mayShift, value?["shifted"] as? Bool == true { return nil }
        guard value?["ok"] as? Bool == true, let geometry = value?["geometry"] as? [Double],
              let x = value?["x"] as? Double, let y = value?["y"] as? Double
        else {
            if let about = value?["about"] as? String, !about.isEmpty {
                let hint = value?["floating"] as? Bool == true ? "它是浮层，不用的话按 Escape 或点空白处收起" : "先处理它"
                throw BrowserAgentFailure("控件被「\(clip(about, 40))」挡住，\(hint)")
            }
            throw BrowserAgentFailure(value?["error"] as? String ?? "控件状态读不到，请重新读取页面")
        }
        return Plan(geometry: geometry, x: x, y: y, segmented: value?["segmented"] as? Bool == true)
    }

    // MARK: 鼠标

    /// chooser 表示这一下就是为了让网页要文件，文件框本身也可以点。
    func click(_ target: Ref, hover: Bool = false, chooser: Bool = false, status: String? = nil) async throws -> [String: Any] {
        let plan = try await aim(target, press: !hover, chooser: chooser, status: status ?? (hover ? "正在悬停" : "正在点击"))
        var whole = true
        if hover { try await move(plan.x, plan.y) } else { whole = try await press(target.node, plan) }
        try await feedback.confirm(hover ? "已悬停" : "已点击")
        guard whole else { return ["ok": true, "note": "按下后控件就被页面换掉或停用了，没有收到完整的点击，请读取核对"] }
        // 勾选和开关直接带回点完的状态，省得再读一遍整页。
        guard !hover, ["checkbox", "radio", "switch"].contains(target.role), let now = try? await call(target.node, BrowserAgentScript.toggled)
        else { return ["ok": true] }
        return ["ok": true, "checked": now]
    }

    /// 带守卫的点击：没落在目标上的会被拦下并报错。返回目标有没有收到完整的一次点击。
    /// submitting 是组合提交的前提（输入框、应有内容、按钮指纹），到点完为止都要对得上。
    @discardableResult
    func press(_ node: Int, _ plan: Plan, submitting: (field: Int, text: String, print: String)? = nil) async throws -> Bool {
        if let submitting {
            try await relate(node, BrowserAgentScript.watchPress, values: [submitting.text, submitting.print], [submitting.field])
        } else { try await call(node, BrowserAgentScript.watchPress) }
        willDispatch("点击结果未确认")
        try await tap(plan.x, plan.y, guarded: true)
        guard let state = try await settled(BrowserAgentScript.endPress) else { return true }
        if state["changed"] as? Bool == true { throw BrowserAgentFailure("输入内容或按钮刚变了，已拦下") }
        guard state["landed"] as? Int == 0 else { return (state["clicked"] as? Int ?? 0) > 0 }
        guard (state["blocked"] as? Int ?? 0) > 0 else { throw BrowserAgentFailure("没能确认点到了目标") }
        nothingDispatched()
        throw BrowserAgentFailure("点击位置被其他内容挡住，已拦下，没有点到别处")
    }

    /// 收起守卫并取回结果。已经换页时守卫随旧页面消失，返回 nil，由后续结果说明；没换页却读不到就如实报未知。
    private func settled(_ script: String) async throws -> [String: Any]? {
        if let state = try? await evaluate("(\(script))()") as? [String: Any] { return state }
        try await sync()
        guard strayed else { throw BrowserAgentFailure("没能确认这一步的结果") }
        return nil
    }

    func point(_ request: BrowserAgentRequest, press: Bool) async throws -> [String: Any] {
        guard let x = request.x, let y = request.y, let info = try await evaluate(BrowserAgentScript.page) as? [String: Any],
              let width = info["width"] as? Double, let height = info["height"] as? Double, x < width, y < height
        else { throw BrowserAgentFailure("坐标不在网页画面内，请按最新截图取点") }
        if press, let refusal = try await evaluate(BrowserAgentScript.refusal(x, y)) as? String { throw BrowserAgentFailure(refusal) }
        guard let view else { throw CancellationError() }
        let geometry = [max(0, x - 12), max(0, y - 12), 24, 24, width, height]
        try await feedback.approach(view, geometry: geometry, status: press ? "正在点击" : "正在悬停")
        try await authorize()
        willDispatch(press ? "点击结果未确认" : "悬停结果未确认", pressing: press)
        if press { try await tap(x, y) } else { try await move(x, y) }
        try await feedback.confirm(press ? "已点击" : "已悬停")
        return ["ok": true]
    }

    private func move(_ x: Double, _ y: Double) async throws {
        _ = try await command("Input.dispatchMouseEvent", ["type": "mouseMoved", "x": x, "y": y, "button": "none"])
    }

    private func tap(_ x: Double, _ y: Double, guarded: Bool = false) async throws {
        try await move(x, y)
        // 鼠标移过去的工夫页面可能已经换了，守卫不在就不按。
        if guarded, try await evaluate("!!globalThis.towerPress") as? Bool != true { throw BrowserAgentFailure("页面刚变化，没有点") }
        let button: [String: Any] = ["x": x, "y": y, "button": "left", "clickCount": 1]
        try await hold("Input.dispatchMouseEvent", down: button.merging(["type": "mousePressed"]) { $1 },
                       up: button.merging(["type": "mouseReleased"]) { $1 })
        try await release()
    }

    func scroll(_ request: BrowserAgentRequest) async throws -> [String: Any] {
        feedback.note("正在滚动")
        let info = try await evaluate(BrowserAgentScript.page) as? [String: Any]
        var x = (info?["width"] as? Double ?? 0) / 2, y = (info?["height"] as? Double ?? 0) / 2
        if !request.ref.isEmpty {
            let plan = try await aim(entry(request.ref), press: false, status: "正在滚动")
            (x, y) = (plan.x, plan.y)
        } else { try await authorize() }
        willDispatch("滚动结果未确认", pressing: false)
        let before = info?["scroll"] as? Double
        _ = try await command("Input.dispatchMouseEvent", ["type": "mouseWheel", "x": x, "y": y,
                                                           "deltaX": request.x ?? 0, "deltaY": request.y ?? 0])
        try await pause(200)
        let after = try await evaluate(BrowserAgentScript.page) as? [String: Any]
        var result: [String: Any] = ["ok": true]
        if let now = after?["scroll"] as? Double, let most = after?["bottom"] as? Double {
            result["position"] = "页面滚动到 \(Int(now)) / \(Int(most))"
            if now == before, request.ref.isEmpty { result["note"] = "整页没有移动，可能要在内部区域滚动：传该区域里任一项的 ref" }
        }
        return result
    }

    // MARK: 键盘

    func fill(_ target: Ref, _ text: String) async throws -> [String: Any] {
        let plan = try await aim(target, typing: true, status: "正在填写")
        if plan.segmented {
            willDispatch("填写结果未确认")
            let result = try await call(target.node, BrowserAgentScript.assign, [text, target.name]) as? [String: Any]
            guard let value = result?["value"] as? String else { throw BrowserAgentFailure(Self.secret) }
            guard value == text else { throw BrowserAgentFailure("页面不接受这个写法，现在是「\(value)」；日期写 2026-01-31，时间写 09:30") }
            try await feedback.confirm("已填写")
            return ["ok": true, "value": value]
        }
        try await press(target.node, plan)
        return try await replace(target, with: text)
    }

    /// 焦点已点到目标之后：全选、输入、回读。焦点不对就不发任何按键；begin 在第一个按键之前调用。
    func replace(_ target: Ref, with text: String, granted: Grant = .none, begin: () -> Void = {}) async throws -> [String: Any] {
        let start = try await call(target.node, BrowserAgentScript.watchKeys, [true, target.name, "edit", granted.rawValue]) as? [String: Any]
        if start?["sensitive"] as? Bool == true { throw BrowserAgentFailure(Self.secret) }
        guard start?["ok"] as? Bool == true else { throw BrowserAgentFailure("焦点没有落在目标输入框，没有输入", soft: true) }
        willDispatch("填写结果未确认")
        begin()
        let text = text.replacingOccurrences(of: "\r\n", with: "\n")
        var complete = true
        if text.isEmpty {
            if start?["empty"] as? Bool != true {
                complete = try await guarded()
                if complete { try await stroke(.parse("Backspace")!) }
            }
        }
        else { complete = try await type(text) }
        try await pause(30)
        let end = try await evaluate("(\(BrowserAgentScript.endKeys))()") as? [String: Any]
        if end?["sensitive"] as? Bool == true {
            throw BrowserAgentFailure(granted == .password ? "输入途中它切成了明文，已停止" : "输入途中它变成了密码、验证码类字段，已停止，请用户自己填写")
        }
        if !complete || (end?["blocked"] as? Int ?? 0) > 0 { throw BrowserAgentFailure("输入途中焦点离开了目标输入框，已停止，多余按键已拦下") }
        guard let value = end?["value"] as? String else { throw BrowserAgentFailure("输入框被页面换掉了，读不到当前值") }
        try await feedback.confirm("已填写")
        // 富文本末尾总会带一个换行，不算差异；普通输入框必须一字不差。
        let settled = end?["rich"] as? Bool == true ? value.trimmingCharacters(in: .newlines) : value
        if settled == text { return ["ok": true, "value": value] }
        if value == start?["before"] as? String { return ["ok": false, "value": value, "error": "页面没有接受输入，值还是原来的"] }
        return ["ok": true, "value": value, "matched": false, "note": "页面把内容改成了 value 里的样子，请核对"]
    }

    private static let secret = "密码、验证码类字段只能由用户自己填写；登录密码可以用 login 填用户存好的"

    /// 短的英文数字逐键输入，联想和格式化脚本才会触发；中文和长文本按输入法上屏的方式插入。
    /// 返回 false 表示中途停下。
    private func type(_ text: String) async throws -> Bool {
        var pending = ""
        func flush() async throws -> Bool {
            guard !pending.isEmpty else { return true }
            guard try await guarded() else { return false }
            typed += pending
            _ = try await command("Input.insertText", ["text": pending])
            pending = ""
            return true
        }
        for value in text {
            if text.count <= 64, let key = BrowserAgentKeys.character(value) {
                guard try await flush(), try await guarded() else { return false }
                typed.append(value)
                try await stroke(key)
            } else { pending.append(value) }
        }
        return try await flush()
    }

    /// 每一段输入之前都核对焦点：焦点可能被页面移到内嵌框架，那里守卫拦不到。
    private func guarded() async throws -> Bool { try await evaluate(BrowserAgentScript.safeKeys) as? Bool == true }

    private func stroke(_ key: BrowserAgentKeys) async throws {
        try await hold("Input.dispatchKeyEvent", down: key.event(down: true), up: key.event(down: false))
        try await release()
    }

    func press(_ text: String, on target: Ref?) async throws -> [String: Any] {
        guard let key = BrowserAgentKeys.parse(text) else {
            throw BrowserAgentFailure("不支持这个按键。可用 Enter、Tab、Shift+Tab、Escape、方向键、Home、End、PageUp、PageDown、Backspace、Delete、Space、Command+A")
        }
        var target = target
        if let target { _ = try await aim(target, press: false, status: "正在按键") } else {
            feedback.note("正在按键")
            try await authorize()
            // 可能改内容的按键先弄清焦点在哪个控件上，免得改到密码、验证码。
            if key.mode != "none", try await evaluate(BrowserAgentScript.idle) as? Bool != true {
                if let item = try await tree().items.first(where: { $0.states["focused"] as? Bool == true }) {
                    target = Ref(node: item.node, kind: item.kind, role: item.role, name: item.name)
                } else {
                    let framed = try await evaluate(BrowserAgentScript.framed) as? Bool
                    if key.mode == "edit" || framed != false { throw BrowserAgentFailure("看不出焦点在哪个控件上，没有按键；请传 ref") }
                }
            }
        }
        guard let target else {
            willDispatch("按键结果未确认")
            try await stroke(key)
            try await pause(30)
            return ["ok": true]
        }
        let start = try await call(target.node, BrowserAgentScript.watchKeys, [false, target.name, key.mode]) as? [String: Any]
        if start?["sensitive"] as? Bool == true { throw BrowserAgentFailure(Self.secret) }
        guard start?["ok"] as? Bool == true else { throw BrowserAgentFailure("这个控件拿不到焦点，没有按键") }
        willDispatch("按键结果未确认")
        try await stroke(key)
        try await pause(30)
        guard let end = try await settled(BrowserAgentScript.endKeys) else { return ["ok": true] }
        if end["landed"] as? Int == 0 {
            if (end["blocked"] as? Int ?? 0) > 0 { nothingDispatched() }
            throw BrowserAgentFailure("按键没有落到目标控件上")
        }
        return ["ok": true]
    }
}
#endif
