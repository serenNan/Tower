struct BrowserShortcutModifiers: OptionSet {
    let rawValue: UInt
    static let command = Self(rawValue: 1 << 0)
    static let control = Self(rawValue: 1 << 1)
    static let shift = Self(rawValue: 1 << 2)
    static let option = Self(rawValue: 1 << 3)
}

enum BrowserShortcutAction: Equatable {
    case newTab, closeTab, selectTab(Int), lastTab, nextTab, previousTab
    case reload, back, forward, focusAddress, find, zoomIn, zoomOut, resetZoom
    case details
}

enum BrowserShortcut {
    static func action(key: String, keyCode: UInt16? = nil, modifiers: BrowserShortcutModifiers) -> BrowserShortcutAction? {
        if key == "\t" || keyCode == 48 {
            if modifiers == .control { return .nextTab }
            if modifiers == [.control, .shift] { return .previousTab }
            return nil
        }
        if modifiers == [.command, .shift], key == "=" || key == "+" { return .zoomIn }
        // ⌘⇧D 打开「更多」popover（地址框右键菜单同入口），其它修饰组合不认。
        if modifiers == [.command, .shift], key.lowercased() == "d" { return .details }
        guard modifiers == .command else { return nil }
        switch key.lowercased() {
        case "t": return .newTab
        case "w": return .closeTab
        case "1"..."8": return Int(key).map { .selectTab($0 - 1) }
        case "9": return .lastTab
        case "r": return .reload
        case "[": return .back
        case "]": return .forward
        case "l": return .focusAddress
        case "f": return .find
        case "+", "=": return .zoomIn
        case "-": return .zoomOut
        case "0": return .resetZoom
        default: return nil
        }
    }
}
