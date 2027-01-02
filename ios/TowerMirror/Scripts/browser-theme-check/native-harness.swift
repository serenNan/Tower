import AppKit

/// 原生主题解析与信任判定的无窗口验证（不启动 App、不弹窗、不建窗口）。
/// 运行：bash Scripts/browser-theme-check/native-check.sh
@main
struct NativeThemeHarness {
    static func main() {
        var failures = 0
        func check(_ ok: Bool, _ name: String, _ detail: @autoclosure () -> String = "") {
            let extra = ok ? "" : " → " + detail()
            print((ok ? "PASS " : "FAIL ") + name + extra)
            if !ok { failures += 1 }
        }

        // 1. 信任判定
        let server = URL(string: "http://127.0.0.1:8792")!
        let servers = [server]
        func trust(_ source: String, current: String = "http://127.0.0.1:8792/s/x", main: Bool = true) -> Bool {
            MirrorThemeTrust.allows(isMainFrame: main, source: URL(string: source),
                                    current: URL(string: current), servers: servers)
        }
        check(trust("http://127.0.0.1:8792/"), "主框架 + 镜像根路径通过")
        check(trust("http://127.0.0.1:8792/s/p1"), "主框架 + 会话页通过")
        check(trust("http://127.0.0.1:8792/issues"), "主框架 + 问题页通过")
        check(!trust("http://127.0.0.1:8792/s/x", main: false), "子框架被拒")
        check(!trust("https://127.0.0.1:8792/s/x"), "scheme 不同被拒")
        check(!trust("http://evil.test:8792/s/x"), "host 不同被拒")
        check(!trust("http://127.0.0.1:9999/s/x"), "port 不同被拒")
        check(!trust("http://127.0.0.1:8792/evil"), "非镜像路径被拒")
        check(!trust("http://127.0.0.1:8792/s/x", current: "http://127.0.0.1:9999/s/x"), "与当前页不同源被拒")

        // 2. 颜色解析
        func rgb(_ css: String) -> [Double]? {
            guard let c = ThemeColor.parse(css)?.usingColorSpace(.sRGB) else { return nil }
            return [c.redComponent, c.greenComponent, c.blueComponent, c.alphaComponent]
        }
        check(rgb("#fff")?.prefix(3).map { round($0 * 1000) } == [1000, 1000, 1000], "hex3 解析",
              String(describing: rgb("#fff")))
        check(rgb("#a277ff")?.prefix(3).map { round($0 * 1000 / 1) } == [635, 467, 1000], "hex6 解析",
              String(describing: rgb("#a277ff")))
        check(abs((rgb("#a277ff88")?.last ?? 0) - 0.533) < 0.01, "hex8 保留 alpha",
              String(describing: rgb("#a277ff88")))
        check(abs((rgb("rgba(162,119,255,0.18)")?.last ?? 0) - 0.180) < 0.01, "rgba 保留 alpha",
              String(describing: rgb("rgba(162,119,255,0.18)")))
        check(abs((rgb("hsla(262,100%,73%,0.5)")?.last ?? 0) - 0.502) < 0.01, "hsla 保留 alpha",
              String(describing: rgb("hsla(262,100%,73%,0.5)")))
        check(rgb("hsl(262 100% 73% / 0.5)") != nil, "现代 hsl 空格语法可解析")
        check(rgb("bogus") == nil && rgb("") == nil, "非法/空字符串返回 nil")
        check(rgb("transparent") == nil, "transparent 视为不可用（回落）")

        // 2b. 严格边界：越界/缺单位/裸数字必须是 nil，不能被「渲染成黑色」蒙过
        check(rgb("rgb(999,0,0)") == nil, "rgb 单通道 >255 拒绝", String(describing: rgb("rgb(999,0,0)")))
        check(rgb("rgb(-5,0,0)") == nil, "rgb 负值拒绝", String(describing: rgb("rgb(-5,0,0)")))
        check(rgb("rgb(50%,0%,0%)") != nil, "rgb 百分比可解析")
        check(rgb("hsl(120 50% 50%)") != nil, "hsl 空格分隔可解析")
        check(rgb("hsl(120 0.5 0.5)") == nil, "hsl 缺 % 拒绝", String(describing: rgb("hsl(120 0.5 0.5)")))
        check(rgb("1") == nil, "裸数字拒绝（旧实现误判为黑色）", String(describing: rgb("1")))
        check(rgb("-webkit-link") == nil, "未知关键字拒绝", String(describing: rgb("-webkit-link")))
        check(rgb("#fffff") == nil && rgb("#ff") == nil && rgb("#GGG") == nil, "hex 长度/字符非法拒绝")
        check(abs((rgb("rgba(162,119,255,0)")?.last ?? 1)) < 0.001, "alpha=0 保留（不当作无属性丢弃）",
              String(describing: rgb("rgba(162,119,255,0)")))
        check(abs((rgb("#15141b00")?.last ?? 1)) < 0.001, "hex8 alpha=0 保留", String(describing: rgb("#15141b00")))
        check(abs((rgb("rgba(162,119,255,1.5)")?.last ?? 0) - 1) < 0.001, "alpha >1 收敛到 1",
              String(describing: rgb("rgba(162,119,255,1.5)")))
        check(rgb("rgb(1,2)") == nil, "rgb 参数不足拒绝")
        check(rgb("\u{3000}#fff\u{3000}") != nil, "前后空白容忍")
        // 解析结果必须与 CSS 语义一致，不能依赖渲染默认值
        check(rgb("rgb(255,0,0)")?.prefix(3).map { round($0 * 1000) } == [1000, 0, 0], "rgb 红色通道正确")
        check(rgb("hsl(0 100% 50%)")?.prefix(3).map { round($0 * 1000) } == [1000, 0, 0], "hsl 红色转换正确",
              String(describing: rgb("hsl(0 100% 50%)")))

        // 3. payload 解析：部分非法该字段用同 scheme 安全回落，不混用上一主题
        let darkPayload: [String: Any] = [
            "type": "theme", "scheme": "dark", "palette": "aura", "skin": "default",
            "tokens": ["bg": "#15141b", "fg": "#edecee", "line": "bogus", "acc": "rgba(162,119,255,0.18)"],
        ]
        let dark = ThemeTokens.decode(darkPayload, systemScheme: .light)
        check(dark?.scheme == .dark, "scheme 按 payload 而不是系统")
        check(dark?.bg.usingColorSpace(.sRGB).map { round($0.redComponent * 255) } == 21, "bg 取 payload")
        check(abs((dark?.accent.usingColorSpace(.sRGB)?.alphaComponent ?? 0) - 0.18) < 0.01, "accent alpha 保真")
        check(dark?.line == ThemeColors.fallback(.dark).line, "非法字段用同 scheme 安全回落，不沿用旧主题")

        // 4. scheme 非法/全空 → 拒绝（调用方回落系统语义色）
        check(ThemeTokens.decode(["type": "theme", "scheme": "sepia", "tokens": ["bg": "#fff"]], systemScheme: .light) == nil,
              "scheme 非法整体拒绝")
        check(ThemeTokens.decode(["type": "theme", "tokens": ["bg": "#fff"]], systemScheme: .light) == nil,
              "缺 scheme 整体拒绝")
        check(ThemeTokens.decode(["type": "theme", "scheme": "dark"], systemScheme: .light) == nil,
              "缺 tokens 整体拒绝")
        check(ThemeTokens.decode(["type": "theme", "scheme": "dark", "tokens": [String: Any]()], systemScheme: .light) == nil,
              "空 tokens 整体拒绝")
        check(ThemeTokens.decode(["type": "theme", "scheme": "dark",
                                  "tokens": ["bg": "", "fg": "bogus"]], systemScheme: .light) == nil,
              "全部不可解析整体拒绝")
        check(ThemeTokens.decode(["type": "theme", "scheme": "light", "tokens": ["bg": "#fff"]], systemScheme: .dark)?.scheme == .light,
              "单字段可用即采纳且按 payload scheme")

        // 5. 系统外观推断（无 data-theme 时由 JS 给 scheme，这里验证 fallback 表成对存在）
        for scheme in [ThemeTokens.Scheme.light, .dark] {
            let f = ThemeColors.fallback(scheme)
            check(f.bg != f.fg, "fallback \(scheme.rawValue) 前景背景不同色")
        }

        print(failures == 0 ? "native-theme-check: ALL PASS" : "native-theme-check: \(failures) FAIL")
        exit(failures == 0 ? 0 : 1)
    }
}
