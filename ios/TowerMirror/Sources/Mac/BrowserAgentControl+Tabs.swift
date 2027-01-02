#if TOWER_CHROMIUM
import Foundation

@MainActor extension BrowserAgentControl {
    /// 标签和公司登录空间的查看与切换；都只动本会话自己的分组。
    func manage(_ request: BrowserAgentRequest, _ session: BrowserAgentSession, _ panel: MacBrowserPanel) async -> [String: Any] {
        guard !session.busy else { return ["ok": false, "error": "已有操作正在进行"] }
        let pane = request.pane
        let group = ready(pane, panel).0
        switch request.action {
        case "tabs":
            return annotate(["ok": true, "tabs": await tabs(group)], group, panel)
        case "tab":
            guard let number = Int(request.text), group.state.tabs.indices.contains(number - 1) else {
                return ["ok": false, "error": "没有第 \(request.text) 个标签", "tabs": await tabs(group)]
            }
            let id = group.state.tabs[number - 1].id
            if panel.isCurrent(group) { panel.selectTab(id) } else {
                group.state.select(id)
                panel.rememberGroup(group)
                _ = mount(group, panel)
            }
            return annotate(["ok": true, "tabs": await tabs(group)], group, panel)
        default:
            // 拉清单要等几秒，期间用户可能收回控制或自己换了公司，等完再核对一遍才切。
            let stamp = session.generation
            await loadCompanies(panel)
            do {
                guard try await confirm(pane, session, stamp) else { throw BrowserAgentFailure(refusal(pane)) }
                guard selections[pane] === group else { throw BrowserAgentFailure("网页刚被切换") }
            } catch { return ["ok": false, "error": "\((error as? BrowserAgentFailure)?.reason ?? "操作已取消")，没有切换公司"] }
            return await company(request.text, pane, group, panel)
        }
    }

    /// 当前标签的标题要先确认不含页面里的敏感值；没接管或还在加载时确认不了，就不给，读取页面时会有。
    private func tabs(_ group: MacBrowserRuntimeGroup) async -> [[String: Any]] {
        let session = group.pane.flatMap { sessions[$0] }
        var clear = false
        if let driver = session?.driver, group.tabs[group.state.selectedID]?.page.isLoading == false { clear = (try? await driver.learn()) != nil }
        let filled = filled(group.company)
        return group.state.tabs.enumerated().map { index, tab in
            let title = session?.hide(tab.title, filled: filled) ?? filled.hide(tab.title)
            var row: [String: Any] = ["index": index + 1, "title": title, "url": BrowserAgentNavigation.display(tab.url, filled: filled)]
            if tab.id == group.state.selectedID {
                row["current"] = true
                if !clear { row["title"] = nil }
            }
            return row
        }
    }

    private func company(_ name: String, _ pane: String, _ group: MacBrowserRuntimeGroup, _ panel: MacBrowserPanel) async -> [String: Any] {
        let names = panel.companyChoices.map(\.company)
        guard !name.isEmpty else { return annotate(["ok": true, "companies": names], group, panel) }
        // 只认全名：公司名相近时猜错会登进别家客户的账号。
        guard names.contains(name) else {
            return annotate(["ok": false, "error": "清单里没有「\(name)」，请写全名", "companies": names], group, panel)
        }
        if panel.pane == pane { panel.switchCompany(name) } else {
            panel.tenants.remember(company: name, forPane: pane)
        }
        // 选中的恰好就是默认空间时上面不会触发切换，这里补记一次，之后不再提示未选。
        panel.tenants.remember(company: name, forPane: pane)
        let next = panel.group(for: name, pane: pane)
        _ = mount(next, panel)
        return annotate(["ok": true, "url": BrowserAgentNavigation.display(next.state.current.url, filled: filled(next.company)), "tabs": await tabs(next)], next, panel)
    }

    /// 浏览器面板还没打开过时清单是空的，现拉一次；不弹账号文件选择框。
    private func loadCompanies(_ panel: MacBrowserPanel) async {
        guard panel.tenants.tenants.isEmpty else { return }
        if panel.mirrorBase == nil { panel.mirrorBase = base() }
        guard panel.mirrorBase != nil else { return }
        panel.refreshSites(force: true)
        let end = ContinuousClock.now.advanced(by: .seconds(4))
        while panel.sitesTask != nil, ContinuousClock.now < end { try? await Task.sleep(for: .milliseconds(50)) }
    }
}
#endif
