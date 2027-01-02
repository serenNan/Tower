import AppKit

/// Chrome 书签栏的镜子：只读 Chrome 自己存的那份，在 Chrome 里改了这里跟着变；每家公司的空间都显示。
final class MacSyncedBookmarks: NSView {
    /// Chrome 存的一条；文件夹才有 children。
    private struct Entry: Decodable {
        let name: String
        let url: String?
        let children: [Entry]?
        var label: String { name.isEmpty ? (url ?? "文件夹") : name }
        var page: URL? { url.flatMap(BrowserURL.webURL) }
    }
    private struct Saved: Decodable {
        struct Roots: Decodable {
            let bar: Entry
            enum CodingKeys: String, CodingKey { case bar = "bookmark_bar" }
        }
        let roots: Roots
    }

    /// 跟着哪个文件；没设就不显示。
    var file: URL? { didSet { modified = nil; refresh() } }
    var visit: ((URL) -> Void)?
    private var entries: [Entry] = []
    private var buttons: [NSButton] = []
    private let overflow = NSPopUpButton(frame: .zero, pullsDown: true)
    private var modified: Date?
    private var refreshTimer: Timer?
    override var intrinsicContentSize: NSSize { NSSize(width: NSView.noIntrinsicMetric, height: 28) }

    override init(frame: NSRect) {
        super.init(frame: frame)
        setAccessibilityLabel("Chrome 书签栏")
        toolTip = "Chrome 的书签栏：在 Chrome 里改，这里自动跟上"
        overflow.bezelStyle = .recessed
        overflow.setAccessibilityLabel("更多书签")
        addSubview(overflow)
        isHidden = true
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        refreshTimer?.invalidate()
        refreshTimer = nil
        guard window != nil else { return }
        refresh()
        refreshTimer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] timer in
            MainActor.assumeIsolated {
                guard let self else { timer.invalidate(); return }
                if self.window?.isVisible == true { self.refresh() }
            }
        }
    }

    /// 改动时间没变就不读；没读成的（Chrome 正在写）留着上一次的，下回再看。
    func refresh() {
        guard let file, let date = (try? FileManager.default.attributesOfItem(atPath: file.path))?[.modificationDate] as? Date else {
            modified = nil
            show([])
            return
        }
        guard date != modified, let data = try? Data(contentsOf: file), let saved = try? JSONDecoder().decode(Saved.self, from: data) else { return }
        modified = date
        show(saved.roots.bar.children ?? [])
    }

    private func show(_ latest: [Entry]) {
        entries = latest
        isHidden = latest.isEmpty
        buttons.forEach { $0.removeFromSuperview() }
        buttons = latest.enumerated().map { index, entry in
            let button = NSButton(title: entry.label, target: self, action: #selector(openBookmark(_:)))
            button.tag = index
            button.font = .systemFont(ofSize: 12)
            button.bezelStyle = .recessed
            button.cell?.lineBreakMode = .byTruncatingTail
            button.image = NSImage(systemSymbolName: entry.children == nil ? "globe" : "folder", accessibilityDescription: nil)
            button.imagePosition = .imageLeading
            button.toolTip = entry.url ?? entry.name
            button.isEnabled = entry.children != nil || entry.page != nil
            addSubview(button)
            return button
        }
        needsLayout = true
    }

    private func dropdown(_ entries: [Entry]) -> NSMenu {
        let menu = NSMenu()
        // 下拉按钮会给没有动作的条目补一个自己的，按动作判断能不能点就不准，所以自己定。
        menu.autoenablesItems = false
        for entry in entries {
            let item = menu.addItem(withTitle: entry.label, action: nil, keyEquivalent: "")
            if let children = entry.children { item.submenu = dropdown(children) }
            else if let page = entry.page {
                item.target = self
                item.action = #selector(openItem(_:))
                item.representedObject = page
            } else { item.isEnabled = false }
        }
        if entries.isEmpty { menu.addItem(withTitle: "空文件夹", action: nil, keyEquivalent: "").isEnabled = false }
        return menu
    }

    @objc private func openItem(_ sender: NSMenuItem) { (sender.representedObject as? URL).map { visit?($0) } }

    @objc private func openBookmark(_ sender: NSButton) {
        guard entries.indices.contains(sender.tag) else { return }
        guard let children = entries[sender.tag].children else {
            entries[sender.tag].page.map { visit?($0) }
            return
        }
        dropdown(children).popUp(positioning: nil, at: NSPoint(x: 0, y: sender.isFlipped ? sender.bounds.height : 0), in: sender)
    }

    override func layout() {
        super.layout()
        let widths = buttons.map { Double(min(170, max(32, $0.fittingSize.width))) }
        let result = BrowserBookmarkLayout.calculate(widths: widths, available: bounds.width, overflowWidth: 26)
        var x: CGFloat = 0
        for (index, button) in buttons.enumerated() {
            button.isHidden = index >= result.visibleCount
            button.frame = NSRect(x: x, y: 0, width: widths[index], height: bounds.height)
            x += widths[index] + 6
        }
        overflow.isHidden = result.hiddenIndices.isEmpty
        guard !overflow.isHidden else { return }
        overflow.frame = NSRect(x: max(0, bounds.width-26), y: 0, width: min(26,bounds.width), height: bounds.height)
        let menu = dropdown(result.hiddenIndices.map { entries[$0] })
        menu.insertItem(withTitle: "»", action: nil, keyEquivalent: "", at: 0)
        overflow.menu = menu
    }
}
