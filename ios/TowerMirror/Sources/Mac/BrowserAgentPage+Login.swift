#if TOWER_CHROMIUM
import Foundation

/// 填登录页用的一份账号。只在 App 里流转，任何返回内容都不带它。
struct BrowserLogin {
    let user: String
    let password: String
    /// 8090 系统的登录页多一个公司框。
    var company = ""
    /// 同一家公司有几个账号时，说明用的是哪一个。
    var title = ""
    /// 开始打密码时记一次。
    var spend: () -> Void = {}
}

extension BrowserAgentPage {
    private static let slots = ["company": "公司", "user": "账号", "password": "密码"]

    /// 把存好的账号填进会话 AI 指的框。只说填了哪几项，点登录由会话 AI 自己来。
    func login(_ targets: [Ref]) async throws -> [String: Any] {
        var boxes: [(target: Ref, slot: String)] = []
        for target in targets {
            guard let slot = try await call(target.node, BrowserAgentScript.slot) as? String else {
                throw BrowserAgentFailure("login 要传登录页上的输入框：ref 传账号框，next_ref 传密码框")
            }
            boxes.append((target, slot))
        }
        guard Set(boxes.map(\.slot)).count == boxes.count else {
            throw BrowserAgentFailure("这两个框里没有密码框，没有填；密码框要是显示成明文，先点一下它或切回圆点，重新读取再试")
        }
        try await authorize()
        let saved = try account(boxes.contains { $0.slot == "password" })
        // 公司框的内容会话 AI 不一定知道，读到过就顺手填上。
        if !saved.company.isEmpty, !boxes.contains(where: { $0.slot == "company" }) {
            for entry in refs where entry.kind == .field {
                guard try await call(entry.node, BrowserAgentScript.slot) as? String == "company" else { continue }
                boxes.insert((entry, "company"), at: 0)
                break
            }
        }
        var done: [String] = []
        for (target, slot) in boxes {
            let label = Self.slots[slot]!, text = slot == "password" ? saved.password : slot == "company" ? saved.company : saved.user
            let before = done.isEmpty ? "" : "已填\(done.joined(separator: "、"))，"
            let grant: Grant = slot == "password" ? .password : .account
            var kept: String?
            typed = ""
            do {
                let plan = try await aim(target, typing: true, granted: grant, status: "正在填写\(label)")
                try await press(target.node, plan)
                // 一开始打字就算一次：打到一半网页自己提交、换了框，网站那边照样可能记一次失败。
                kept = try await replace(target, with: text, granted: grant, begin: { if grant == .password { saved.spend() } })["value"] as? String
                // 读回的内容就是账号密码本身，不往外带。有的网站会把账号变成大写，密码必须一字不差。
                guard kept == text || grant == .account && kept?.caseInsensitiveCompare(text) == .orderedSame else {
                    throw BrowserAgentFailure("页面没有原样接受")
                }
            } catch {
                // 框里剩下的半截密码也要遮；最后一个字可能没来得及进去。网页换上去的提示语不是密码，不算。
                if grant == .password {
                    [typed, String(typed.dropLast())].forEach(keep)
                    if let kept, BrowserAgentMask.remains(kept, of: text) { keep(kept) }
                }
                throw (error as? BrowserAgentFailure).map { BrowserAgentFailure("\(before)\(label)没有填好：\($0.reason)") } ?? error
            }
            done.append(label)
        }
        var result: [String: Any] = ["ok": true, "filled": done]
        if !saved.title.isEmpty { result["account"] = saved.title }
        return result
    }
}
#endif
