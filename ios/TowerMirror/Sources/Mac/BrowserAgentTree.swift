import Foundation

/// 把内核给的无障碍树整理成会话 AI 能用的条目；网页组件（含封闭的）内部也在树里。
/// 只做纯转换：敏感判断和回读在页面脚本里做，这里的值未经判断不得外传。
struct BrowserAgentTree {
    enum Kind { case field, control, text }

    struct Item {
        let node: Int
        let kind: Kind
        let role: String
        var name: String
        var value: String
        var states: [String: Any]
        /// 声明了会弹出列表或菜单。
        var popup = false
        fileprivate let parent: String
    }

    private(set) var items: [Item] = []
    private(set) var frames = 0

    private static let fields: Set = ["textbox", "searchbox", "spinbutton", "combobox", "slider"]
    /// 日期类控件内部是年、月、日几格，整个当一个输入框给出。
    private static let dates = ["Date": "date", "DateTime": "datetime", "InputTime": "time", "ColorWell": "color"]
    private static let controls: Set = ["button", "link", "checkbox", "radio", "switch", "option", "menuitem",
                                        "menuitemcheckbox", "menuitemradio", "tab", "treeitem", "DisclosureTriangle"]
    static let choices: Set = ["option", "menuitem", "menuitemcheckbox", "menuitemradio", "treeitem"]
    private static let flags = ["disabled", "readonly", "required", "checked", "selected", "expanded", "focused"]

    init(_ raw: [[String: Any]]) {
        var nodes: [String: [String: Any]] = [:]
        for node in raw { if let id = node["nodeId"] as? String { nodes[id] = node } }
        guard let root = raw.first(where: { $0["parentId"] == nil }) ?? raw.first,
              let start = root["nodeId"] as? String else { return }
        // 显式栈：深层嵌套的页面会让递归爆栈。quiet 表示外层控件已带名称，内部文字不再单列。
        var stack = [(id: start, quiet: false)]
        var seen = Set<String>()
        while let (id, quiet) = stack.popLast() {
            guard seen.insert(id).inserted, let node = nodes[id] else { continue }
            guard let inner = visit(node, id: id, quiet: quiet) else { continue }
            for child in (node["childIds"] as? [String] ?? []).reversed() { stack.append((child, inner)) }
        }
        dropRepeatedLabels()
    }

    /// 返回 nil 表示不再往下走；否则返回子节点的 quiet。
    private mutating func visit(_ node: [String: Any], id: String, quiet: Bool) -> Bool? {
        let role = Self.text(node["role"])
        // 原生下拉的弹层没有画面，选项随下拉框一起给出。
        if role == "MenuListPopup" { return nil }
        if role == "Iframe" || role == "IframePresentational" { frames += 1; return nil }
        guard node["ignored"] as? Bool != true, let backend = node["backendDOMNodeId"] as? Int else { return quiet }
        // 这里不截短：先遮掉敏感值再截，否则恰好被截断的验证码认不出来。
        let name = Self.clean(Self.text(node["name"]))
        func add(_ kind: Kind, _ role: String, _ name: String) {
            items.append(Item(node: backend, kind: kind, role: role, name: name,
                              value: kind == .field ? Self.text(node["value"]) : "",
                              states: Self.states(node), popup: Self.popup(node), parent: node["parentId"] as? String ?? ""))
        }
        if let date = Self.dates[role] { add(.field, date, name); return nil }
        if Self.fields.contains(role) {
            add(.field, role, name)
            // 输入框内部的文字就是它的值，可能是验证码，绝不能当普通文字读出去。
            return role == "combobox" ? true : nil
        }
        if Self.controls.contains(role) {
            if !name.isEmpty || role == "button" { add(.control, role == "DisclosureTriangle" ? "button" : role, name) }
            return true
        }
        // 没标角色的可编辑区（富文本、自绘验证码框）也是输入框，里面的文字是它的值。
        if (node["properties"] as? [[String: Any]] ?? []).contains(where: { $0["name"] as? String == "editable" }) {
            if role != "StaticText", !quiet { add(.field, "textbox", name) }
            return nil
        }
        guard role == "StaticText" else { return quiet }
        // 只有标点的碎片读了没用，白占篇幅。
        if quiet || !name.contains(where: { $0.isLetter || $0.isNumber || $0.isSymbol }) { return nil }
        if let last = items.last, last.kind == .text, last.parent == node["parentId"] as? String ?? "" {
            items[items.count - 1].name = last.name + " " + name
        } else { add(.text, "text", name) }
        return nil
    }

    /// 标签文字紧挨着同名控件时只留控件，省得一项读两遍。选项除外：它可能是读屏用的副本，看得见的正是旁边这段文字。
    private mutating func dropRepeatedLabels() {
        let all = items
        items = all.enumerated().filter { index, item in
            guard item.kind == .text else { return true }
            return ![index - 1, index + 1].contains { near in
                all.indices.contains(near) && all[near].kind != .text && !Self.choices.contains(all[near].role)
                    && all[near].name.contains(item.name)
            }
        }.map(\.element)
    }

    private static func states(_ node: [String: Any]) -> [String: Any] {
        var result: [String: Any] = [:]
        for property in node["properties"] as? [[String: Any]] ?? [] {
            guard let name = property["name"] as? String, let value = (property["value"] as? [String: Any])?["value"] else { continue }
            if flags.contains(name) {
                // checked 是三态字符串，其余是布尔；展开与勾选的「否」也有意义，其他为否时省略。
                let on = (value as? Bool) ?? (value as? String).map { $0 == "true" } ?? false
                if value as? String == "mixed" { result[name] = "mixed" }
                else if on || name == "checked" || name == "expanded" { result[name] = on }
            } else if name == "invalid", let text = value as? String, text != "false" { result[name] = true }
        }
        return result
    }

    private static func popup(_ node: [String: Any]) -> Bool {
        (node["properties"] as? [[String: Any]] ?? []).contains {
            let value = ($0["value"] as? [String: Any])?["value"]
            return $0["name"] as? String == "expanded" || ($0["name"] as? String == "hasPopup" && !["false", ""].contains(value as? String ?? "false"))
        }
    }

    /// 从全页快照里找封闭组件：主文档里的输入类控件逐个给出；
    /// 封闭组件里的框架、以及内部另有封闭输入框的框架，没法逐项检查，整个给出。
    static func enclosed(_ shot: [String: Any]) -> (inputs: [Int], frames: [Int])? {
        guard let documents = shot["documents"] as? [[String: Any]], let strings = shot["strings"] as? [String], !documents.isEmpty else { return nil }
        func sparse(_ nodes: [String: Any], _ key: String) -> [(Int, Int)] {
            let pair = nodes[key] as? [String: Any]
            return Array(zip(pair?["index"] as? [Int] ?? [], pair?["value"] as? [Int] ?? []))
        }
        func word(_ index: Int) -> String { strings.indices.contains(index) ? strings[index].lowercased() : "" }
        var inputs: [Int] = [], frames = Set<Int>(), owner: [Int: (document: Int, node: Int)] = [:], opaque = Set<Int>()
        for (number, document) in documents.enumerated() {
            guard let nodes = document["nodes"] as? [String: Any], let ids = nodes["backendNodeId"] as? [Int],
                  let names = nodes["nodeName"] as? [Int], names.count == ids.count else { return nil }
            let attributes = nodes["attributes"] as? [[Int]] ?? []
            for (node, child) in sparse(nodes, "contentDocumentIndex") where ids.indices.contains(node) { owner[child] = (number, ids[node]) }
            // 只要外面有一层是封闭的，里面再套开放组件脚本也走不到；父节点总排在子节点前面。
            let kinds = Dictionary(sparse(nodes, "shadowRootType").map { ($0, word($1)) }) { $1 }
            let parents = nodes["parentIndex"] as? [Int] ?? []
            var shut = [Bool](repeating: false, count: ids.count)
            for node in ids.indices {
                let parent = parents.indices.contains(node) ? parents[node] : -1
                shut[node] = kinds[node] == "closed" || (shut.indices.contains(parent) && shut[parent])
                guard shut[node], kinds[node] != "user-agent" else { continue }
                let tag = word(names[node]), keys = attributes.indices.contains(node) ? stride(from: 0, to: attributes[node].count, by: 2).map { word(attributes[node][$0]) } : []
                let frame = ["iframe", "frame", "object", "embed"].contains(tag)
                guard frame || ["input", "textarea", "select"].contains(tag) || keys.contains("contenteditable") || keys.contains("role") else { continue }
                if number > 0 { opaque.insert(number) } else if frame { frames.insert(ids[node]) } else { inputs.append(ids[node]) }
            }
        }
        // 嵌套的框架一路找到主文档里最外层的那个。
        for start in opaque {
            var at = start, steps = 0
            while let up = owner[at], steps < 50 {
                if up.document == 0 { frames.insert(up.node); break }
                (at, steps) = (up.document, steps + 1)
            }
        }
        return (inputs, frames.sorted())
    }

    /// 遮掉与敏感字段相同的内容；只有三位的（银行卡安全码）要整段相同才遮，免得误伤别的数字。
    static func hide(_ text: String, _ secrets: Set<String>) -> String {
        secrets.sorted { $0.count > $1.count }.reduce(text) { text, secret in
            guard secret.count == 3 else { return secret.count > 3 ? text.replacingOccurrences(of: secret, with: "…") : text }
            let whole = "(?<![0-9A-Za-z])\(NSRegularExpression.escapedPattern(for: secret))(?![0-9A-Za-z])"
            return text.replacingOccurrences(of: whole, with: "…", options: .regularExpression)
        }
    }

    private static func text(_ value: Any?) -> String {
        guard let value = (value as? [String: Any])?["value"] else { return "" }
        return value as? String ?? (value as? NSNumber)?.stringValue ?? ""
    }

    static func clean(_ text: String, _ limit: Int = .max) -> String {
        String(text.split(whereSeparator: \.isWhitespace).joined(separator: " ").prefix(limit))
    }

    /// 选项选中了没有：框里要新出现它。每份内容第一项是框里的值，后面是框边上的一块块文字。
    /// 打开前就有的、自己打的搜索词、「某某暂不可选」这类提示都不算，证明不了就当没选中。
    static func took(_ option: String, was: [String], prior: [String], now: [String]) -> Bool {
        let key = clean(option, 200).lowercased()
        let (was, prior, now) = (was.map { clean($0).lowercased() }, prior.map { clean($0).lowercased() }, now.map { clean($0).lowercased() })
        guard !key.isEmpty, let value = now.first, let first = was.first, let last = prior.first else { return false }
        if !value.isEmpty, value != first, value != last {
            // 有的框只显示选项的一部分，有的会补上代码。
            if value == key || key.contains(value) || (value.contains(key) && !first.contains(key) && !last.contains(key)) { return true }
        }
        // 新出现的文字合起来正好是它（或它的开头，有的框不显示代码）才算。
        let old = Set(was.dropFirst()).union(prior.dropFirst())
        let fresh = now.dropFirst().filter { !old.contains($0) }.joined().filter { !$0.isWhitespace }, whole = key.filter { !$0.isWhitespace }
        return fresh == whole || (fresh.count > 1 && whole.hasPrefix(fresh))
    }

    /// 打全名搜不到时依次换打的短词：括号之前、逗号之前、第一个词。
    static func shorter(_ wanted: String) -> [String] {
        let full = clean(wanted, 200)
        var words: [String] = []
        for marks in ["(（", ",，", " (（,，"] {
            guard let cut = full.firstIndex(where: { marks.contains($0) }) else { continue }
            let word = full[..<cut].trimmingCharacters(in: .whitespaces)
            if word.count >= 2, !words.contains(word) { words.append(word) }
        }
        return words
    }

    /// 在候选里找唯一匹配：先全等，再开头，再包含；同级有多个就不猜。
    static func match(_ wanted: String, in names: [String]) -> Int? {
        let key = clean(wanted, 200).lowercased()
        let pool = names.map { clean($0, 200).lowercased() }
        for test in [{ $0 == key }, { $0.hasPrefix(key) }, { $0.contains(key) }] as [(String) -> Bool] {
            let hits = pool.indices.filter { test(pool[$0]) }
            if hits.count == 1 { return hits[0] }
            if hits.count > 1 { return nil }
        }
        return nil
    }
}
