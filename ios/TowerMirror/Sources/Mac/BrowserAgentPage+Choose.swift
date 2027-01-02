#if TOWER_CHROMIUM
import Foundation

extension BrowserAgentPage {
    /// 选下拉：原生下拉直接选；自绘和联想下拉先展开，必要时输入文字，再点唯一匹配的选项。
    func choose(_ target: Ref, _ wanted: String) async throws -> [String: Any] {
        if target.sensitive { throw BrowserAgentFailure("密码、验证码类字段只能由用户自己填写") }
        // 整个动作只有 22 秒，超了就只剩一句没有响应；留几秒把候选和试过的词交回去。
        let end = ContinuousClock.now.advanced(by: .seconds(17))
        let known = try await call(target.node, BrowserAgentScript.options)
        if known is String { throw BrowserAgentFailure("它现在是密码、银行卡类字段，只能由用户自己选") }
        if let list = known as? [String: Any], let names = list["names"] as? [String], let values = list["values"] as? [String], names.count == values.count {
            guard let index = BrowserAgentTree.match(wanted, in: names) ?? BrowserAgentTree.match(wanted, in: values) else { return refuse(wanted, names) }
            var result = try await fill(target, values[index])
            if result["ok"] as? Bool == true { result["selected"] = clip(names[index], 200) }
            return result
        }
        if let options = known as? [String] {
            guard let index = BrowserAgentTree.match(wanted, in: options) else { return refuse(wanted, options) }
            _ = try await aim(target, press: false, status: "正在选择")
            willDispatch("选择结果未确认")
            let value = try await call(target.node, BrowserAgentScript.choose, [index, options[index]]) as? [String: Any]
            guard value?["ok"] as? Bool == true else {
                let error = value?["error"] as? String ?? "该选项选不了"
                if value?["done"] == nil { nothingDispatched() }
                if let now = value?["value"] as? String { return ["ok": false, "error": error, "value": clip(now, 500)] }
                throw BrowserAgentFailure(error)
            }
            try await feedback.confirm("已选择")
            return ["ok": true, "selected": clip(options[index], 200), "value": clip(value?["value"] as? String ?? "", 500)]
        }
        // 点开后没反应时会再点一次，普通按钮经不起重复点。
        guard target.kind != .control || target.popup else { throw BrowserAgentFailure("它不像下拉框，请先 click，再读取出现的选项") }
        let was = try await showing(target, first: true)
        let shown = try await visible()
        // 上次没选成时下拉还开着，再点会把它关掉；确认是它自己的列表里的选项，就直接点。
        var open = try await own(shown.filter { $0.role == "option" }, of: target, strict: true)
        // 列表可能还在一个一个往外冒：不是全等的，隔一会儿再看，还是只有它才点。
        if let index = BrowserAgentTree.match(wanted, in: open.map(\.name)), open[index].name.lowercased() != BrowserAgentTree.clean(wanted, 200).lowercased() {
            try await pause(Self.settling)
            open = try await own(visible().filter { $0.role == "option" }, of: target, strict: true)
        }
        if let index = BrowserAgentTree.match(wanted, in: open.map(\.name)),
           try await call(target.node, BrowserAgentScript.focused) as? Bool == true { return try await pick([open[index]], for: target, was: was) }
        // 只读的下拉框打不了字，只能展开后选。
        let typing = target.kind == .field && !target.readonly
        _ = try await click(target, status: "正在选择")
        var (hit, seen) = try await find(wanted, for: target, besides: shown, seconds: typing ? 0.6 : 1.5)
        // 展开后没有现成的选项：联想框要先输入才会出候选。
        var exact = false, shortened: [String] = []
        if hit == nil, typing {
            do {
                if try await replace(target, with: wanted)["ok"] as? Bool == true {
                    (hit, seen) = try await find(wanted, for: target, besides: shown, seconds: 5)
                }
                // 打的字和选项一字不差时，选上了也看不出变化：删掉最后一个字再选同一项，由页面补全才算数。
                exact = hit?.first?.name.lowercased() == BrowserAgentTree.clean(wanted, 200).lowercased()
                if exact, wanted.count > 3,
                   try await replace(target, with: String(wanted.dropLast()))["ok"] as? Bool == true {
                    let (same, _) = try await find(wanted, for: target, besides: shown, seconds: 3, exact: true)
                    hit = same
                    // 搜不到就重新打全；已经知道有全等的，相近的一律不认。
                    if hit == nil, try await replace(target, with: wanted)["ok"] as? Bool == true {
                        (hit, seen) = try await find(wanted, for: target, besides: shown, seconds: 5, exact: true)
                    }
                }
                if hit == nil, !exact { (hit, seen, shortened) = try await retype(wanted, for: target, besides: shown, seen: seen, until: end) }
            } catch let failure as BrowserAgentFailure { guard failure.soft, !strayed else { throw failure } }
        }
        // 始终什么都没出现，可能是下拉原本开着、第一下把它关了，再点一次。
        if hit == nil, seen.isEmpty, target.kind == .field || target.popup {
            let closed = try await visible()
            _ = try await click(target, status: "正在选择")
            (hit, seen) = try await find(wanted, for: target, besides: closed, seconds: typing ? 1.5 : 4, exact: exact)
        }
        guard let options = hit else {
            var result = refuse(wanted, seen)
            if !shortened.isEmpty, let error = result["error"] as? String {
                result["error"] = "\(error)（打全名没搜到，也换短词\(shortened.map { "「\($0)」" }.joined())搜过）"
            }
            if typing, let now = try? await showing(target) {
                result["value"] = display(now)
                result["note"] = "框里现在是 value 里的内容，不对就 clear 或重选"
            }
            return result
        }
        return try await pick(options, for: target, was: was)
    }

    /// 打全名没结果时换短词再搜，认选项仍按全名。返回的候选取第一个搜出东西的短词的。
    private func retype(_ wanted: String, for target: Ref, besides shown: [BrowserAgentTree.Item],
                        seen: [String], until end: ContinuousClock.Instant) async throws -> ([BrowserAgentTree.Item]?, [String], [String]) {
        let key = BrowserAgentTree.clean(wanted, 200).lowercased()
        func alike(_ names: [String], _ part: String) -> Bool { names.contains { $0.lowercased().contains(part) } }
        // 全名已经搜出好几个相近的：是挑不出，不是搜不到。
        guard !alike(seen, key) else { return (nil, seen, []) }
        var best = seen, found = false, tried: [String] = []
        for word in BrowserAgentTree.shorter(wanted) {
            // 打字加等候选要三秒多，剩下的不够一轮就不试了。
            guard end - .now > .seconds(3.5) else { break }
            guard try await replace(target, with: word)["ok"] as? Bool == true else { continue }
            tried.append(word)
            let (hit, names) = try await find(wanted, for: target, besides: shown, seconds: 3)
            if let hit { return (hit, names, tried) }
            if !found, alike(names, word.lowercased()) { (best, found) = (names, true) }
            if alike(names, key) { break }
        }
        return (nil, best, tried)
    }

    /// 有些组件库给读屏用的选项是看不见的副本，点不到就换成同名的可见文字。
    private func pick(_ options: [BrowserAgentTree.Item], for target: Ref, was: [String]) async throws -> [String: Any] {
        var refusal = BrowserAgentFailure("选项点不到")
        for option in options {
            // 滚动加载的列表会拿同一个节点换内容：记下指纹后再看一眼名称，之后每一步都核对指纹。
            guard let verdict = try await survey([option])[option.node], let print = verdict["print"] as? String,
                  try await visible().contains(where: { $0.node == option.node && $0.name == option.name }) else {
                refusal = BrowserAgentFailure("选项刚变了，请重试"); continue
            }
            let picked = Ref(node: option.node, kind: option.kind, role: option.role, name: option.name, print: print)
            let plan: Plan
            do { plan = try await aim(picked, status: "正在选择") }
            catch let failure as BrowserAgentFailure { if strayed { throw failure }; refusal = failure; continue }
            let prior = try await showing(target)
            let whole = try await press(picked.node, plan)
            try await feedback.confirm("已选择")
            try await pause(150)
            var result: [String: Any] = ["ok": true]
            let now = (try? await showing(target)) ?? []
            if target.kind != .text { result["value"] = display(now) }
            // 点到选项不等于选中：框里新出现了它，才说选中。
            if BrowserAgentTree.took(option.name, was: was, prior: prior, now: now) {
                result["selected"] = option.name
                // 多选框选中后还留着搜索词，值要给选中的那些。
                if target.kind != .text, now.first == prior.first, now.count > 1 { result["value"] = display([""] + now.dropFirst()) }
                return result
            }
            result["clicked"] = option.name
            result["note"] = whole ? "已点选项，但框里没有因此变成它，请读取核对" : "按下后选项就消失了，没有收到完整的点击，请读取核对"
            return result
        }
        throw refusal
    }

    /// 第一项是框里的值，后面是外壳上的一段段文字；敏感字段不给。
    private func showing(_ target: Ref, first: Bool = false) async throws -> [String] {
        try await call(target.node, BrowserAgentScript.showing, [first]) as? [String] ?? []
    }

    private func display(_ parts: [String]) -> String {
        let value = parts.first ?? ""
        return clip(BrowserAgentTree.clean(value.isEmpty ? parts.joined(separator: " ") : value), 500)
    }

    private func refuse(_ wanted: String, _ options: [String]) -> [String: Any] {
        var result: [String: Any] = ["ok": false, "error": options.isEmpty ? "没有出现可选项" : "没有唯一匹配「\(wanted)」的选项，没有选"]
        if !options.isEmpty { result["options"] = options.prefix(40).map { clip($0, 200) } }
        return result
    }

    /// 只留这个下拉框自己列表里的选项；strict 时没声明归属的也不要。
    private func own(_ options: [BrowserAgentTree.Item], of target: Ref, strict: Bool = false) async throws -> [BrowserAgentTree.Item] {
        guard !options.isEmpty else { return [] }
        let links = try await relate(target.node, BrowserAgentScript.linked, options.map(\.node))
        return zip(options, links).filter { _, link in
            if let mine = link as? Bool { return mine }
            return !strict
        }.map(\.0)
    }

    /// 候选冒出来后要停留多久没有别的对得上，才算挑准了。毫秒。
    private static let settling = 500

    /// 候选还在加载时可能一闪而过，也可能一个一个冒出来：除非全等，否则要过一会儿还是只有它对得上才算数。
    private func find(_ wanted: String, for target: Ref, besides shown: [BrowserAgentTree.Item],
                      seconds: Double, exact: Bool = false) async throws -> ([BrowserAgentTree.Item]?, [String]) {
        let before = Set(shown.map(\.node))
        let end = ContinuousClock.now.advanced(by: .seconds(seconds))
        let key = BrowserAgentTree.clean(wanted, 200).lowercased()
        var names: [String] = [], steady = 0, changed = ContinuousClock.now
        var last: (node: Int, since: ContinuousClock.Instant)?
        repeat {
            try await pause(120)
            // 停留多久按看页面那一刻算：电脑忙时，看完到这里判断可能又过了好一会儿。
            let looked = ContinuousClock.now
            let fresh: [BrowserAgentTree.Item], listed: [BrowserAgentTree.Item]
            do {
                let items = try await visible()
                fresh = items.filter { !before.contains($0.node) }
                // 展开后新出现的选项都认；原本就在页面上的，只有声明属于这个下拉框才算。
                // 两边要合起来看，不然会漏掉先冒出来的；同名的（常用项和搜索结果重复）认新的那个。
                let new = try await own(fresh.filter { BrowserAgentTree.choices.contains($0.role) }, of: target)
                let old = try await own(items.filter { $0.role == "option" && before.contains($0.node) }, of: target, strict: true)
                listed = old.filter { item in !new.contains { $0.name == item.name } } + new
            } catch let failure as BrowserAgentFailure { if strayed { throw failure }; continue }
            // 自绘列表没标角色时认新出现的文字；读屏用的选项不全时，认同一弹层里全等且唯一的那段文字。
            let texts = fresh.filter { $0.kind == .text && (listed.isEmpty || $0.name.lowercased() == key) }
            var pool = listed
            var twins: [BrowserAgentTree.Item] = []
            do {
                twins = try await own(Array(texts.prefix(200)), of: target)
                if listed.isEmpty { pool = twins }
                else if twins.count == 1, !listed.contains(where: { $0.name.lowercased() == key }) { pool = twins }
            } catch let failure as BrowserAgentFailure { if strayed { throw failure }; continue }
            steady = names == pool.map(\.name) ? steady + 1 : 0
            if steady == 0 { changed = .now }
            names = pool.map(\.name)
            // 只认全等时，列表可能还是上一次搜索的，等它稳定下来。
            let same = names.indices.filter { names[$0].lowercased() == key }
            guard let index = exact ? (same.count == 1 && steady > 0 && .now - changed > .milliseconds(450) ? same[0] : nil) : BrowserAgentTree.match(wanted, in: names) else {
                last = nil
                // 列表已经稳定、却有好几项都像：再等也不会变唯一，直接把候选交回去。
                if !exact, steady >= 5, names.contains(where: { $0.lowercased().contains(key) }) { return (nil, names) }
                continue
            }
            if last?.node != pool[index].node { last = (pool[index].node, .now) }
            if names[index].lowercased() == key || last.map({ looked - $0.since > .milliseconds(Self.settling) }) == true {
                return ([pool[index]] + twins.filter { $0.name == names[index] && $0.node != pool[index].node }, names)
            }
            // 到点时刚看到对得上的，多等一会儿看还有没有别的。
        } while ContinuousClock.now < (last == nil ? end : end.advanced(by: .milliseconds(Self.settling + 150)))
        return (nil, names)
    }
}
#endif
