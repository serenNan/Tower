import Foundation
import os

/// 把 Chrome 书签栏送进已配对的 iPhone：手机读不到电脑里的 Chrome，只能电脑送过去，手机每次打开浏览器时读。
/// 送过什么只记在内存里：Tower 重开会再送一次，手机重装过 App 也就补上了。
final class PhoneBookmarks {
    private static let logger = Logger(subsystem: "com.serennan.towermirror", category: "PhoneBookmarks")
    private static let queue = DispatchQueue(label: "towermirror.phone-bookmarks", qos: .utility)
    private static var timer: DispatchSourceTimer?
    /// 随 Xcode 装的。没装就没有配对过的手机；也不走 xcrun，免得系统弹框劝人装开发工具。
    private static let tool = URL(fileURLWithPath: "/Library/Developer/PrivateFrameworks/CoreDevice.framework/Versions/A/Resources/bin/devicectl")
    /// 有手机没送成，过这么久再试；都送成了，过这么久再看有没有新配对的。
    private static let retry: TimeInterval = 600, recheck: TimeInterval = 3600

    private let file: URL
    /// 跑一次命令，返回成没成；参数里的文件由调用方备好。
    private let run: ([String]) -> Bool
    private var modified: Date?
    private var latest: Data?
    private var sent: [String: Data] = [:]
    private var nextTry = Date.distantPast
    private var trouble = ""

    init(file: URL, run: @escaping ([String]) -> Bool = PhoneBookmarks.devicectl) {
        self.file = file
        self.run = run
    }

    /// 一分钟看一眼；单测宿主里不启动，免得把这台机器的书签送出去。
    static func start() {
        guard timer == nil, !ProcessInfo.processInfo.environment.keys.contains("XCTestConfigurationFilePath"),
              FileManager.default.isExecutableFile(atPath: tool.path),
              let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first else { return }
        let phones = PhoneBookmarks(file: support.appendingPathComponent("Google/Chrome/Default/Bookmarks"))
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + 20, repeating: 60, leeway: .seconds(10))
        timer.setEventHandler { phones.check() }
        timer.resume()
        self.timer = timer
    }

    /// 书签变了马上送；没变就只按上面两个间隔找手机。
    func check(now: Date = Date()) {
        read()
        guard let latest, now >= nextTry else { return }
        nextTry = now.addingTimeInterval(send(latest) ? Self.recheck : Self.retry)
    }

    private func read() {
        do {
            let date = try FileManager.default.attributesOfItem(atPath: file.path)[.modificationDate] as? Date
            guard date != modified else { return }
            // 没读成不记时间，下一分钟再读：可能是 Chrome 正在写，也可能是系统还没让读。
            guard let fresh = Self.bar(try Data(contentsOf: file)) else { return stuck("Chrome 书签读到了但认不出来") }
            modified = date
            stuck("")
            if fresh != latest { latest = fresh; nextTry = .distantPast }
        } catch { stuck("读不到 Chrome 书签：\(error.localizedDescription)") }
    }

    /// 每分钟都会来一趟，同一个原因只记一次。
    private func stuck(_ why: String) {
        if why != trouble, !why.isEmpty { Self.logger.error("\(why, privacy: .public)") }
        trouble = why
    }

    /// 每台都有了才算完。
    private func send(_ bookmarks: Data) -> Bool {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("tower-phone-bookmarks-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: folder) }
        let list = folder.appendingPathComponent("devices.json"), source = folder.appendingPathComponent("bookmarks.json")
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try bookmarks.write(to: source)
        } catch {
            Self.logger.error("临时文件没写成：\(error.localizedDescription, privacy: .public)")
            return false
        }
        guard run(["list", "devices", "--timeout", "20", "--json-output", list.path]) else { return false }
        guard let phones = (try? Data(contentsOf: list)).flatMap(Self.phones), !phones.isEmpty else {
            Self.logger.notice("没找到已配对的手机")
            return false
        }
        for phone in phones where sent[phone] != bookmarks {
            guard run(["device", "copy", "to", "--device", phone, "--domain-type", "appDataContainer",
                       "--domain-identifier", "com.serennan.towermirror", "--source", source.path,
                       "--destination", "Library/TowerDipityBookmarkBar.json", "--timeout", "30"]) else { continue }
            sent[phone] = bookmarks
            Self.logger.notice("书签送到了尾号 \(phone.suffix(4), privacy: .public) 的手机")
        }
        return phones.allSatisfy { sent[$0] == bookmarks }
    }

    /// 只留书签栏的名字、网址和层级，写成手机认的样子。Chrome 正在写、读不全时返回 nil。
    static func bar(_ data: Data) -> Data? {
        func row(_ item: [String: Any]) -> [String: Any] {
            var kept: [String: Any] = ["id": item["id"] as? String ?? "", "title": item["name"] as? String ?? ""]
            if let children = item["children"] as? [[String: Any]] { kept["children"] = children.map(row) }
            else { kept["url"] = item["url"] as? String }
            return kept
        }
        guard let saved = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let bar = (saved["roots"] as? [String: Any])?["bookmark_bar"] as? [String: Any] else { return nil }
        return try? JSONSerialization.data(withJSONObject: row(bar), options: [.sortedKeys, .withoutEscapingSlashes])
    }

    /// 真机、已配对的 iPhone 和 iPad；模拟器和手表不算。
    static func phones(_ data: Data) -> [String]? {
        guard let answer = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let devices = (answer["result"] as? [String: Any])?["devices"] as? [[String: Any]] else { return nil }
        return devices.compactMap { device in
            guard let hardware = device["hardwareProperties"] as? [String: Any], hardware["reality"] as? String == "physical",
                  ["iPhone", "iPad"].contains(hardware["deviceType"] as? String ?? ""),
                  (device["connectionProperties"] as? [String: Any])?["pairingState"] as? String == "paired" else { return nil }
            return hardware["udid"] as? String
        }
    }

    private static func devicectl(_ arguments: [String]) -> Bool {
        let process = Process(), errors = Pipe()
        process.executableURL = tool
        process.arguments = arguments
        process.standardOutput = FileHandle.nullDevice
        process.standardError = errors
        do { try process.run() } catch {
            logger.error("送书签的工具起不来：\(error.localizedDescription, privacy: .public)")
            return false
        }
        let said = String(decoding: errors.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
        process.waitUntilExit()
        guard process.terminationStatus != 0 else { return true }
        logger.notice("\(arguments.prefix(3).joined(separator: " "), privacy: .public) 退出 \(process.terminationStatus)：\(said.prefix(300), privacy: .public)")
        return false
    }
}
