import AppKit

/// 地址框的补全、右键菜单与编辑态菜单：与 MacBrowserControls 同职责拆分。
/// 编辑态（field editor 是 NSTextView）会用自己的 `menu`，所以「更多」入口要在
/// 编辑菜单里也补一份，同时保留系统默认的复制/粘贴等项；键盘入口是 ⌘⇧D。
///
/// 协议一致性必须在这个 extension 里声明：@objc 协议的实现如果和 `class` 声明不在
/// 同一文件，运行时不认，NSComboBox 会报「Illegal data source」。
extension MacBrowserControls: NSComboBoxDataSource, NSComboBoxDelegate {
    /// 菜单两项：打开 popover、历史异常原文（异常时才有）。不发明新交互。
    func buildAddressMenu() {
        let alert = Self.historyAlert(historyStatus.stringValue)
        // 菜单实例复用，只重建条目，避免同一菜单项被登记进第二个菜单。
        addressMenu.removeAllItems()
        detailsMenuItem.title = alert.map { Self.detailsItemTitle + "（\($0)）" } ?? Self.detailsItemTitle
        detailsMenuItem.target = self
        detailsMenuItem.action = #selector(showDetailsFromMenu)
        addressMenu.addItem(detailsMenuItem)
        if let alert {
            let status = NSMenuItem(title: alert, action: nil, keyEquivalent: "")
            status.isEnabled = false
            addressMenu.addItem(status)
        }
        address.menu = addressMenu
        buildEditingMenu()
    }

    /// 编辑态兜底菜单：系统默认编辑项（撤销/剪切/复制/粘贴/全选）+「更多」。
    /// field editor 自带的菜单正常时优先，这里只在它没有菜单时顶上。
    func buildEditingMenu() {
        addressEditingMenu.removeAllItems()
        let details = NSMenuItem(title: Self.detailsItemTitle,
                                 action: #selector(showDetailsFromMenu), keyEquivalent: "")
        details.target = self
        addressEditingMenu.addItem(details)
        addressEditingMenu.addItem(.separator())
        for (title, selector, key) in [("撤销", "undo:", "z"), ("重做", "redo:", "Z"),
                                       ("剪切", "cut:", "x"), ("复制", "copy:", "c"),
                                       ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a")] {
            addressEditingMenu.addItem(NSMenuItem(title: title, action: Selector(selector), keyEquivalent: key))
        }
    }

    /// 进入编辑时把「更多」挂到 field editor 自己的菜单上；系统默认项一条不动。
    /// field editor 是复用的，退出编辑要摘掉，恢复成它原本的菜单。
    func installEditingMenu(on editor: NSTextView) {
        guard let menu = editor.menu else { editor.menu = addressEditingMenu; return }
        guard !menu.items.contains(where: { $0.action == #selector(showDetailsFromMenu) }) else { return }
        let details = NSMenuItem(title: Self.detailsItemTitle,
                                 action: #selector(showDetailsFromMenu), keyEquivalent: "")
        details.target = self
        menu.insertItem(details, at: 0)
        menu.insertItem(.separator(), at: 1)
        editor.menu = menu
    }

    /// 退出编辑：只摘自己插进去的「更多」+ 分隔线，其余编辑项原样留下。
    func uninstallEditingMenu(from editor: NSTextView) {
        guard let menu = editor.menu else { return }
        if menu === addressEditingMenu { editor.menu = nil; return }
        let stale = menu.items.filter { $0.action == #selector(showDetailsFromMenu) }
        guard !stale.isEmpty else { return }
        for item in stale { menu.removeItem(item) }
        if let first = menu.items.first, first.isSeparatorItem { menu.removeItem(first) }
    }

    // MARK: 地址补全

    func matches() -> [ChromeHistoryEntry] { visibleSuggestions }
    func numberOfItems(in comboBox: NSComboBox) -> Int { matches().count }
    func comboBox(_ comboBox: NSComboBox, objectValueForItemAt index: Int) -> Any? {
        let items = matches()
        guard items.indices.contains(index) else { return nil }
        return items[index].url.absoluteString
    }
    func comboBox(_ comboBox: NSComboBox, completedString string: String) -> String? {
        suggestions?(string).first { $0.url.absoluteString.lowercased().hasPrefix(string.lowercased()) }?.url.absoluteString
    }
    func comboBoxWillPopUp(_ notification: Notification) {
        dismissSuggestions()
        nativeMenuOpen = true
        visibleSuggestions = suggestions?(address.stringValue) ?? []
        address.reloadData()
    }
    func comboBoxWillDismiss(_ notification: Notification) { nativeMenuOpen = false }
    func controlTextDidChange(_ obj: Notification) { refreshSuggestions() }

    func controlTextDidBeginEditing(_ obj: Notification) {
        guard let editor = (obj.userInfo?["NSFieldEditor"] as? NSTextView)
            ?? (address.currentEditor() as? NSTextView) else { return }
        installEditingMenu(on: editor)
    }

    func comboBoxSelectionDidChange(_ notification: Notification) {
        dismissSuggestions()
        let items = matches(), index = address.indexOfSelectedItem
        guard items.indices.contains(index) else { return }
        let url = items[index].url
        address.stringValue = url.absoluteString
        visit?(url)
    }

    var addressHasFocus: Bool {
        if let suggestionFocusOverride { return suggestionFocusOverride() }
        guard let window = address.window, window.isKeyWindow, let editor = address.currentEditor() else { return false }
        return window.firstResponder === editor && !isHiddenOrHasHiddenAncestor
    }

    func refreshSuggestions() {
        let text = address.currentEditor()?.string ?? address.stringValue
        visibleSuggestions = suggestions?(text) ?? []
        address.reloadData()
        suggestionPanel.update(visibleSuggestions)
        guard addressHasFocus, !nativeMenuOpen, !text.isEmpty, !visibleSuggestions.isEmpty else {
            dismissSuggestions(); return
        }
        suggesting = true
        if let suggestionPresentation { suggestionPresentation(visibleSuggestions) }
        else { suggestionPanel.show(relativeTo: address) }
    }

    @discardableResult
    func dismissSuggestions() -> Bool {
        let wasSuggesting = suggesting
        suggesting = false
        suggestionPanel.hide()
        return wasSuggesting
    }

    func controlTextDidEndEditing(_ obj: Notification) {
        guard let editor = (obj.userInfo?["NSFieldEditor"] as? NSTextView)
            ?? (address.currentEditor() as? NSTextView) else { dismissSuggestions(); return }
        uninstallEditingMenu(from: editor)
        dismissSuggestions()
    }
    override func viewDidHide() { super.viewDidHide(); dismissSuggestions() }
    override func viewWillMove(toWindow newWindow: NSWindow?) {
        details.performClose(nil)
        dismissSuggestions()
        super.viewWillMove(toWindow: newWindow)
    }
    func control(_ control: NSControl, textView: NSTextView, doCommandBy commandSelector: Selector) -> Bool {
        guard control === address, suggesting, addressHasFocus else { return false }
        switch NSStringFromSelector(commandSelector) {
        case "moveDown:": suggestionPanel.moveSelection(1)
        case "moveUp:": suggestionPanel.moveSelection(-1)
        case "insertNewline:": return suggestionPanel.chooseSelected()
        case "cancelOperation:": dismissSuggestions()
        default: return false
        }
        return true
    }
}
