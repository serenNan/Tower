import WebKit

extension MacBrowserPanel {
    func activateCompany(_ company: String?) {
        let previous = tenants.currentCompany
        guard previous != company else { return }
        let time = now()
        groups[groupKey(previous, pane: pane)]?.lastUsedAt = time
        cancelLogins(in: previous)
        evictInactiveGroups(at: time)
        tenants.currentCompany = company
        if let pane { tenants.remember(company: company, forPane: pane) }
        currentGroup.lastUsedAt = time
        _ = currentRuntime
        installCurrentTab()
    }

    func evictInactiveGroups(at time: TimeInterval) {
        for group in groups.values where BrowserTabLifecycle.shouldEvict(
            lastUsedAt: group.lastUsedAt, now: time, isCurrent: isCurrent(group)
        ) { releaseWebViews(of: group) }
    }

    /// 只保留最近用过的几个会话的网页现场；更早的会话只留 URL，切回时重新加载。
    func evictInactivePanes() {
        let live = Set(groups.values.filter { $0.pane != nil && !$0.tabs.isEmpty }.compactMap(\.pane))
        let keep = Set(paneOrder.prefix(BrowserTabLifecycle.maxLivePanes))
        for group in groups.values {
            guard let groupPane = group.pane, live.contains(groupPane), groupPane != pane, !keep.contains(groupPane),
                  !group.tabs.values.contains(where: { isLoadingProbe($0.page) }) else { continue }  // 加载中的下次切换再驱逐
            releaseWebViews(of: group)
        }
    }

    private func releaseWebViews(of group: MacBrowserRuntimeGroup) {
        #if TOWER_CHROMIUM
        if agentControl.isActive(group) { return }
        agentControl.invalidate(group)
        #endif
        let live = Array(group.tabs.values)
        var changed = false
        for runtime in live { changed = record(runtime, in: group, persist: false) || changed }
        if changed { rememberGroup(group) }
        // 先移出索引，取消/停止触发的排队回调便无法重新挂回隐藏页。
        group.tabs.removeAll()
        live.forEach { $0.close() }
    }

    /// 会话已不存在时清掉它的分组（内存 + 持久化 + 公司记录）；当前会话永不清。
    /// 拿不到活会话（nil）或为空都视为可疑，不清任何东西。
    func prunePanes(keeping alive: Set<String>?) {
        guard let alive, !alive.isEmpty else { return }
        let gone = { (name: String) in !alive.contains(name) && name != self.pane }
        #if TOWER_CHROMIUM
        agentControl.prune(keeping: alive)
        store.forgetAgents(where: gone)
        #endif
        for (key, group) in groups where group.pane.map(gone) == true {
            group.tabs.values.forEach { $0.close() }
            group.tabs.removeAll()
            groups.removeValue(forKey: key)
        }
        paneOrder.removeAll(where: gone)
        for stale in tabStore.panes() where gone(stale) {
            tabStore.removePane(stale)
            tenants.forgetPane(stale)
        }
    }

    /// 调用者确认正在显示选中页；不创建未加载的标签，也不遍历后台标签。
    @discardableResult
    func resumeSelectedTab() -> Bool {
        guard let group = groups[currentGroupKey], let runtime = group.tabs[group.state.selectedID],
              runtime.needsReload else { return false }
        runtime.needsReload = false
        runtime.webView.reload()
        return true
    }
}
