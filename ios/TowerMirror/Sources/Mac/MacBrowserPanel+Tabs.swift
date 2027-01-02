import AppKit
import WebKit

extension MacBrowserPanel {
    @discardableResult
    func newTab(url: URL? = nil, select: Bool = true, configuration: WKWebViewConfiguration? = nil) -> WKWebView {
        newTab(in: currentGroup, url: url, select: select, configuration: configuration)
    }

    @discardableResult
    func newTab(in group: MacBrowserRuntimeGroup, url: URL? = nil, select: Bool = true,
                configuration: WKWebViewConfiguration? = nil) -> WKWebView {
        group.pendingPaneMigration = false
        if select, isCurrent(group) { revokePendingLoginIntents() }
        let id = group.state.add(url: url, select: select)
        let tab = group.state.tabs.first { $0.id == id }!
        let runtime = ensureRuntime(tab, in: group, explicitlyOpened: true, configuration: configuration)!
        rememberGroup(group)
        if isCurrent(group) {
            if select { installCurrentTab() } else { updateNavigation() }
        }
        return runtime.webView
    }

    func selectTab(_ id: UUID) {
        let group = currentGroup
        guard group.state.tabs.contains(where: { $0.id == id }) else { return }
        guard group.state.selectedID != id else {
            _ = ensureRuntime(group.state.current, in: group)
            if isPanelVisible { resumeSelectedTab() }
            return
        }
        revokePendingLoginIntents()
        group.state.select(id)
        rememberGroup(group)
        _ = ensureRuntime(group.state.current, in: group)
        installCurrentTab()
    }

    func selectTab(index: Int) {
        guard currentGroup.state.tabs.indices.contains(index) else { return }
        selectTab(currentGroup.state.tabs[index].id)
    }

    func cycleTab(_ offset: Int) {
        revokePendingLoginIntents()
        currentGroup.state.cycle(offset)
        rememberGroup(currentGroup)
        _ = ensureRuntime(currentGroup.state.current, in: currentGroup)
        installCurrentTab()
    }

    func closeCurrentTab() { closeTab(currentTabID) }

    func closeTab(_ id: UUID) { closeTab(id, in: currentGroup) }

    func closeTab(_ id: UUID, in group: MacBrowserRuntimeGroup) {
        let shown = isCurrent(group)
        let wasSelected = group.state.selectedID == id
        guard group.state.tabs.contains(where: { $0.id == id }) else { return }
        let runtime = group.tabs[id]
        group.pendingPaneMigration = false
        let responder = viewIfLoaded?.window?.firstResponder
        let hadFocus = (responder as? NSView)?.isDescendant(of: view) == true
            || (responder != nil && responder === controls.address.currentEditor())
        group.state.close(id)
        if wasSelected, shown { _ = ensureRuntime(group.state.current, in: group) }
        group.tabs.removeValue(forKey: id)
        runtime?.close()
        rememberGroup(group)
        guard shown else { return }
        if wasSelected { installCurrentTab() } else { updateNavigation() }
        if wasSelected && hadFocus { view.window?.makeFirstResponder(webView) }
    }

    func persistCurrentTab() {
        currentGroup.pendingPaneMigration = false
        record(currentRuntime, in: currentGroup)
        updateNavigation()
    }

    func cancelLogins(in company: String?) {
        groups[groupKey(company, pane: pane)]?.tabs.values.forEach { $0.revokeLoginIntent(cancelAll: true) }
    }

    func cancelCompanyLogins() { cancelLogins(in: tenants.currentCompany) }
}

#if TOWER_CHROMIUM
extension MacBrowserPanel {
    /// 网页要开新窗口：给它一个空标签，内核把真正的新窗口建在里面。用户点开的直接切过去，和 Chrome 一样；
    /// 会话 AI 正在操作时弹的、按着 Command 点的、网页自己弹的留在后台。
    func hostPopup(from opener: UUID, in group: MacBrowserRuntimeGroup, background: Bool) -> TowerChromiumView? {
        guard let source = group.tabs[opener]?.page as? ChromiumPage else { return nil }
        let front = !background && isCurrent(group) && group.state.selectedID == opener && !agentControl.isActing(group)
        newTab(in: group, select: false)
        guard let id = group.state.tabs.last?.id, let runtime = group.tabs[id], let page = runtime.page as? ChromiumPage else { return nil }
        runtime.opener = opener
        runtime.agentHost.setFrameSize(source.view.bounds.size)
        page.beginPopup(from: source)
        if front { selectTab(id) }
        return page.view
    }

    /// 网页自己关掉了窗口：收掉这个标签；正停在上面就回到打开它的那一页。
    func closeFromPage(_ id: UUID, in group: MacBrowserRuntimeGroup) {
        agentControl.closing(id, in: group)
        if group.state.selectedID == id, let opener = group.tabs[id]?.opener, group.state.tabs.contains(where: { $0.id == opener }) {
            if isCurrent(group) { selectTab(opener) } else { group.state.select(opener) }
        }
        closeTab(id, in: group)
    }
}
#endif
