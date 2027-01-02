import AppKit

@main
struct Harness {
    @MainActor static func main() {

        var failures = 0
        func check(_ ok: Bool, _ name: String) {
            print((ok ? "PASS " : "FAIL ") + name)
            if !ok { failures += 1 }
        }
        func descendants(_ view: NSView) -> [NSView] { view.subviews.flatMap { [$0] + descendants($0) } }

        _ = NSApplication.shared
        let company = "测试公司1 · 这是一个很长的公司名称"
        let failure = "测试公司8090登录失败：" + String(repeating: "用户名或密码错误，", count: 20) + "已停止自动登录"

        // 1. 常态两行
        let controls = MacBrowserControls(frame: .zero)
        let tabs = (1...3).map { BrowserTabState(title: "标签\($0)") }
        controls.showTabs(tabs, selectedID: tabs[0].id)
        controls.frame = NSRect(x: 0, y: 0, width: 700, height: 200)
        controls.layoutSubtreeIfNeeded()
        let visibleRows = controls.rows.arrangedSubviews.filter { !$0.isHidden }
        check(visibleRows.count == 2, "常态只有两行 (实际 \(visibleRows.count))")
        let header = visibleRows.first!
        check((header as? NSStackView)?.views.count == 3, "标签行含 3 个视图 (实际 \((header as? NSStackView)?.views.count ?? -1))")
        let headerTips = (header as? NSStackView)?.views.compactMap { ($0 as? NSButton)?.toolTip } ?? []
        check(headerTips == ["全屏浏览", "收起浏览器"], "标签行右侧按钮 tooltip (实际 \(headerTips))")
        let navigation = visibleRows.last as? NSStackView
        check(navigation?.views.count == 5 && navigation?.views.contains(controls.address) == true,
              "导航行=后退/前进/刷新/地址/提交 (实际 \(navigation?.views.count ?? -1))")
        check(!controls.details.isShown, "常态 popover 收起")

        // 2. 入口可达性
        controls.showTenants((1...13).map { Tenant(company: "测试公司\($0) · 长名字", tenant: "fake-\($0)",
            sites: (1...5).map { TenantSite(title: "常用站点\($0)", url: URL(string: "https://example.test/\($0)")!) }) }, selected: company)
        controls.showAccounts(["账号1 · 很长的管理员角色名称", "账号2"], selected: 1)
        controls.showFavorites((1...30).map { BrowserFavorite(url: URL(string: "https://bookmark.test/\($0)")!, title: "收藏\($0)") })
        controls.detailsContent.layoutSubtreeIfNeeded()
        let inside = Set(descendants(controls.detailsContent).map(ObjectIdentifier.init))
        for (label, view) in [("书签栏", controls.bookmarks), ("加常用站", controls.add), ("历史详情", controls.historyStatus)] {
            check(inside.contains(ObjectIdentifier(view)), "\(label) 在「更多」popover 内")
        }
        let popups = descendants(controls.detailsContent).compactMap { $0 as? NSPopUpButton }
            .filter { $0.accessibilityLabel() != "更多书签" }
        check(popups.compactMap { $0.accessibilityLabel() }.sorted() == ["8090 登录账号", "浏览器公司"], "公司/账号下拉在 popover 内 (实际 \(popups.compactMap { $0.accessibilityLabel() }))")
        let pickers = descendants(controls.detailsContent).compactMap { $0 as? NSButton }.filter { $0.accessibilityLabel()?.contains("选择") == true }
        check(Set(pickers.compactMap { $0.accessibilityLabel() }) == ["重新选择 Chrome 历史目录", "重新选择账号文件"], "账号文件/历史目录按钮在 popover 内")
        var companyCalls: [String?] = [], accountCalls: [Int] = [], fileCalls = 0, dirCalls = 0
        controls.onCompany = { companyCalls.append($0) }
        controls.onAccount = { accountCalls.append($0) }
        controls.chooseAccounts = { fileCalls += 1 }
        controls.chooseHistory = { dirCalls += 1 }
        if let popup = popups.first(where: { $0.accessibilityLabel() == "浏览器公司" }) {
            popup.selectItem(at: 2); _ = popup.sendAction(popup.action, to: popup.target)
        }
        if let popup = popups.first(where: { $0.accessibilityLabel() == "8090 登录账号" }) {
            popup.selectItem(at: 1); _ = popup.sendAction(popup.action, to: popup.target)
        }
        pickers.first { $0.accessibilityLabel() == "重新选择账号文件" }?.performClick(nil)
        pickers.first { $0.accessibilityLabel() == "重新选择 Chrome 历史目录" }?.performClick(nil)
        check(companyCalls == ["测试公司2 · 长名字"], "公司回调可达 (实际 \(companyCalls))")
        check(accountCalls == [1], "账号回调可达 (实际 \(accountCalls))")
        check(fileCalls == 1 && dirCalls == 1, "账号文件/历史目录回调可达 (\(fileCalls)/\(dirCalls))")
        var visits: [URL] = []
        controls.visit = { visits.append($0) }
        let bookmarkButtons = controls.bookmarks.subviews.compactMap { $0 as? NSButton }.filter { $0 !== controls.bookmarks.overflow && !$0.isHidden }
        if let first = bookmarkButtons.first { first.performClick(nil) }
        check(visits.count == 1, "可见书签点击回调可达 (实际 \(visits.count))")
        let hidden = controls.bookmarks.overflow.menu?.items.filter { $0.submenu != nil } ?? []
        check(!hidden.isEmpty, "溢出书签在 » 菜单可展开 (实际 \(hidden.count))")
        if let sub = hidden.first?.submenu { sub.performActionForItem(at: 0) }
        check(visits.count == 2, "溢出书签菜单回调可达 (实际 \(visits.count))")

        // 3. 窄宽不溢出
        let container = NSView(frame: NSRect(x: 0, y: 0, width: 300, height: 400))
        let width = container.widthAnchor.constraint(equalToConstant: 300)
        controls.translatesAutoresizingMaskIntoConstraints = false
        container.addSubview(controls)
        NSLayoutConstraint.activate([width, controls.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            controls.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            controls.topAnchor.constraint(equalTo: container.topAnchor)])
        container.layoutSubtreeIfNeeded()
        check(!controls.hasAmbiguousLayout, "300 宽无二义性布局")
        check(controls.bookmarks.frame.maxX <= controls.detailsContent.bounds.width + 0.5, "popover 内书签不溢出 (\(controls.bookmarks.frame.maxX) <= \(controls.detailsContent.bounds.width))")
        let narrowAddress = controls.address.frame.width
        width.constant = 900
        container.layoutSubtreeIfNeeded()
        check(controls.address.frame.width > narrowAddress, "加宽后地址栏变宽 (\(narrowAddress) -> \(controls.address.frame.width))")
        controls.showLoginFailure(failure)
        check(controls.rows.arrangedSubviews.filter { !$0.isHidden }.count == 3, "登录失败时登录条是第三行")

        // 4. 历史正常/异常
        let ready = "Chrome 历史：读取完成（配置 8，已读 8，失败 0，条目 3942）"
        controls.showHistoryStatus(ready)
        check(MacBrowserControls.historyAlert(ready) == nil && controls.historyStatus.isHidden, "读取完成不在常态占用行")
        check(controls.historyStatus.toolTip == ready, "读取完成收进 tooltip")
        check(!controls.historyAlerting, "读取完成不标红地址框")
        check(controls.address.toolTip == "网址或搜索关键词\n" + ready, "读取完成进地址框 tooltip")
        var bad = 0
        for (status, stage) in [("Chrome 历史：数据库读取失败（配置 0，已读 0，失败 1，条目 0）", "数据库读取失败"),
                                ("Chrome 历史：授权记录不可用（配置 0，已读 0，失败 1，条目 0）", "授权记录不可用"),
                                ("Chrome 历史：目录访问失败（配置 0，已读 0，失败 1，条目 0）", "目录访问失败")] {
            controls.showHistoryStatus(status)
            if MacBrowserControls.historyAlert(status) != "Chrome 历史：" + stage { bad += 1 }
            if controls.historyStatus.isHidden || controls.historyStatus.textColor != .systemRed { bad += 1 }
            if !controls.historyAlerting { bad += 1 }
            if controls.address.toolTip != "Chrome 历史：" + stage + "\n" + status { bad += 1 }
        }
        check(bad == 0, "历史失败阶段全部显眼可查 (异常项 \(bad))")
        // 部分成功：读取完成但有配置读取失败，不能当正常安静掉
        let partial = "Chrome 历史：读取完成（配置 2，已读 1，失败 1，条目 12）"
        let partialAlert = MacBrowserControls.historyAlert(partial)
        check(partialAlert != nil, "部分失败仍报警 (\(partialAlert ?? "nil"))")
        controls.showHistoryStatus(partial)
        check(!controls.historyStatus.isHidden, "部分失败在「更多」里可见")
        check(controls.historyStatus.textColor == .systemRed, "部分失败标红")
        check(controls.historyAlerting, "部分失败时地址框标红")
        check(controls.address.toolTip?.contains(partial) == true, "部分失败保留完整原文")
        check(MacBrowserControls.historyAlert("Chrome 历史：读取完成") == nil, "无计数的读取完成仍安静")
        check(MacBrowserControls.historyAlert("Chrome 历史：读取完成（配置 8，已读 8，失败 0，条目 3942）") == nil,
              "零失败读取完成仍安静")
        // 真实 reader 的部分成功样本：配置 2，其中 1 个失败
        let readerStage = ChromeHistoryDiagnostics.Stage.ready
        let readerPartial = ChromeHistoryDiagnostics(stage: readerStage, profileCount: 2, readCount: 1,
                                                     failureCount: 1, entryCount: 12).status
        check(MacBrowserControls.historyAlert(readerPartial) == "Chrome 历史：部分配置读取失败（1 个）",
              "读取器实际部分失败文案报警 (\(readerPartial))")
        let readerClean = ChromeHistoryDiagnostics(stage: .ready, profileCount: 2, readCount: 2,
                                                   failureCount: 0, entryCount: 30).status
        check(MacBrowserControls.historyAlert(readerClean) == nil, "读取器实际零失败文案安静")
        controls.showHistoryStatus(nil)
        check(controls.historyStatus.isHidden && !controls.historyAlerting,
              "历史状态清空后复位")

        // 5. 登录失败/重试可达（不依赖 popover）
        var retries = 0, logins = 0
        controls.retryLogin = { retries += 1 }
        controls.loginRequested = { logins += 1 }
        controls.showLoginFailure(failure)
        check(!controls.details.isShown && !controls.loginStatus.isHidden, "登录失败无需打开 popover 即可见")
        controls.loginStatus.retryButton.performClick(nil)
        check(retries == 1, "登录重试回调可达 (实际 \(retries))")
        controls.showLoginFailure(nil)
        controls.showLoginPrompt("检测到登录页，点“登录”自动填写", enabled: true)
        controls.loginStatus.loginButton.performClick(nil)
        check(logins == 1, "登录回调可达 (实际 \(logins))")

        // 6. 标签栏等宽/圆角/加号不溢出
        let bar = MacBrowserTabBar(frame: NSRect(x: 0, y: 0, width: 250, height: 28))
        let manyStates = (1...40).map { BrowserTabState(title: "标签\($0)" + String(repeating: "长标题", count: 20)) }
        bar.show(manyStates, selectedID: manyStates[0].id)
        bar.layoutSubtreeIfNeeded()
        check(bar.tabs.allSatisfy { abs($0.frame.width - bar.tabs[0].frame.width) < 0.01 }, "40 标签等宽")
        check(bar.tabs.allSatisfy { $0.frame.maxX <= bar.bounds.maxX + 0.5 }, "40 标签不出界")
        check(bar.add.frame.maxX <= bar.bounds.maxX + 0.5, "加号不出界 (\(bar.add.frame.maxX) <= \(bar.bounds.maxX))")
        check(bar.tabs[0].layer?.cornerRadius == 8, "标签圆角 8 (实际 \(bar.tabs[0].layer?.cornerRadius ?? -1))")
        var closed: UUID?
        bar.closeTab = { closed = $0 }
        _ = bar.tabs[0].title.menu?.performActionForItem(at: 0)
        check(closed == manyStates[0].id, "极窄标签仍能通过菜单关闭")

        // 6. 展开后内容变化：popover 尺寸必须跟真实路径同步（不直接设 contentSize 绕过）
        let window = NSWindow(contentRect: NSRect(x: -3000, y: -3000, width: 420, height: 300),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = controls
        controls.frame = NSRect(x: 0, y: 0, width: 420, height: 300)
        controls.showHistoryStatus(nil)
        controls.layoutSubtreeIfNeeded()
        window.orderBack(nil)
        controls.toggleDetails()
        check(controls.details.isShown, "临时窗口里「更多」能展开")
        let baseSize = controls.details.contentSize
        check(abs(baseSize.width - 340) < 0.5 && abs(baseSize.height - 60) < 1,
              "无异常时 popover 340x60 (实际 \(baseSize.width)x\(baseSize.height))")
        controls.showHistoryStatus("Chrome 历史：读取完成（配置 8，已读 8，失败 0，条目 3942）")
        check(abs(controls.details.contentSize.height - 60) < 1,
              "读取成功不撑高 popover (实际 \(controls.details.contentSize.height))")
        controls.showHistoryStatus("Chrome 历史：数据库读取失败（配置 0，已读 0，失败 1，条目 0）")
        controls.detailsContent.layoutSubtreeIfNeeded()
        let needed = max(60, controls.detailsStack.fittingSize.height)
        let afterFailure = controls.details.contentSize
        // overflowTop > 0 表示最上面那行（公司/账号）被 popover 上沿裁掉。
        func overflowTop() -> CGFloat {
            let topRow = controls.detailsStack.arrangedSubviews.first { !$0.isHidden }
            return (topRow?.frame.maxY ?? 0) - controls.details.contentSize.height
        }
        check(afterFailure.height > baseSize.height, "异常出现后 popover 变高 (\(baseSize.height) -> \(afterFailure.height))")
        check(afterFailure.height >= needed - 0.5, "popover 高度盖住内容 (\(afterFailure.height) >= 需要 \(needed))")
        check(abs(afterFailure.width - 340) < 0.5, "高度变化不动宽度 (\(afterFailure.width))")
        check(overflowTop() <= 0.5, "公司/账号行不被裁切 (overflowTop \(overflowTop()))")
        controls.showHistoryStatus(nil)
        check(abs(controls.details.contentSize.height - 60) < 1,
              "异常消除后 popover 收回 60 (实际 \(controls.details.contentSize.height))")
        controls.details.performClose(nil)
        check(!controls.details.isShown, "临时探针关掉 popover")
        window.orderOut(nil)
        window.contentView = nil
        window.close()

        // 7. 第二轮布局：标签行只剩全屏+关闭，提交按钮在导航行，「更多」进地址框菜单
        let fresh = MacBrowserControls(frame: NSRect(x: 0, y: 0, width: 707, height: 91))
        let freshTabs = (1...2).map { BrowserTabState(title: "标签\($0)") }
        fresh.showTabs(freshTabs, selectedID: freshTabs[0].id)
        fresh.layoutSubtreeIfNeeded()
        let rowViews = fresh.rows.arrangedSubviews.filter { !$0.isHidden }
        let headerRow = rowViews.first as? NSStackView
        let headerButtons = (headerRow?.arrangedSubviews ?? []).compactMap { $0 as? NSButton }
        check(headerButtons.count == 2, "标签行只有 2 个按钮 (实际 \(headerButtons.count))")
        check(headerButtons.first === fresh.fullscreen && headerButtons.last === fresh.close,
              "标签行右起为全屏+关闭 (实际 \(headerButtons.map { $0.toolTip ?? "?" }))")
        let navRow = rowViews.last as? NSStackView
        check((navRow?.arrangedSubviews ?? []).contains(fresh.submitButton), "提交按钮在导航行")
        check(fresh.submitButton.image != nil, "提交按钮有纸飞机图标")
        check(fresh.address.superview === navRow, "地址条在导航行")
        check(fresh.address.menu?.items.first?.title == "公司、账号与常用站…", "地址框右键第一项是「更多」入口")
        check(fresh.address.accessibilityLabel() == "浏览器地址栏", "地址框仍有 accessibility label")

        // 「更多」不再有常驻按钮：只存在菜单项与 popover，external 在 popover 内
        let popoverLabels = descendants(fresh.detailsContent).compactMap { ($0 as? NSButton)?.accessibilityLabel() }
        check(popoverLabels.contains("在系统浏览器打开"), "「在系统浏览器打开」进了 popover (\(popoverLabels))")
        check(!descendants(fresh).contains { ($0 as? NSButton)?.toolTip == "更多浏览器选项" }, "没有隐藏的「更多」按钮替身")

        // 尺寸规格
        check(abs(fresh.visualHeaderHeight - 46) < 0.5, "首行高 46pt (实际 \(fresh.visualHeaderHeight))")
        check(abs(fresh.visualNavigationHeight - 45) < 0.5, "次行高 45pt (实际 \(fresh.visualNavigationHeight))")
        check(abs(fresh.visualChipHeight - 28) < 0.5, "标签 chip 高 28pt (实际 \(fresh.visualChipHeight))")
        check(abs(fresh.visualChipCornerRadius - 8) < 0.5, "标签 chip 圆角 8 (实际 \(fresh.visualChipCornerRadius))")
        check(abs(fresh.visualAddressHeight - 28) < 0.5, "地址条高 28pt (实际 \(fresh.visualAddressHeight))")
        check(abs(fresh.visualAddressCornerRadius - 8) < 0.5, "地址条圆角 8pt (实际 \(fresh.visualAddressCornerRadius))")
        check(fresh.address.alignment == .center, "地址文字居中")
        check(fresh.address.font?.pointSize == 15, "地址字号 15pt (实际 \(fresh.address.font?.pointSize ?? 0))")
        check(fresh.address.cell is MacBrowserAddressCell, "地址框用去箭头的自绘 cell")
        check(fresh.fullscreen.image?.accessibilityDescription == "全屏浏览", "全屏图标外向扩展")
        check(abs(fresh.visualIconPointSize - 12) < 0.5, "图标字形 12pt (实际 \(fresh.visualIconPointSize))")
        check(abs(fresh.visualSideInset - 15) < 0.5, "左右内边距 15pt (实际 \(fresh.visualSideInset))")
        check(abs(fresh.visualHeaderButtonSpacing - 32) < 0.5, "右上按钮间距 32pt (实际 \(fresh.visualHeaderButtonSpacing))")
        check(abs(fresh.bounds.height - 91) < 1.5, "两行合计 91pt (实际 \(fresh.bounds.height))")

        // 全屏按钮回调与窄窗禁用态（Controller 接线由团长负责，这里只验控件）
        var toggles = 0
        fresh.onToggleFullWindow = { toggles += 1 }
        fresh.fullscreen.performClick(nil)
        check(toggles == 1, "全屏按钮回调可达 (实际 \(toggles))")
        fresh.showFullscreen(enabled: false, full: false)
        check(!fresh.fullscreen.isEnabled, "窄窗时全屏按钮禁用")
        check(fresh.fullscreen.toolTip?.contains("已铺满") == true, "窄窗禁用给出原因 (\(fresh.fullscreen.toolTip ?? "nil"))")
        fresh.showFullscreen(enabled: true, full: true)
        check(fresh.fullscreen.isEnabled && fresh.fullscreen.toolTip == "恢复分栏", "全屏态按钮变「恢复分栏」")
        fresh.showFullscreen(enabled: true, full: false)

        // 8. 主题应用（不建窗口）
        let darkPayload: [String: Any] = [
            "type": "theme", "scheme": "dark", "palette": "aura", "skin": "default",
            "tokens": ["bg": "#15141b", "card": "#1c1b22", "sunk": "#211d26", "fg": "#edecee",
                       "mute": "#adacae", "faint": "#7e7e7e", "line": "#2d2b38",
                       "acc": "rgba(162,119,255,0.18)", "acc-soft": "#3d375e", "sel": "#29263c"],
        ]
        fresh.applyTheme(ThemeTokens.decode(darkPayload, systemScheme: .light)!)
        let bg = fresh.backdropLayerColor?.usingColorSpace(.sRGB)
        check(bg.map { abs($0.redComponent * 255 - 0x15) < 2 && abs($0.blueComponent * 255 - 0x1b) < 3 } == true,
              "面板背景跟随 bg token (\(String(describing: bg)))")
        let tint = fresh.labelColor()?.usingColorSpace(.sRGB)
        check(tint.map { abs($0.redComponent * 255 - 0xed) < 3 } == true, "标签文字跟随 fg token")
        let accent = fresh.selectionTint()?.usingColorSpace(.sRGB)
        check(accent.map { abs($0.blueComponent * 255 - 0x3c) < 4 } == true,
              "选中色跟随 sel token (\(String(describing: accent)))")
        fresh.applyTheme(ThemeTokens.decode(["type": "theme", "scheme": "light",
                                             "tokens": ["bg": "#ffffff", "fg": "#0d0d0d"]], systemScheme: .dark)!)
        check(fresh.backdropLayerColor?.usingColorSpace(.sRGB)?.redComponent == 1, "切浅色后背景立即变白")
        fresh.showHistoryStatus("Chrome 历史：数据库读取失败（配置 0，已读 0，失败 1，条目 0）")
        check(fresh.historyAlerting, "主题切换后异常态仍保留")
        fresh.showHistoryStatus(nil)
        fresh.applyTheme(ThemeTokens.decode(darkPayload, systemScheme: .light)!)
        check(!fresh.historyAlerting && fresh.addressBorderColor != nil, "异常消除后描边回到主题 line")
        fresh.applySystemFallback()
        check(fresh.backdropLayerColor == nil, "无主题时去掉自绘背景（走系统语义色）")

        // 标签标题：切主题、重排、选中/取消后 attributedTitle 文字必须仍是 Tower
        let titleCase = MacBrowserTabBar(frame: NSRect(x: 0, y: 0, width: 300, height: 28))
        let titleState = BrowserTabState(title: "Tower")
        titleCase.show([titleState], selectedID: titleState.id)
        titleCase.layoutSubtreeIfNeeded()
        let tabButton = titleCase.tabs[0]
        func tabTitleText() -> String { tabButton.title.attributedTitle.string }
        check(tabTitleText() == "Tower", "标签标题初始为 Tower (实际 \(tabTitleText()))")
        tabButton.applyTheme(nil, selected: false)
        check(tabTitleText() == "Tower", "取消选中后标题仍是 Tower (实际 \(tabTitleText()))")
        tabButton.applyTheme(nil, selected: true)
        titleCase.layoutSubtreeIfNeeded()
        check(tabTitleText() == "Tower", "切主题与重排后标题仍是 Tower (实际 \(tabTitleText()))")
        check(tabButton.title.title == "Tower", "标题来源是 title 不是 stringValue (实际 \(tabButton.title.title))")

        // 9. 复审修复：新增标签继承 bar 主题、⌘⇧D 映射、编辑态菜单保留编辑项
        func red(_ color: NSColor?) -> CGFloat? { color?.usingColorSpace(.sRGB)?.redComponent }
        let themeBar = MacBrowserTabBar(frame: NSRect(x: 0, y: 0, width: 400, height: 28))
        let firstState = BrowserTabState(title: "Tower")
        themeBar.show([firstState], selectedID: firstState.id)
        let dark = ThemeTokens.decode(["type": "theme", "scheme": "dark", "palette": "aura",
                                       "tokens": ["bg": "#15141b", "fg": "#edecee", "mute": "#adacae",
                                                  "line": "#2d2b38", "sel": "#29263c"]], systemScheme: .dark)!
        themeBar.applyTheme(dark)
        let addedState = BrowserTabState(title: "新增")
        themeBar.show([firstState, addedState], selectedID: addedState.id)
        themeBar.layoutSubtreeIfNeeded()
        let addedTab = themeBar.tabs[1]
        let addedTitle = addedTab.title.attributedTitle.attribute(.foregroundColor, at: 0, effectiveRange: nil) as? NSColor
        check(red(addedTitle) == red(dark.fg), "新增标签标题沿用 bar 主题 fg (\(String(describing: red(addedTitle))))")
        check(red(addedTab.globe.contentTintColor) == red(dark.fg), "新增标签 globe 沿用主题 fg")
        check(red(addedTab.closeButton.contentTintColor) == red(dark.mute), "新增标签 × 沿用主题 mute")
        let addedSel = (addedTab.layer?.backgroundColor).flatMap { NSColor(cgColor: $0) }
        check(red(addedSel) == red(dark.selection), "新增标签选中底色沿用主题 sel 而非系统蓝 (\(String(describing: red(addedSel))))")
        let light = ThemeTokens.decode(["type": "theme", "scheme": "light",
                                        "tokens": ["bg": "#ffffff", "fg": "#0d0d0d", "mute": "#5d5d5d",
                                                   "line": "#e5e5e5", "sel": "#ececec"]], systemScheme: .light)!
        themeBar.applyTheme(light)
        let another = BrowserTabState(title: "再一个")
        themeBar.show([firstState, addedState, another], selectedID: firstState.id)
        themeBar.layoutSubtreeIfNeeded()
        let anotherTitle = themeBar.tabs[2].title.attributedTitle.attribute(.foregroundColor, at: 0, effectiveRange: nil) as? NSColor
        check(red(anotherTitle) == red(light.fg), "切浅色后新增标签沿用浅色 fg")

        // 快捷键：⌘⇧D 打开「更多」popover，其他修饰组合不吞键
        check(BrowserShortcut.action(key: "d", modifiers: [.command, .shift]) == .details, "⌘⇧D 映射到 .details")
        check(BrowserShortcut.action(key: "D", modifiers: [.command, .shift]) == .details, "大写 D 也映射")
        for modifiers in [BrowserShortcutModifiers.command, [.command, .option], [.command, .control], .shift] {
            check(BrowserShortcut.action(key: "d", modifiers: modifiers) == nil,
                  "d 只认 ⌘⇧ (\(modifiers.rawValue))")
        }

        // 编辑态菜单：field editor 走自己的菜单，仍要有「更多」入口 + 复制粘贴
        let editControls = MacBrowserControls(frame: NSRect(x: 0, y: 0, width: 707, height: 91))
        let editingTitles = editControls.addressEditingMenu.items.map(\.title)
        check(editingTitles.contains(MacBrowserControls.detailsItemTitle), "编辑态菜单含「更多」入口 (\(editingTitles))")
        check(editingTitles.contains("复制") && editingTitles.contains("粘贴"), "编辑态菜单保留复制/粘贴")
        check(editControls.addressEditingMenu !== editControls.address.menu, "编辑态菜单独立实例，不复用同一个 NSMenu")

        // 非激活窗口造不出真 field editor（已确认的 UI 缺口），改用它自己带的 NSTextView
        // 走同一条 delegate 入口：验证安装、幂等、退出恢复。
        let editor = NSTextView(frame: NSRect(x: 0, y: 0, width: 200, height: 40))
        editor.menu = NSMenu()
        editor.menu?.addItem(NSMenuItem(title: "复制", action: Selector(("copy:")), keyEquivalent: ""))
        let begin = Notification(name: NSControl.textDidBeginEditingNotification,
                                 object: editControls.address, userInfo: ["NSFieldEditor": editor])
        editControls.controlTextDidBeginEditing(begin)
        check(editor.menu?.items.first?.title == MacBrowserControls.detailsItemTitle, "进入编辑装上「更多」")
        check(editor.menu?.items.contains { $0.title == "复制" } == true, "装上后系统编辑项仍在")
        editControls.controlTextDidBeginEditing(begin)
        check(editor.menu?.items.filter { $0.title == MacBrowserControls.detailsItemTitle }.count == 1, "重复进入不重复插")
        let end = Notification(name: NSControl.textDidEndEditingNotification,
                               object: editControls.address, userInfo: ["NSFieldEditor": editor])
        editControls.controlTextDidEndEditing(end)
        check(editor.menu?.items.contains { $0.title == MacBrowserControls.detailsItemTitle } == false, "退出编辑摘掉「更多」")
        check(editor.menu?.items.map(\.title) == ["复制"], "退出后恢复成原菜单 (\(editor.menu?.items.map(\.title) ?? []))")

        // 补全回调真的能被 comboBox 调到（拆分文件后协议方法不能变成运行期缺失）
        editControls.visibleSuggestions = [ChromeHistoryEntry(url: URL(string: "https://a.test/x")!,
                                                              title: "A", visitCount: 1, lastVisitTime: 0)]
        check(editControls.address.delegate === editControls, "comboBox delegate 已挂")
        check(editControls.address.dataSource === editControls, "comboBox dataSource 已挂")
        editControls.address.reloadData()
        check(editControls.address.placeholderString == "网址或搜索关键词", "placeholder 没被换 cell 清掉")
        check(editControls.address.target === editControls || editControls.address.target != nil, "target 没被清")
        check(editControls.address.action != nil, "action 还在 (\(String(describing: editControls.address.action)))")
        // 提交动作真的能走到回调：直接 performClick 等价路径（sendAction 到 target）
        var submitted: String?
        editControls.submit = { submitted = $0 }
        editControls.address.stringValue = "https://submit.test/p"
        if let action = editControls.address.action {
            _ = NSApp.sendAction(action, to: editControls.address.target, from: editControls.address)
        }
        check(submitted == "https://submit.test/p", "地址框 action 真的派发到 submit (\(String(describing: submitted)))")
        check(editControls.address.font?.pointSize == 15, "字体仍是 15pt")
        check(editControls.address.alignment == .center, "仍然居中")
        check(editControls.address.numberOfItems == 1, "reloadData 经数据源实取到 1 (\(editControls.address.numberOfItems))")
        editControls.suggestions = { _ in editControls.visibleSuggestions }
        check(editControls.comboBox(editControls.address, completedString: "https://a") == "https://a.test/x", "补全回调可用")

        print(failures == 0 ? "ALL PASS" : "FAILURES \(failures)")
        exit(failures == 0 ? 0 : 1)
    }
}
