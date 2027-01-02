#if os(macOS)
import XCTest
@testable import TowerMac

final class PhoneBookmarksTests: XCTestCase {
    private let one = #"{"id":"3","name":"一","type":"url","url":"https://example.test/1","date_added":"0"}"#
    private let folder = #"{"id":"4","name":"客户","type":"folder","children":[{"id":"5","name":"订单","type":"url","url":"https://example.test/2"}]}"#
    private var file: URL!
    private var away: Set<String> = []
    private var devices = PhoneBookmarksTests.devices
    private var calls: [String] = []
    private var got: [String: [ChromeBookmarkNode]] = [:]

    override func setUp() {
        file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        (away, calls, got) = ([], [], [:])
        devices = Self.devices
    }

    override func tearDown() { try? FileManager.default.removeItem(at: file) }

    private func chrome(_ children: String, at time: TimeInterval) throws {
        try write(#"{"checksum":"x","roots":{"bookmark_bar":{"id":"1","name":"书签栏","children":[\#(children)]},"other":{"id":"2","name":"其他","children":[]}}}"#, at: time)
    }

    private func write(_ text: String, at time: TimeInterval) throws {
        try Data(text.utf8).write(to: file)
        try FileManager.default.setAttributes([.modificationDate: Date(timeIntervalSince1970: time)], ofItemAtPath: file.path)
    }

    private static let devices = [("A", "physical", "iPhone", "paired"), ("B", "physical", "iPhone", "paired"), ("模拟器", "simulated", "iPhone", "paired"),
                                  ("手表", "physical", "appleWatch", "paired"), ("没配对", "physical", "iPhone", "unpaired")]
        .map { #"{"hardwareProperties":{"udid":"\#($0.0)","reality":"\#($0.1)","deviceType":"\#($0.2)"},"connectionProperties":{"pairingState":"\#($0.3)"}}"# }
        .joined(separator: ",")

    /// 假的送文件工具：列设备时写清单，送的时候真去读那份文件，按手机 App 的读法解开。
    private func sender() -> PhoneBookmarks {
        PhoneBookmarks(file: file) { [unowned self] words in
            func value(_ name: String) -> String { words.firstIndex(of: name).map { words[$0 + 1] } ?? "" }
            if words.first == "list" {
                calls.append("列")
                return devices != "列不出" && (try? Data(#"{"result":{"devices":[\#(devices)]}}"#.utf8).write(to: URL(fileURLWithPath: value("--json-output")))) != nil
            }
            let phone = value("--device")
            calls.append(phone)
            XCTAssertEqual(value("--destination"), "Library/TowerDipityBookmarkBar.json")
            guard !away.contains(phone), let data = FileManager.default.contents(atPath: value("--source")),
                  let bar = try? JSONDecoder().decode(ChromeBookmarkNode.self, from: data) else { return false }
            got[phone] = bar.children
            return true
        }
    }

    private func at(_ seconds: TimeInterval) -> Date { Date(timeIntervalSince1970: seconds) }

    func testSendsBarToPairedPhonesOnlyWhenItChanges() throws {
        let phones = sender()
        phones.check(now: at(0))
        XCTAssertEqual(calls, [], "没有 Chrome 就什么都不做")
        try chrome(one + "," + folder, at: 1)
        phones.check(now: at(60))
        XCTAssertEqual(calls, ["列", "A", "B"], "模拟器、手表、没配对的不送")
        XCTAssertEqual(got["A"]?.map(\.title), ["一", "客户"])
        XCTAssertEqual(got["B"]?.last?.children?.first?.url, "https://example.test/2")
        try chrome(one + "," + folder, at: 2)
        phones.check(now: at(120))
        XCTAssertEqual(calls.count, 3, "文件动过、书签没变，不重送")
        try chrome(folder, at: 3)
        phones.check(now: at(180))
        XCTAssertEqual(got["A"]?.map(\.title), ["客户"])
        XCTAssertEqual(calls.count, 6)
        try FileManager.default.removeItem(at: file)
        phones.check(now: at(240))
        XCTAssertEqual(calls.count, 6, "Chrome 卸了，手机上的留着")
    }

    func testPhoneAwayIsRetriedLaterWithoutResendingToTheOther() throws {
        away = ["B"]
        try chrome(one, at: 1)
        let phones = sender()
        phones.check(now: at(0))
        XCTAssertEqual(calls, ["列", "A", "B"])
        phones.check(now: at(60))
        XCTAssertEqual(calls.count, 3, "十分钟内不反复找")
        away = []
        phones.check(now: at(601))
        XCTAssertEqual(calls.suffix(2), ["列", "B"])
        XCTAssertEqual(got["B"]?.map(\.title), ["一"])
        phones.check(now: at(1_300))
        XCTAssertEqual(calls.count, 5, "都有了就停")
    }

    /// 一台都没配对不能当成送完了；列不出来、认不出来也一样，都要接着试。
    func testPhonePairedLaterStillGetsBookmarks() throws {
        try chrome(one, at: 1)
        let phones = sender()
        for (step, answer) in ["", "列不出", "{坏的"].enumerated() {
            devices = answer
            phones.check(now: at(Double(step) * 600))
            XCTAssertEqual(calls.count, step + 1, answer)
        }
        devices = Self.devices.components(separatedBy: ",{")[0]
        phones.check(now: at(1_800))
        XCTAssertEqual(Array(got.keys), ["A"])
        devices = Self.devices
        phones.check(now: at(1_800 + 3_600))
        XCTAssertEqual(calls.suffix(2), ["列", "B"], "后来才配对的那台，一小时内补上，不重送原来那台")
    }

    /// 系统先不让读，用户后来才打开开关：文件时间没变也要读到。
    func testReadsOncePermissionIsGranted() throws {
        try chrome(one, at: 1)
        try FileManager.default.setAttributes([.posixPermissions: 0], ofItemAtPath: file.path)
        let phones = sender()
        phones.check(now: at(0))
        XCTAssertEqual(calls, [])
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file.path)
        phones.check(now: at(60))
        XCTAssertEqual(got["A"]?.map(\.title), ["一"])
    }

    func testChangeDuringTheWaitGoesOutAtOnceAndHalfWrittenFileIsSkipped() throws {
        away = ["B"]
        try chrome(one, at: 1)
        let phones = sender()
        phones.check(now: at(0))
        try write(#"{"roots":"#, at: 2)
        phones.check(now: at(60))
        XCTAssertEqual(calls.count, 3, "Chrome 写到一半，不送残的")
        try chrome(folder, at: 2)
        phones.check(now: at(120))
        XCTAssertEqual(got["A"]?.map(\.title), ["客户"], "改了就送，不等十分钟")
    }
}
#endif
