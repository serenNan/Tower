import Foundation

/// 真实按键的协议参数。只放行导航类按键和全选、撤销；剪贴板组合键会改用户的剪贴板，一律不支持。
struct BrowserAgentKeys {
    let key: String
    let code: String
    let number: Int
    var text: String?
    var modifiers = 0
    var commands: [String] = []

    private static let named: [String: (String, String, Int, String?)] = [
        "enter": ("Enter", "Enter", 13, "\r"), "tab": ("Tab", "Tab", 9, nil), "escape": ("Escape", "Escape", 27, nil),
        "backspace": ("Backspace", "Backspace", 8, nil), "delete": ("Delete", "Delete", 46, nil), "space": (" ", "Space", 32, " "),
        "arrowup": ("ArrowUp", "ArrowUp", 38, nil), "arrowdown": ("ArrowDown", "ArrowDown", 40, nil),
        "arrowleft": ("ArrowLeft", "ArrowLeft", 37, nil), "arrowright": ("ArrowRight", "ArrowRight", 39, nil),
        "home": ("Home", "Home", 36, nil), "end": ("End", "End", 35, nil),
        "pageup": ("PageUp", "PageUp", 33, nil), "pagedown": ("PageDown", "PageDown", 34, nil),
    ]
    private static let aliases = ["esc": "escape", "return": "enter", "up": "arrowup", "down": "arrowdown", "left": "arrowleft", "right": "arrowright"]
    private static let bits = ["alt": 1, "option": 1, "control": 2, "ctrl": 2, "meta": 4, "command": 4, "cmd": 4, "shift": 8]
    private static let punctuation: [Character: (String, Int)] = [
        " ": ("Space", 32), ".": ("Period", 190), ",": ("Comma", 188), "-": ("Minus", 189), "/": ("Slash", 191),
        ";": ("Semicolon", 186), "=": ("Equal", 187), "'": ("Quote", 222), "[": ("BracketLeft", 219), "]": ("BracketRight", 221),
    ]

    /// 对内容的影响：Tab、Escape 不改；Enter 在多行框里是换行；其余都可能改（方向键会调数字）。
    var mode: String { ["Tab", "Escape"].contains(key) ? "none" : key == "Enter" ? "enter" : "edit" }

    static func parse(_ text: String) -> Self? {
        var parts = text.lowercased().split(separator: "+", omittingEmptySubsequences: false).map(String.init)
        guard let last = parts.popLast() else { return nil }
        var modifiers = 0
        for part in parts { guard let bit = bits[part] else { return nil }; modifiers |= bit }
        if let (key, code, number, value) = named[aliases[last] ?? last] {
            return Self(key: key, code: code, number: number, text: modifiers & 7 == 0 ? value : nil, modifiers: modifiers)
        }
        // Mac 的全选是 Command+A；写成 Ctrl+A 多半是同一个意思，按全选处理，免得变成移动光标。
        guard modifiers == 4 || modifiers == 2, let command = ["a": "selectAll", "z": "undo"][last] else { return nil }
        return Self(key: last, code: "Key" + last.uppercased(), number: last == "a" ? 65 : 90, modifiers: 4, commands: [command])
    }

    /// 单个字符的按键；中文等没有对应按键的返回 nil，由调用方改用插入文本。
    static func character(_ value: Character) -> Self? {
        guard let ascii = value.asciiValue, (32...126).contains(ascii) else { return nil }
        let text = String(value)
        if value.isNumber { return Self(key: text, code: "Digit" + text, number: Int(ascii), text: text) }
        if value.isLetter {
            let upper = text.uppercased()
            return Self(key: text, code: "Key" + upper, number: Int(Character(upper).asciiValue!), text: text, modifiers: value.isUppercase ? 8 : 0)
        }
        let known = punctuation[value]
        return Self(key: text, code: known?.0 ?? "", number: known?.1 ?? 0, text: text)
    }

    func event(down: Bool) -> [String: Any] {
        var out: [String: Any] = ["type": down ? (text == nil ? "rawKeyDown" : "keyDown") : "keyUp", "key": key, "code": code,
                                  "windowsVirtualKeyCode": number, "modifiers": modifiers]
        if down, let text { out["text"] = text; out["unmodifiedText"] = text }
        if down, !commands.isEmpty { out["commands"] = commands }
        return out
    }
}
