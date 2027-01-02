import AppKit
import WebKit

/// 复用主镜像的视图，浮窗与分栏共享已加载的页面和编辑中的草稿。
@MainActor
final class MacSessionFloat: NSObject, NSWindowDelegate {
    let surface = NSView()
    let button = NSButton(title: "会话", target: nil, action: nil)
    private let picker = NSButton()
    private var panel: NSPanel?
    var isPresentingChat: Bool { panel?.contentView === surface }
    var hostHidden = false
    private var openPanes: Set<String> = []
    var fullPanes: Set<String> = []
    private weak var controller: MacWebController?

    func install(in controller: MacWebController) {
        self.controller = controller
        button.target = self
        button.action = #selector(toggle)
        button.toolTip = "打开或收起当前会话浮窗"
        picker.image = NSImage(systemSymbolName: "line.3.horizontal.circle", accessibilityDescription: "切换会话")
        picker.imagePosition = .imageOnly
        picker.isBordered = false
        picker.setAccessibilityLabel("切换会话")
        picker.toolTip = "切换会话"
        picker.target = self
        picker.action = #selector(showSessionMenu)
        dock()
    }

    private func dock() {
        guard let host = controller?.mainContent.view, surface.superview !== host else { return }
        surface.removeFromSuperview()
        surface.frame = host.bounds
        surface.autoresizingMask = [.width, .height]
        host.addSubview(surface)
    }

    @objc private func showSessionMenu() {
        guard let c = controller, let url = c.webView.url, c.trustedMirror(url),
              let pane = BrowserURL.pane(url), pane == c.browser.pane else { return }
        let read = "Array.from(document.querySelectorAll('#sidelist a[data-pid]'), a => [a.dataset.pid, a.querySelector('.nm')?.textContent || a.dataset.pid])"
        c.webView.evaluateJavaScript(read) { [weak self, weak c] value, _ in
            guard let self, let c, c.webView.url == url, c.browser.pane == pane,
                  c.browserFullWindow, !c.model.locked, self.picker.window != nil else { return }
            let menu = self.sessionMenu(rows: value as? [[String]] ?? [], pane: pane)
            menu.popUp(positioning: nil, at: NSPoint(x: 0, y: self.picker.isFlipped ? self.picker.bounds.maxY : 0),
                       in: self.picker)
        }
    }

    func sessionMenu(rows: [[String]], pane: String) -> NSMenu {
        let menu = NSMenu()
        for row in rows where row.count == 2 {
            let item = menu.addItem(withTitle: row[1], action: #selector(selectSession(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = [pane, row[0]]
            item.state = row[0] == pane ? .on : .off
        }
        return menu
    }

    @objc private func selectSession(_ item: NSMenuItem) {
        guard let pair = item.representedObject as? [String], pair.count == 2, pair[0] != pair[1],
              let c = controller, !c.model.locked, let url = c.webView.url, c.trustedMirror(url),
              BrowserURL.pane(url) == pair[0] else { return }
        c.webView.callAsyncJavaScript("""
            if (document.querySelector('#main')?.dataset.pid !== source) return;
            Array.from(document.querySelectorAll('#sidelist a[data-pid]')).find(a => a.dataset.pid === target)?.click();
            """, arguments: ["source": pair[0], "target": pair[1]], in: nil, in: .page, completionHandler: nil)
    }

    @objc private func toggle() {
        guard let pane = controller?.browser.pane else { return }
        if !openPanes.insert(pane).inserted { openPanes.remove(pane) }
        refresh()
    }

    func refresh() {
        guard let controller else { return }
        let full = controller.browserVisible && controller.browserFullWindow
        if full, button.superview == nil,
           let header = controller.browser.controls.tabBar.superview as? NSStackView {
            header.insertArrangedSubview(picker, at: 0)
            header.insertArrangedSubview(button, at: 1)
        } else if !full, button.superview != nil {
            (button.superview as? NSStackView)?.removeArrangedSubview(button)
            button.removeFromSuperview()
            (picker.superview as? NSStackView)?.removeArrangedSubview(picker)
            picker.removeFromSuperview()
        }
        guard full, !hostHidden, !controller.model.locked, let parent = controller.view.window, let pane = controller.browser.pane,
              openPanes.contains(pane) else { dismiss(); return }
        if panel?.parent === parent { return }
        let window = panel ?? makePanel(parent: parent)
        panel = window
        surface.removeFromSuperview()
        window.contentView = surface
        controller.syncBrowserPageLayout()
        parent.addChildWindow(window, ordered: .above)
        window.makeKeyAndOrderFront(nil)
    }

    func dismiss() {
        guard let window = panel, window.contentView === surface else { return }
        window.parent?.removeChildWindow(window)
        window.orderOut(nil)
        window.contentView = nil
        dock()
        controller?.syncBrowserPageLayout()
    }

    private func makePanel(parent: NSWindow) -> NSPanel {
        let window = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 560, height: 450),
                             styleMask: [.titled, .closable, .resizable, .utilityWindow],
                             backing: .buffered, defer: false)
        window.title = "会话"
        window.minSize = NSSize(width: 340, height: 260)
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.setFrameTopLeftPoint(NSPoint(x: parent.frame.minX + 16, y: parent.frame.maxY - 52))
        return window
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if let pane = controller?.browser.pane { openPanes.remove(pane) }
        dismiss()
        controller?.view.window?.makeKey()
        return false
    }
}
