import AppKit

/// 离屏渲染工具栏截图：不启动正式 App、不建用户窗口、不激活任何窗口。
/// 4 个样例 = dark/light × default/aura，输出 @2x PNG（707×91pt → 1414×182px），
/// 与参考图 220659 同尺寸，用于逐项核标签、地址条、图标大小与位置。
/// 用法：bash Scripts/browser-theme-check/render.sh
@main
struct ScreenshotHarness {
    struct Sample {
        let name: String
        let scheme: ThemeTokens.Scheme
        let tokens: [String: String]
    }

    static func tokens(_ table: [String: String]) -> [String: String] {
        var out: [String: String] = [:]
        for (field, _) in ThemeTokens.keys { if let v = table[field] { out[field] = v } }
        return out
    }

    static func main() {
        _ = NSApplication.shared
        let outDir = ProcessInfo.processInfo.environment["TOWER_SHOT_DIR"]
            ?? NSTemporaryDirectory()
        let samples = [
            Sample(name: "dark-default", scheme: .dark, tokens: tokens(darkDefault)),
            Sample(name: "light-default", scheme: .light, tokens: tokens(lightDefault)),
            Sample(name: "dark-aura", scheme: .dark, tokens: tokens(darkAura)),
            Sample(name: "light-aura", scheme: .light, tokens: tokens(lightAura)),
        ]
        var failures = 0
        for sample in samples {
            guard let theme = ThemeTokens.decode(["type": "theme", "scheme": sample.scheme.rawValue,
                                                  "palette": sample.name.contains("aura") ? "aura" : "default",
                                                  "tokens": sample.tokens], systemScheme: sample.scheme) else {
                print("FAIL decode \(sample.name)"); failures += 1; continue
            }
            guard let png = render(theme, name: sample.name, dir: outDir) else {
                print("FAIL render \(sample.name)"); failures += 1; continue
            }
            print(png)
        }
        print(failures == 0 ? "screenshots: ALL PASS" : "screenshots: \(failures) FAIL")
        exit(failures == 0 ? 0 : 1)
    }

    /// 707×91pt 的工具栏，按 2x 抓成 1414×182px。
    static func render(_ theme: ThemeTokens, name: String, dir: String) -> String? {
        let size = NSSize(width: 707, height: 91)
        let controls = MacBrowserControls(frame: NSRect(origin: .zero, size: size))
        controls.appearance = NSAppearance(named: theme.scheme == .dark ? .darkAqua : .aqua)
        // 与用户参考图同数据：单个 Tower 标签 + localhost:7788。
        let tabs = [BrowserTabState(title: "Tower")]
        controls.showTabs(tabs, selectedID: tabs[0].id)
        controls.address.stringValue = "localhost:7788"
        controls.showFullscreen(enabled: true, full: false)
        controls.applyTheme(theme)
        controls.frame = NSRect(origin: .zero, size: size)
        controls.layoutSubtreeIfNeeded()
        guard let rep = controls.bitmapImageRepForCachingDisplay(in: controls.bounds) else { return nil }
        rep.size = size
        controls.cacheDisplay(in: controls.bounds, to: rep)
        guard let data = rep.representation(using: .png, properties: [:]) else { return nil }
        let path = (dir as NSString).appendingPathComponent("toolbar-\(name).png")
        do { try data.write(to: URL(fileURLWithPath: path)) } catch { return nil }
        return path
    }

    // 取自 ui_theme.TOKENS / mirror_ui_palettes.py 的正式值（截图基准，不参与运行时）。
    static let lightDefault = ["bg": "#ffffff", "card": "#ffffff", "sunk": "#f4f4f4", "fg": "#0d0d0d",
                               "mute": "#5d5d5d", "faint": "#8f8f8f", "line": "#e5e5e5",
                               "acc": "#0d0d0d", "acc-soft": "#fdecec", "sel": "#ececec"]
    static let darkDefault = ["bg": "#212121", "card": "#2f2f2f", "sunk": "#2f2f2f", "fg": "#ececec",
                              "mute": "#b4b4b4", "faint": "#8a8a8a", "line": "#3a3a3a",
                              "acc": "#ffffff", "acc-soft": "#3a2323", "sel": "#2a2a2a"]
    static let lightAura = ["bg": "#ffffff", "card": "#ffffff", "sunk": "#f4f4f4", "fg": "#0d0d0d",
                            "mute": "#5d5d5d", "faint": "#8f8f8f", "line": "#e5e5e5",
                            "acc": "#7c4dff", "acc-soft": "#eee7ff", "sel": "#ececec"]
    static let darkAura = ["bg": "#15141b", "card": "#1c1b22", "sunk": "#211d26", "fg": "#edecee",
                           "mute": "#adacae", "faint": "#7e7e7e", "line": "#2d2b38",
                           "acc": "#a277ff", "acc-soft": "#3d375e", "sel": "#29263c"]
}
