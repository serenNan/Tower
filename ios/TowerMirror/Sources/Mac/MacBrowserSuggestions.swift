import AppKit

/// 子窗口只展示候选，不成为 key；键盘继续由原地址 editor 处理。
@MainActor
final class MacBrowserSuggestions: NSObject {
    let window = BrowserSuggestionWindow(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
                                          backing: .buffered, defer: false)
    var onChoose: ((ChromeHistoryEntry) -> Void)?
    var onHide: (() -> Void)?
    private var entries: [ChromeHistoryEntry] = []
    private var buttons: [NSButton] = []
    private var selected = -1
    private var observers: [NSObjectProtocol] = []

    override init() {
        super.init()
        window.isReleasedWhenClosed = false
        window.level = .popUpMenu
        window.hidesOnDeactivate = true
        window.hasShadow = true
        window.backgroundColor = .windowBackgroundColor
        window.contentView = NSView()
    }

    deinit { observers.forEach { NotificationCenter.default.removeObserver($0) } }

    func update(_ entries: [ChromeHistoryEntry]) {
        self.entries = Array(entries.prefix(12))
        selected = -1
        buttons.forEach { $0.removeFromSuperview() }
        buttons = self.entries.enumerated().map { index, entry in
            let label = entry.title.isEmpty ? entry.url.absoluteString : entry.title + " · " + entry.url.absoluteString
            let button = NSButton(title: label, target: self, action: #selector(pick(_:)))
            button.isBordered = false
            button.alignment = .left
            button.font = .systemFont(ofSize: 12)
            button.cell?.lineBreakMode = .byTruncatingTail
            button.toolTip = label
            button.tag = index
            window.contentView?.addSubview(button)
            return button
        }
    }

    @discardableResult
    func prepare(relativeTo anchor: NSView) -> Bool {
        guard !entries.isEmpty, let parent = anchor.window else { hide(); return false }
        let rect = parent.convertToScreen(anchor.convert(anchor.bounds, to: nil))
        let width = max(220, min(520, rect.width))
        let height = CGFloat(entries.count) * 26 + 8
        var x = rect.minX
        if let screen = parent.screen { x = max(screen.visibleFrame.minX, min(x, screen.visibleFrame.maxX - width)) }
        window.setFrame(NSRect(x: x, y: rect.minY - height - 2, width: width, height: height), display: false)
        for (index, button) in buttons.enumerated() {
            button.frame = NSRect(x: 6, y: height - CGFloat(index + 1) * 26 - 4, width: width - 12, height: 26)
        }
        if window.parent !== parent {
            window.parent?.removeChildWindow(window)
            parent.addChildWindow(window, ordered: .above)
            observers.forEach { NotificationCenter.default.removeObserver($0) }
            observers = [NSWindow.didResignKeyNotification, NSWindow.willCloseNotification,
                         NSWindow.didMiniaturizeNotification].map { name in
                NotificationCenter.default.addObserver(forName: name, object: parent, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.hide() }
                }
            }
        }
        return true
    }

    func show(relativeTo anchor: NSView) {
        guard prepare(relativeTo: anchor) else { return }
        window.orderFront(nil)
    }

    func hide() {
        window.orderOut(nil)
        window.parent?.removeChildWindow(window)
        observers.forEach { NotificationCenter.default.removeObserver($0) }
        observers.removeAll()
        onHide?()
    }

    func moveSelection(_ delta: Int) {
        guard !entries.isEmpty else { return }
        selected = selected < 0 ? (delta > 0 ? 0 : entries.count - 1)
            : (selected + delta + entries.count) % entries.count
        for (index, button) in buttons.enumerated() {
            button.contentTintColor = index == selected ? .controlAccentColor : .labelColor
        }
    }

    @discardableResult
    func chooseSelected() -> Bool {
        guard entries.indices.contains(selected) else { return false }
        let entry = entries[selected]
        hide()
        onChoose?(entry)
        return true
    }

    @objc private func pick(_ sender: NSButton) { selected = sender.tag; chooseSelected() }
}

final class BrowserSuggestionWindow: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}
