import AppKit

/// 镜像页主题在原生侧的值对象：只做解析与安全回落，不含视图样式（样式在 MacBrowserControls+Theme）。
struct ThemeTokens: Equatable {
    enum Scheme: String { case light, dark }

    var scheme: Scheme
    var skin: String
    var palette: String
    var bg: NSColor
    var card: NSColor
    var sunk: NSColor
    var fg: NSColor
    var mute: NSColor
    var faint: NSColor
    var line: NSColor
    var accent: NSColor
    var accentSoft: NSColor
    var selection: NSColor
    /// 系统自带的按钮、下拉框、弹层只分深浅，用这个跟上 Tower：系统浅色、Tower 深色时，黑字才不会落在黑底上。
    var appearance: NSAppearance? { NSAppearance(named: scheme == .dark ? .darkAqua : .aqua) }

    /// 与注入脚本的 token 名一一对应（顺序即上报顺序）。
    static let keys = [(field: "bg", css: "--bg"), ("card", "--card"), ("sunk", "--sunk"), ("fg", "--fg"),
                       ("mute", "--mute"), ("faint", "--faint"), ("line", "--line"), ("acc", "--acc"),
                       ("acc-soft", "--acc-soft"), ("sel", "--sel")]

    /// scheme 非法或缺 tokens 一律拒绝（交调用方回落系统语义色）；
    /// 单个字段不可解析时用**当前 scheme 的基线色**补齐，不沿用上一个主题，避免混搭。
    static func decode(_ body: [String: Any], systemScheme: Scheme) -> ThemeTokens? {
        guard let raw = body["scheme"] as? String, let scheme = Scheme(rawValue: raw) else { return nil }
        guard let tokens = body["tokens"] as? [String: Any], !tokens.isEmpty else { return nil }
        var parsed: [String: NSColor] = [:]
        for (field, _) in keys {
            if let css = tokens[field] as? String, let color = ThemeColor.parse(css) { parsed[field] = color }
        }
        guard !parsed.isEmpty else { return nil }
        let base = ThemeColors.fallback(scheme)
        func pick(_ field: String, _ fallback: NSColor) -> NSColor { parsed[field] ?? fallback }
        return ThemeTokens(
            scheme: scheme,
            skin: body["skin"] as? String ?? "",
            palette: body["palette"] as? String ?? "",
            bg: pick("bg", base.bg), card: pick("card", base.card), sunk: pick("sunk", base.sunk),
            fg: pick("fg", base.fg), mute: pick("mute", base.mute), faint: pick("faint", base.faint),
            line: pick("line", base.line), accent: pick("acc", base.accent),
            accentSoft: pick("acc-soft", base.accentSoft), selection: pick("sel", base.selection))
    }
}

/// CSS 颜色 → NSColor：只解析主题契约里会出现的形式（`#rgb`/`#rgba`/`#rrggbb`/`#rrggbbaa`、
/// `rgb()`/`rgba()`、`hsl()`/`hsla()`），纯算术，不走 HTML 渲染器。
/// 渲染器会把非法值当默认黑色（`rgb(999,0,0)`、`1`、`-webkit-link` 都"成功"）并丢掉 alpha=0，
/// 主题里一次误判就是整片黑底或文字消失，所以这里越界/缺单位/未知关键字一律 nil 交上层回落。
enum ThemeColor {
    private static var cache: [String: NSColor?] = [:]

    static func parse(_ css: String) -> NSColor? {
        let key = css.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !key.isEmpty else { return nil }
        if let hit = cache[key] { return hit }
        let color = decode(key)
        cache[key] = color
        return color
    }

    private static func decode(_ css: String) -> NSColor? {
        if css.hasPrefix("#") { return hex(css) }
        if let a = args(css, "rgba") { return rgba(a) }
        if let a = args(css, "rgb") { return rgba(a) }
        if let a = args(css, "hsla") { return hsla(a) }
        if let a = args(css, "hsl") { return hsla(a) }
        return nil
    }

    // MARK: hex

    private static func hex(_ css: String) -> NSColor? {
        let digits = Array(css.dropFirst())
        guard digits.allSatisfy({ $0.isHexDigit }) else { return nil }
        func channel(_ c: Character) -> Double { Double(Int(String(repeating: c, count: 2), radix: 16) ?? 0) / 255 }
        func pair(_ i: Int) -> Double { Double(Int(String(digits[i...i + 1]), radix: 16) ?? 0) / 255 }
        switch digits.count {
        case 3: return NSColor(srgbRed: channel(digits[0]), green: channel(digits[1]), blue: channel(digits[2]), alpha: 1)
        case 4: return NSColor(srgbRed: channel(digits[0]), green: channel(digits[1]), blue: channel(digits[2]),
                              alpha: channel(digits[3]))
        case 6: return NSColor(srgbRed: pair(0), green: pair(2), blue: pair(4), alpha: 1)
        case 8: return NSColor(srgbRed: pair(0), green: pair(2), blue: pair(4), alpha: pair(6))
        default: return nil
        }
    }

    // MARK: 函数式

    /// 取出参数：兼容旧式逗号与现代空格/斜杠；两种写法混用视为非法。
    private static func args(_ css: String, _ name: String) -> [String]? {
        let head = name + "("
        guard css.hasPrefix(head), css.hasSuffix(")") else { return nil }
        let inner = String(css.dropFirst(head.count).dropLast())
        let parts: [String]
        if inner.contains(",") {
            guard !inner.contains("/") else { return nil }
            parts = inner.split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) }
            guard parts.allSatisfy({ !$0.isEmpty && !$0.contains(" ") }) else { return nil }
        } else {
            guard !inner.trimmingCharacters(in: .whitespaces).hasSuffix("/") else { return nil }
            parts = inner.split(whereSeparator: { $0.isWhitespace || $0 == "/" }).map(String.init)
        }
        return (3...4).contains(parts.count) ? parts : nil
    }

    private static func rgba(_ parts: [String]) -> NSColor? {
        guard let r = channel(parts[0]), let g = channel(parts[1]), let b = channel(parts[2]),
              let a = parts.count == 4 ? alpha(parts[3]) : 1 else { return nil }
        return NSColor(srgbRed: r, green: g, blue: b, alpha: a)
    }

    private static func hsla(_ parts: [String]) -> NSColor? {
        guard let h = hue(parts[0]), let s = percent(parts[1]), let l = percent(parts[2]),
              let a = parts.count == 4 ? alpha(parts[3]) : 1 else { return nil }
        let c = (1 - abs(2 * l - 1)) * s
        let hp = h * 6
        let x = c * (1 - abs(hp.truncatingRemainder(dividingBy: 2) - 1))
        let (r, g, b): (Double, Double, Double)
        switch Int(hp) % 6 {
        case 0: (r, g, b) = (c, x, 0)
        case 1: (r, g, b) = (x, c, 0)
        case 2: (r, g, b) = (0, c, x)
        case 3: (r, g, b) = (0, x, c)
        case 4: (r, g, b) = (x, 0, c)
        default: (r, g, b) = (c, 0, x)
        }
        let m = l - c / 2
        return NSColor(srgbRed: r + m, green: g + m, blue: b + m, alpha: a)
    }

    // MARK: 数值

    private static func number(_ s: String) -> Double? {
        guard !s.isEmpty, let v = Double(s), v.isFinite else { return nil }
        return v
    }

    /// 0~255 或 0%~100%，超过即非法（不学 CSS 静默 clamp）。
    private static func channel(_ s: String) -> Double? {
        if s.hasSuffix("%") {
            guard let v = number(String(s.dropLast())), (0...100).contains(v) else { return nil }
            return v / 100
        }
        guard let v = number(s), (0...255).contains(v) else { return nil }
        return v / 255
    }

    /// alpha 可以带百分比，超界按 CSS 收敛到 0/1。
    private static func alpha(_ s: String) -> Double? {
        let value: Double?
        if s.hasSuffix("%") { value = number(String(s.dropLast())).map { $0 / 100 } } else { value = number(s) }
        return value.map { min(max($0, 0), 1) }
    }

    /// 色相 0~360，允许 `deg` 后缀。
    private static func hue(_ s: String) -> Double? {
        let raw = s.hasSuffix("deg") ? String(s.dropLast(3)) : s
        guard let v = number(raw), (0...360).contains(v) else { return nil }
        return v / 360
    }

    /// 饱和/亮度必须带 %（`hsl(120 0.5 0.5)` 是非法 css）。
    private static func percent(_ s: String) -> Double? {
        guard s.hasSuffix("%"), let v = number(String(s.dropLast())), (0...100).contains(v) else { return nil }
        return v / 100
    }
}

/// 未拿到可信主题（或单字段不可解析）时的基线：取自 ui_theme.TOKENS 的亮/暗默认值。
/// 解析走上面的纯算术 parser，不碰 HTML；仍不可用时退系统语义色。
enum ThemeColors {
    private static let light = ["bg": "#ffffff", "card": "#ffffff", "sunk": "#f4f4f4", "fg": "#0d0d0d",
                                "mute": "#5d5d5d", "faint": "#8f8f8f", "line": "#e5e5e5", "acc": "#0d0d0d",
                                "acc-soft": "#fdecec", "sel": "#ececec"]
    private static let dark = ["bg": "#212121", "card": "#2f2f2f", "sunk": "#2f2f2f", "fg": "#ececec",
                               "mute": "#b4b4b4", "faint": "#8a8a8a", "line": "#3a3a3a", "acc": "#ffffff",
                               "acc-soft": "#3a2323", "sel": "#2a2a2a"]

    static func fallback(_ scheme: ThemeTokens.Scheme) -> ThemeTokens {
        let table = scheme == .dark ? dark : light
        func color(_ field: String) -> NSColor {
            ThemeColor.parse(table[field] ?? "") ?? NSColor.labelColor
        }
        return ThemeTokens(scheme: scheme, skin: "", palette: "",
                           bg: color("bg"), card: color("card"), sunk: color("sunk"), fg: color("fg"),
                           mute: color("mute"), faint: color("faint"), line: color("line"),
                           accent: color("acc"), accentSoft: color("acc-soft"), selection: color("sel"))
    }
}
