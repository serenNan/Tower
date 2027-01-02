import AppKit

/// 「更多」popover 的布局与行构造；与 MacBrowserControls 属同一控件职责拆分。
extension MacBrowserControls {
    /// 「更多」popover 的内容：公司/账号行（含账号文件与历史目录）、常用站、历史详情。
    func configureDetails() {
        companies.target = self
        companies.action = #selector(selectCompany)
        companies.setAccessibilityLabel("浏览器客户")
        accounts.target = self
        accounts.action = #selector(selectAccount)
        accounts.setAccessibilityLabel("8090 登录账号")
        configure(accountFile, symbol: "doc", title: "重新选择账号文件", action: #selector(selectAccountsFile))
        configure(historyFile, symbol: "clock", title: "重新选择 Chrome 历史目录", action: #selector(selectHistoryDirectory))
        // 先建行再激活跨视图约束：两者必须先有共同祖先。
        #if TOWER_CHROMIUM
        configure(siteLogin, symbol: "key", title: "存这个网站的账号，给会话 AI 登录用", action: #selector(editSiteLogin))
        let tenantRow = row([accounts, siteLogin, accountFile, historyFile], spacing: 6)
        #else
        let tenantRow = row([accounts, accountFile, historyFile], spacing: 6)
        #endif
        // 比例分配会按最长菜单项约束整排宽度；允许下拉标题截断，菜单仍保留全文。
        for popup in [companies, accounts] {
            popup.cell?.lineBreakMode = .byTruncatingTail
            // 低于 fittingSizeCompression(50)，避免最长菜单项成为分栏的最小宽度。
            popup.setContentCompressionResistancePriority(.init(1), for: .horizontal)
            popup.setContentHuggingPriority(.init(1), for: .horizontal)
            popup.widthAnchor.constraint(greaterThanOrEqualToConstant: 60).isActive = true
        }
        // 宽面板给足 100，放得下「选择客户」；窄面板先缩它，位置让给地址栏。
        // 两条都低于 fittingSizeCompression(50)，不抬高面板的最小宽度。
        let full = companies.widthAnchor.constraint(equalToConstant: 100)
        full.priority = .init(20)
        let roomy = address.widthAnchor.constraint(greaterThanOrEqualToConstant: 200)
        roomy.priority = .init(30)
        NSLayoutConstraint.activate([companies.widthAnchor.constraint(greaterThanOrEqualToConstant: 64), full, roomy])
        let favorites = row([bookmarks, add, external], spacing: 6)
        bookmarks.setContentHuggingPriority(.init(1), for: .horizontal)
        detailsStack.orientation = .vertical
        detailsStack.alignment = .leading
        detailsStack.spacing = 6
        let inset: CGFloat = 10
        detailsStack.edgeInsets = NSEdgeInsets(top: inset, left: inset, bottom: inset, right: inset)
        detailsStack.setViews([tenantRow, favorites, historyStatus], in: .leading)
        #if TOWER_CHROMIUM
        chromeLogins.target = self
        chromeLogins.action = #selector(bringChromeLogins)
        chromeLogins.isHidden = true
        detailsStack.insertView(chromeLogins, at: 2, in: .leading)
        #endif
        detailsStack.translatesAutoresizingMaskIntoConstraints = false
        detailsContent.addSubview(detailsStack)
        NSLayoutConstraint.activate([
            detailsStack.topAnchor.constraint(equalTo: detailsContent.topAnchor),
            detailsStack.leadingAnchor.constraint(equalTo: detailsContent.leadingAnchor),
            detailsStack.trailingAnchor.constraint(equalTo: detailsContent.trailingAnchor),
            detailsContent.widthAnchor.constraint(equalToConstant: Self.detailsWidth),
            tenantRow.widthAnchor.constraint(equalTo: detailsStack.widthAnchor, constant: -2 * inset),
            favorites.widthAnchor.constraint(equalTo: detailsStack.widthAnchor, constant: -2 * inset),
            favorites.heightAnchor.constraint(equalToConstant: 28),
            historyStatus.widthAnchor.constraint(equalTo: detailsStack.widthAnchor, constant: -2 * inset),
            bookmarks.widthAnchor.constraint(greaterThanOrEqualToConstant: 60),
        ])
        let controller = NSViewController()
        controller.view = detailsContent
        details.contentViewController = controller
        details.behavior = .transient
        details.animates = false
        details.contentSize = NSSize(width: Self.detailsWidth, height: 96)
        detailsContent.frame = NSRect(x: 0, y: 0, width: Self.detailsWidth, height: 96)
        detailsContent.layoutSubtreeIfNeeded()
    }

    /// 内容变化后同步 popover 尺寸；宽度固定 340，高度取下限 60 与内容实际高度较大者。
    /// 无论是否展开都同步：展开中立刻跟着长/收，收起时也备好下次弹出的尺寸，不残留旧高度。
    func syncDetailsSize() {
        detailsContent.layoutSubtreeIfNeeded()
        applyDetailsSize(max(60, detailsStack.fittingSize.height))
    }

    func applyDetailsSize(_ height: CGFloat) {
        details.contentSize = NSSize(width: Self.detailsWidth, height: height)
        // 只改大小：位置由弹层自己摆，归零会让内容偏到圆角外面。
        detailsContent.setFrameSize(NSSize(width: Self.detailsWidth, height: height))
        detailsContent.layoutSubtreeIfNeeded()
    }


}
