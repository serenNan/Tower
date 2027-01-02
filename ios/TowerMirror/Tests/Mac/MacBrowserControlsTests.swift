#if os(macOS)
import AppKit
import XCTest
@testable import TowerMac

@MainActor
final class MacBrowserControlsTests: XCTestCase {
    func testGlobeClosesThroughTheExistingCallback() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        XCTAssertNotNil(NSImage(systemSymbolName: "globe", accessibilityDescription: nil))
        XCTAssertNotNil(controls.close.image)
        XCTAssertEqual(controls.close.accessibilityLabel(), "收起浏览器")
        XCTAssertEqual(controls.close.toolTip, "收起浏览器")
        var calls = 0
        controls.onClose = { calls += 1 }
        controls.close.performClick(nil)
        XCTAssertEqual(calls, 1)
    }

    func testCompanyMenusSitesAndLongFailureKeepTheEmptyToolbarFittingWidth() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        let baseline = controls.fittingSize.width // 原 a41fd1d 的工具条及当前空状态均为 266 点。
        let tabs = manyTabs
        controls.showTabs(tabs, selectedID: tabs[0].id)
        XCTAssertLessThanOrEqual(controls.fittingSize.width, baseline)
        XCTAssertLessThanOrEqual(baseline, 400)
        controls.showTenants(tenants(includeSites: false), selected: company)
        controls.showAccounts(["账号1 · 这是一个很长的管理员角色名称", "账号2"], selected: 0)
        XCTAssertLessThanOrEqual(controls.fittingSize.width, baseline)
        controls.showTenants(tenants(includeSites: true), selected: company)
        XCTAssertLessThanOrEqual(controls.fittingSize.width, baseline)
        controls.showFavorites(favorites)
        XCTAssertLessThanOrEqual(controls.fittingSize.width, baseline)
        controls.showLoginFailure(failure)
        controls.showHistoryStatus("Chrome 历史：资料库 888888 / 888888，失败 888888，条目 888888888888888888888888888888888888")
        XCTAssertLessThanOrEqual(controls.fittingSize.width, baseline)
        controls.showLoginFailure(nil)
        controls.showTenants(tenants(includeSites: false), selected: company)
        XCTAssertLessThanOrEqual(controls.fittingSize.width, baseline)
    }

    func testFirstLayoutAt300KeepsContentInsideAndStillExpands() throws {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        let tabs = manyTabs
        controls.showTabs(tabs, selectedID: tabs[0].id)
        controls.showTenants(tenants(includeSites: true), selected: company)
        controls.showAccounts(["账号1 · 这是一个很长的管理员角色名称", "账号2"], selected: 0)
        controls.showFavorites(favorites)
        controls.showLoginFailure(failure)
        XCTAssertLessThanOrEqual(controls.fittingSize.width, MacBrowserControls(frame: .zero).fittingSize.width)
        let container = NSView(frame: NSRect(x: 0, y: 0, width: 300, height: 400))
        let width = container.widthAnchor.constraint(equalToConstant: 300)
        controls.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(controls)
        NSLayoutConstraint.activate([
            width, controls.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            controls.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            controls.topAnchor.constraint(equalTo: container.topAnchor),
        ])
        container.layoutSubtreeIfNeeded()
        XCTAssertEqual(controls.frame.width, 300, accuracy: 0.5)
        XCTAssertFalse(controls.hasAmbiguousLayout)
        let overflow = try XCTUnwrap(controls.bookmarks.overflow)
        XCTAssertEqual(overflow.accessibilityLabel(), "更多书签")
        XCTAssertGreaterThan(try XCTUnwrap(overflow.menu).items.count, 1)
        XCTAssertLessThanOrEqual(controls.bookmarks.frame.maxX, controls.detailsContent.bounds.width)
        let label = try XCTUnwrap(descendants(of: controls).compactMap { $0 as? NSTextField }.first { $0.stringValue == failure })
        XCTAssertGreaterThan(label.frame.height, 30, "放不下要折行，不能只剩半句")
        XCTAssertLessThan(label.frame.height, 50, "再长也不超过三行")
        XCTAssertLessThanOrEqual(label.frame.maxX, try XCTUnwrap(label.superview).bounds.width)
        XCTAssertFalse(controls.companies.isHiddenOrHasHiddenAncestor)
        XCTAssertGreaterThan(controls.companies.frame.width, 60)
        XCTAssertEqual(controls.companies.titleOfSelectedItem, company)
        let narrowAddress = controls.address.frame.width
        XCTAssertGreaterThanOrEqual(narrowAddress, 100, "窄面板先缩公司下拉，地址栏要看得见网址")
        width.constant = 900
        container.layoutSubtreeIfNeeded()
        XCTAssertEqual(controls.frame.width, 900, accuracy: 0.5)
        XCTAssertGreaterThan(controls.address.frame.width, narrowAddress)
    }

    func testChromeBookmarkRowIsBelowNavigationAndCollapsesWithoutBookmarks() throws {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        let host = NSView(frame: NSRect(x: 0, y: 0, width: 720, height: 240))
        controls.translatesAutoresizingMaskIntoConstraints = false
        host.addSubview(controls)
        NSLayoutConstraint.activate([
            controls.topAnchor.constraint(equalTo: host.topAnchor),
            controls.leadingAnchor.constraint(equalTo: host.leadingAnchor),
            controls.trailingAnchor.constraint(equalTo: host.trailingAnchor),
        ])
        host.layoutSubtreeIfNeeded()
        let original = controls.bounds.height
        let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: file) }
        try Data(#"{"roots":{"bookmark_bar":{"name":"","children":[{"name":"一","url":"https://example.test/"}]}}}"#.utf8).write(to: file)
        controls.syncedBookmarks.file = file
        host.layoutSubtreeIfNeeded()
        XCTAssertTrue(controls.rows.arrangedSubviews[2] === controls.syncedBookmarks)
        XCTAssertEqual(controls.syncedBookmarks.bounds.width, 720 - 2 * MacBrowserControls.sideInset, accuracy: 1)
        XCTAssertEqual(controls.bounds.height, original + 28, accuracy: 1)
        controls.syncedBookmarks.file = nil
        host.layoutSubtreeIfNeeded()
        XCTAssertEqual(controls.bounds.height, original, accuracy: 1)
    }

    func testNormalStateKeepsExactlyTwoToolbarRows() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        let tabs = (1...3).map { BrowserTabState(title: "标签\($0)") }
        controls.showTabs(tabs, selectedID: tabs[0].id)
        let frame = NSRect(x: 0, y: 0, width: 700, height: 200)
        controls.frame = frame
        controls.layoutSubtreeIfNeeded()
        let visibleRows = controls.rows.arrangedSubviews.filter { !$0.isHidden }
        XCTAssertEqual(visibleRows.count, 2)
        XCTAssertTrue(visibleRows.first === controls.rows.arrangedSubviews[0])
        let header = try? XCTUnwrap(visibleRows.first as? NSStackView)
        XCTAssertEqual(header?.views.count, 3)
        XCTAssertTrue(header?.views.first === controls.tabBar)
        XCTAssertEqual(header?.views.suffix(2).compactMap { ($0 as? NSButton)?.toolTip },
                       ["全屏浏览", "收起浏览器"], "标签行右端只剩全屏 + 关闭")
        let navigation = visibleRows.last as? NSStackView
        XCTAssertEqual(navigation?.views.count, 6)
        XCTAssertTrue(navigation?.views.contains(controls.companies) == true)
        XCTAssertTrue(navigation?.views.contains(controls.address) == true)
        XCTAssertTrue(navigation?.views.contains(controls.submitButton) == true, "提交按钮移到导航行")
        XCTAssertFalse(descendants(of: controls).contains { ($0 as? NSButton)?.toolTip == "更多浏览器选项" },
                       "不再有「更多」按钮，入口只在地址框右键")
        XCTAssertFalse(controls.details.isShown)
    }

    func testEveryTenantBookmarkAndHistoryEntryLivesInTheDetailsPopover() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        controls.showTenants(tenants(includeSites: true), selected: company)
        controls.showAccounts(["账号1", "账号2"], selected: 1)
        controls.showFavorites(favorites)
        controls.showHistoryStatus("Chrome 历史：读取完成（配置 8，已读 8，失败 0，条目 3942）")
        controls.detailsContent.layoutSubtreeIfNeeded()
        let inside = Set(descendants(of: controls.detailsContent).map(ObjectIdentifier.init))
        for entry in [controls.bookmarks, controls.add, controls.historyStatus] {
            XCTAssertTrue(inside.contains(ObjectIdentifier(entry)), "\(entry.accessibilityLabel() ?? "?") 应在「更多」里")
        }
        let tenantPopups = controls.detailsContent.subviews.flatMap { descendants(of: $0) }.compactMap { $0 as? NSPopUpButton }
        XCTAssertFalse(tenantPopups.contains { $0 === controls.companies })
        XCTAssertTrue(tenantPopups.contains { $0 === controls.accounts })
        let filePickers = descendants(of: controls.detailsContent).compactMap { $0 as? NSButton }
            .filter { $0.accessibilityLabel()?.contains("选择") == true }
        XCTAssertEqual(Set(filePickers.compactMap { $0.accessibilityLabel() }), ["重新选择 Chrome 历史目录", "重新选择账号文件"])
        XCTAssertTrue(controls.detailsMenuItem.target === controls)
        XCTAssertNotNil(controls.detailsMenuItem.action)
        XCTAssertTrue(controls.address.menu?.items.contains(controls.detailsMenuItem) == true,
                      "「更多」入口挂在地址框右键菜单上")
        var companies: [String?] = [], accounts: [Int] = [], files = 0, histories = 0
        controls.onCompany = { companies.append($0) }
        controls.onAccount = { accounts.append($0) }
        controls.chooseAccounts = { files += 1 }
        controls.chooseHistory = { histories += 1 }
        let companiesPopup = descendants(of: controls).compactMap { $0 as? NSPopUpButton }.first { $0.accessibilityLabel() == "浏览器客户" }
        companiesPopup?.selectItem(withTitle: company)
        _ = companiesPopup?.sendAction(companiesPopup?.action, to: companiesPopup?.target)
        XCTAssertEqual(companies, [company])
        let accountsPopup = tenantPopups.first { $0.accessibilityLabel() == "8090 登录账号" }
        accountsPopup?.selectItem(at: 1)
        _ = accountsPopup?.sendAction(accountsPopup?.action, to: accountsPopup?.target)
        XCTAssertEqual(accounts, [1])
        filePickers.first { $0.accessibilityLabel() == "重新选择账号文件" }?.performClick(nil)
        filePickers.first { $0.accessibilityLabel() == "重新选择 Chrome 历史目录" }?.performClick(nil)
        XCTAssertEqual(files, 1)
        XCTAssertEqual(histories, 1)
    }

    func testSuccessfulHistoryReadStaysOutOfTheWayAndFailuresBecomeLoud() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        let ready = "Chrome 历史：读取完成（配置 8，已读 8，失败 0，条目 3942）"
        controls.showHistoryStatus(ready)
        XCTAssertNil(MacBrowserControls.historyAlert(ready))
        XCTAssertTrue(controls.historyStatus.isHidden)
        XCTAssertEqual(controls.historyStatus.toolTip, ready)
        let red = NSColor(cgColor: MacBrowserControls.alertColor.cgColor)
        XCTAssertNotEqual(controls.addressBorderColor, red, "读取正常时地址框不标红")
        XCTAssertEqual(controls.address.toolTip, "网址或搜索关键词\n" + ready)
        for (status, stage) in [("Chrome 历史：数据库读取失败（配置 0，已读 0，失败 1，条目 0）", "数据库读取失败"),
                                ("Chrome 历史：授权记录不可用（配置 0，已读 0，失败 1，条目 0）", "授权记录不可用"),
                                ("Chrome 历史：目录访问失败（配置 0，已读 0，失败 1，条目 0）", "目录访问失败")] {
            controls.showHistoryStatus(status)
            XCTAssertEqual(MacBrowserControls.historyAlert(status), "Chrome 历史：" + stage)
            XCTAssertFalse(controls.historyStatus.isHidden)
            XCTAssertEqual(controls.historyStatus.textColor, .systemRed)
            XCTAssertEqual(controls.addressBorderColor, red, "异常落在地址框描边上")
            XCTAssertEqual(controls.address.toolTip, "Chrome 历史：" + stage + "\n" + status)
            XCTAssertEqual(controls.address.menu?.items.count, 2, "异常时菜单多一行原文")
            XCTAssertEqual(controls.address.menu?.items.last?.title, "Chrome 历史：" + stage)
            controls.showHistoryStatus(nil)
            XCTAssertTrue(controls.historyStatus.isHidden)
            XCTAssertEqual(controls.address.toolTip, "网址或搜索关键词", "异常消除后 tooltip 回占位文案")
        }
    }

    func testPartialHistoryFailureIsNotSilencedByReadyStage() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        let partial = "Chrome 历史：读取完成（配置 2，已读 1，失败 1，条目 12）"
        XCTAssertNotNil(MacBrowserControls.historyAlert(partial))
        controls.showHistoryStatus(partial)
        XCTAssertFalse(controls.historyStatus.isHidden)
        XCTAssertEqual(controls.historyStatus.textColor, .systemRed)
        XCTAssertEqual(controls.addressBorderColor, NSColor(cgColor: MacBrowserControls.alertColor.cgColor))
        XCTAssertEqual(controls.address.toolTip?.contains(partial), true)
        XCTAssertNil(MacBrowserControls.historyAlert("Chrome 历史：读取完成"))
        XCTAssertNil(MacBrowserControls.historyAlert("Chrome 历史：读取完成（配置 8，已读 8，失败 0，条目 3942）"))
    }

    func testDetailsSizeFollowsContentWhenAlertAppearsAfterOpening() throws {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        controls.showHistoryStatus(nil)
        let window = NSWindow(contentRect: NSRect(x: -3000, y: -3000, width: 420, height: 300),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = controls
        controls.frame = NSRect(x: 0, y: 0, width: 420, height: 300)
        window.orderBack(nil)
        defer { controls.details.performClose(nil); window.contentView = nil; window.close() }
        controls.toggleDetails()
        XCTAssertTrue(controls.details.isShown)
        let compact = controls.details.contentSize.height
        XCTAssertLessThan(compact, 90)
        controls.showHistoryStatus("Chrome 历史：数据库读取失败（配置 0，已读 0，失败 1，条目 0）")
        controls.detailsContent.layoutSubtreeIfNeeded()
        let needed = max(60, controls.detailsStack.fittingSize.height)
        XCTAssertGreaterThan(needed, compact)
        XCTAssertEqual(controls.details.contentSize.height, needed, accuracy: 0.5)
        XCTAssertEqual(controls.details.contentSize.width, 340, accuracy: 0.5)
        let topRow = try XCTUnwrap(controls.detailsStack.arrangedSubviews.first)
        XCTAssertLessThanOrEqual(topRow.frame.maxY - controls.details.contentSize.height, 0.5)
        // 内容变长、第二次打开，都不能把它挪离弹层给它的位置。
        let place = controls.detailsContent.frame.origin
        controls.toggleDetails()
        controls.toggleDetails()
        XCTAssertEqual(controls.detailsContent.frame.origin, place)
        XCTAssertNotEqual(place, .zero, "弹层四周有阴影和箭头，内容不会贴着它的角")
        // 四周留边，第一行不顶着弹层的圆角。
        XCTAssertEqual(topRow.frame.minX, 10, accuracy: 0.5)
        XCTAssertEqual(topRow.frame.maxX, 330, accuracy: 0.5)
        controls.showHistoryStatus(nil)
        XCTAssertEqual(controls.details.contentSize.height, compact, accuracy: 1)
    }

    func testLoginFailureAndRetryStayVisibleOutsideTheDetailsPopover() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: .zero)
        var retries = 0, logins = 0
        controls.retryLogin = { retries += 1 }
        controls.loginRequested = { logins += 1 }
        controls.showLoginFailure(failure)
        XCTAssertFalse(controls.details.isShown)
        XCTAssertFalse(controls.loginStatus.isHidden)
        XCTAssertEqual(controls.rows.arrangedSubviews.filter { !$0.isHidden }.count, 3)
        controls.loginStatus.retryButton.performClick(nil)
        XCTAssertEqual(retries, 1)
        controls.showLoginFailure(nil)
        controls.showLoginPrompt("检测到登录页，点“登录”自动填写", enabled: true)
        controls.loginStatus.loginButton.performClick(nil)
        XCTAssertEqual(logins, 1)
    }

    func testColorsFollowTowerThemeAndOtherwiseTheSystem() throws {
        _ = NSApplication.shared
        let light = try XCTUnwrap(NSAppearance(named: .aqua)), dark = try XCTUnwrap(NSAppearance(named: .darkAqua))
        let controls = MacBrowserControls(frame: .zero), find = MacBrowserFindBar(frame: .zero)
        let painted = { [controls.address.layer?.backgroundColor, controls.address.layer?.borderColor, controls.separator.layer?.backgroundColor, find.layer?.backgroundColor] }
        for view in [controls, find] { view.appearance = light }
        let before = painted()
        for view in [controls, find] { view.appearance = dark }
        for (index, pair) in zip(before, painted()).enumerated() { XCTAssertNotEqual(pair.0, pair.1, "没主题时系统换了深浅，第 \(index) 处要重涂") }
        for (scheme, name) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            let theme = try XCTUnwrap(ThemeTokens.decode(["type": "theme", "scheme": scheme, "tokens": ["bg": "#808080"]], systemScheme: .dark))
            controls.applyTheme(theme)
            XCTAssertEqual(controls.details.appearance?.name, name, "弹层跟 Tower 主题，不跟系统")
        }
        controls.applySystemFallback()
        XCTAssertNil(controls.details.appearance)
    }

    func testFullscreenButtonLivesInHeaderAndFiresItsCallback() {
        _ = NSApplication.shared
        let controls = MacBrowserControls(frame: NSRect(x: 0, y: 0, width: 707, height: 91))
        controls.layoutSubtreeIfNeeded()
        let header = try? XCTUnwrap(controls.rows.arrangedSubviews.first as? NSStackView)
        XCTAssertTrue(header?.views.contains(controls.fullscreen) == true, "全屏按钮在标签行")
        XCTAssertFalse(descendants(of: controls).contains { ($0 as? NSButton)?.toolTip == "更多浏览器选项" })
        XCTAssertFalse(descendants(of: controls.detailsContent).contains(controls.fullscreen), "全屏不在 popover 里")
        XCTAssertTrue(descendants(of: controls.detailsContent).contains(controls.external),
                      "「在系统浏览器打开」在 popover 里")

        var toggles = 0
        controls.onToggleFullWindow = { toggles += 1 }
        controls.fullscreen.performClick(nil)
        XCTAssertEqual(toggles, 1, "点全屏走 onToggleFullWindow，不是内部直改状态")
        controls.fullscreen.performClick(nil)
        XCTAssertEqual(toggles, 2)

        // 窄窗铺满：禁用并说明原因；宽窗恢复可点
        controls.showFullscreen(enabled: false, full: false)
        XCTAssertFalse(controls.fullscreen.isEnabled)
        XCTAssertTrue(controls.fullscreen.toolTip?.contains("已铺满") == true)
        controls.fullscreen.performClick(nil)
        XCTAssertEqual(toggles, 2, "禁用时点击不回调")
        controls.showFullscreen(enabled: true, full: true)
        XCTAssertTrue(controls.fullscreen.isEnabled)
        XCTAssertEqual(controls.fullscreen.toolTip, "恢复分栏")
        controls.fullscreen.performClick(nil)
        XCTAssertEqual(toggles, 3)
        XCTAssertEqual(controls.fullscreen.accessibilityLabel(), "恢复分栏")
    }

    private let company = "测试公司1 · 这是一个很长的公司名称"
    private var failure: String { "测试公司8090登录失败：" + String(repeating: "用户名或密码错误，", count: 20) + "已停止自动登录" }
    private var favorites: [BrowserFavorite] {
        (1...30).map { BrowserFavorite(url: URL(string: "https://bookmark.test/\($0)")!, title: "收藏\($0) · " + String(repeating: "很长的书签标题", count: 4)) }
    }
    private var manyTabs: [BrowserTabState] {
        (1...40).map { BrowserTabState(url: URL(string: "https://tabs.test/\($0)"), title: String(repeating: "很长的标签标题", count: 8)) }
    }

    private func tenants(includeSites: Bool) -> [Tenant] {
        let sites = includeSites ? (1...5).map {
            TenantSite(title: "常用站点\($0) · 很长的站点标题", url: URL(string: "https://example.test/\($0)")!)
        } : []
        return (1...13).map { Tenant(company: "测试公司\($0) · 这是一个很长的公司名称", tenant: "fake-\($0)", sites: sites) }
    }

    private func descendants(of view: NSView) -> [NSView] {
        view.subviews.flatMap { [$0] + descendants(of: $0) }
    }
}
#endif
