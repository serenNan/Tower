// 运行前退出 Tower Mac。使用真实默认设置前台启动，只截图，不操作网页。
// swift Scripts/verify-mac-startup.swift ~/Applications/'Tower Mac.app' /private/tmp/startup.png [background]
import AppKit

func run(_ executable: String, _ arguments: [String]) throws {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: executable)
    process.arguments = arguments
    try process.run()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { throw NSError(domain: executable, code: Int(process.terminationStatus)) }
}

func windowID() -> UInt32? {
    let pid = NSRunningApplication.runningApplications(withBundleIdentifier: "com.serennan.towermirror.mac").first?.processIdentifier
    let windows = CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
    return windows.first {
        ($0[kCGWindowOwnerPID as String] as? Int32) == pid &&
        ($0[kCGWindowLayer as String] as? Int) == 0 &&
        (($0[kCGWindowBounds as String] as? [String: CGFloat])?["Width"] ?? 0) >= 900 &&
        (($0[kCGWindowBounds as String] as? [String: CGFloat])?["Height"] ?? 0) >= 600
    }?[kCGWindowNumber as String] as? UInt32
}

func contentDeviation(_ path: String) throws -> Double {
    let data = try Data(contentsOf: URL(fileURLWithPath: path))
    guard let bitmap = NSBitmapImageRep(data: data) else { throw NSError(domain: "InvalidScreenshot", code: 1) }
    var samples: [Double] = []
    // 排除标题栏、阴影和窗口边框；空窗的内容区只有纯背景色。
    for y in stride(from: bitmap.pixelsHigh / 8, to: bitmap.pixelsHigh * 7 / 8, by: 8) {
        for x in stride(from: bitmap.pixelsWide / 16, to: bitmap.pixelsWide * 15 / 16, by: 8) {
            if let color = bitmap.colorAt(x: x, y: y)?.usingColorSpace(.deviceRGB) {
                samples.append(Double((color.redComponent + color.greenComponent + color.blueComponent) / 3))
            }
        }
    }
    guard !samples.isEmpty else { throw NSError(domain: "EmptyScreenshot", code: 1) }
    let average = samples.reduce(0, +) / Double(samples.count)
    return sqrt(samples.reduce(0) { $0 + pow($1 - average, 2) } / Double(samples.count))
}

guard (3...4).contains(CommandLine.arguments.count) else {
    print("用法：swift verify-mac-startup.swift <App 路径> <截图路径> [background]")
    exit(2)
}
guard NSRunningApplication.runningApplications(withBundleIdentifier: "com.serennan.towermirror.mac").isEmpty else {
    print("FAIL 请先退出 Tower Mac，验收必须冷启动")
    exit(2)
}
let screenshot = CommandLine.arguments[2]
let background = CommandLine.arguments.count == 4 && CommandLine.arguments[3] == "background"
try run("/usr/bin/open", (background ? ["-g"] : []) + [CommandLine.arguments[1]])
// 等待真实默认候选探测和网页加载；不覆盖 candidates。
RunLoop.current.run(until: Date().addingTimeInterval(15))
// 加载期间用户可能切到别的窗口；前台验收在截图前再次激活。
if !background {
    try run("/usr/bin/osascript", ["-e", "tell application \"System Events\"",
        "-e", "set frontmost of (first application process whose bundle identifier is \"com.serennan.towermirror.mac\") to true",
        "-e", "delay 1", "-e", "end tell"])
}
guard let window = windowID() else {
    print("FAIL 未找到 Tower Mac 主窗口")
    exit(1)
}
guard NSRunningApplication.runningApplications(withBundleIdentifier: "com.serennan.towermirror.mac").first?.isActive == !background else {
    print("FAIL App 激活状态与验收模式不符")
    exit(2)
}
try run("/usr/sbin/screencapture", ["-x", "-l", String(window), screenshot])
let deviation = try contentDeviation(screenshot)
guard deviation > 0.01 else {
    print("FAIL 内容区全空白 deviation=\(deviation) screenshot=\(screenshot)")
    exit(1)
}
print("PASS 内容区非纯色 deviation=\(deviation) screenshot=\(screenshot)；仍需查看截图确认真实看板")
