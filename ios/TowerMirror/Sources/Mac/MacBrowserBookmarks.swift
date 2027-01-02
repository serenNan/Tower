import AppKit

/// 公司站点与收藏共用一排；只给可见书签分配 frame，其余始终可从 » 打开。
final class MacBrowserBookmarks: NSView {
    private struct Item {
        let title: String
        let url: URL
        let removable: Bool
    }

    var visit: ((URL) -> Void)?
    var remove: ((URL) -> Void)?
    private var sites: [TenantSite] = []
    private var favorites: [BrowserFavorite] = []
    private var items: [Item] = []
    private var buttons: [NSButton] = []
    private var widths: [Double] = []
    let overflow = NSPopUpButton(frame: .zero, pullsDown: true)

    override init(frame: NSRect) {
        super.init(frame: frame)
        setAccessibilityLabel("浏览器书签栏")
        overflow.setAccessibilityLabel("更多书签")
        overflow.toolTip = "更多书签"
        overflow.bezelStyle = .texturedRounded
        addSubview(overflow)
    }

    required init?(coder: NSCoder) { fatalError() }
    override var intrinsicContentSize: NSSize { NSSize(width: NSView.noIntrinsicMetric, height: 28) }

    func showSites(_ sites: [TenantSite]) { self.sites = sites; rebuild() }
    func showFavorites(_ favorites: [BrowserFavorite]) { self.favorites = favorites; rebuild() }

    private func rebuild() {
        buttons.forEach { $0.removeFromSuperview() }
        items = sites.map { Item(title: $0.title, url: $0.url, removable: false) }
            + favorites.map { Item(title: $0.title, url: $0.url, removable: true) }
        buttons = items.enumerated().map { index, item in
            let button = NSButton(title: item.title, target: self, action: #selector(openButton(_:)))
            button.bezelStyle = .recessed
            button.font = .systemFont(ofSize: 12)
            button.cell?.lineBreakMode = .byTruncatingTail
            button.toolTip = item.title + "\n" + item.url.absoluteString
            button.setAccessibilityLabel(item.title)
            button.tag = index
            if item.removable { button.menu = favoriteMenu(item) }
            addSubview(button)
            return button
        }
        widths = buttons.map { Double(min(180, max(28, $0.fittingSize.width))) }
        needsLayout = true
    }

    override func layout() {
        super.layout()
        let result = BrowserBookmarkLayout.calculate(widths: widths, available: Double(bounds.width), overflowWidth: 26)
        var x: CGFloat = 0
        for (index, button) in buttons.enumerated() {
            button.isHidden = index >= result.visibleCount
            if !button.isHidden {
                button.frame = NSRect(x: x, y: 0, width: widths[index], height: 28)
                x += CGFloat(widths[index]) + 6
            }
        }
        overflow.isHidden = result.hiddenIndices.isEmpty
        overflow.frame = NSRect(x: max(0, bounds.width - 26), y: 0, width: min(26, bounds.width), height: 28)
        let menu = NSMenu()
        menu.addItem(withTitle: "»", action: nil, keyEquivalent: "")
        for index in result.hiddenIndices {
            let item = items[index]
            let command = NSMenuItem(title: item.title, action: item.removable ? nil : #selector(openSite(_:)), keyEquivalent: "")
            command.target = self
            command.representedObject = item.url
            if item.removable { command.submenu = favoriteMenu(item) }
            menu.addItem(command)
        }
        overflow.menu = menu
        overflow.selectItem(at: 0)
    }

    private func favoriteMenu(_ item: Item) -> NSMenu {
        let menu = NSMenu()
        for (title, action) in [("打开", #selector(openSite(_:))), ("删除常用站", #selector(removeSite(_:)))] {
            let command = NSMenuItem(title: title, action: action, keyEquivalent: "")
            command.target = self
            command.representedObject = item.url
            menu.addItem(command)
        }
        return menu
    }

    @objc private func openButton(_ sender: NSButton) {
        guard items.indices.contains(sender.tag) else { return }
        visit?(items[sender.tag].url)
    }
    @objc private func openSite(_ sender: NSMenuItem) {
        if let url = sender.representedObject as? URL { visit?(url) }
    }
    @objc private func removeSite(_ sender: NSMenuItem) {
        if let url = sender.representedObject as? URL { remove?(url) }
    }
}
