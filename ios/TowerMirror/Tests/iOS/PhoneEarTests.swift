#if os(iOS)
import XCTest
@testable import TowerMirror

final class PhoneEarTests: XCTestCase {
    private final class Fake: EarModel {
        var asked: [[String]] = [], prepared: [[String]] = [], says = "停放 企微"
        func prepare(names: [String]) throws { prepared.append(names) }
        func hear(_ sound: [Float], names: [String]) throws -> String {
            asked.append(names)
            if sound.count > 32000 { throw EarTrouble.tooLong }
            return says
        }
    }

    private var home: URL!
    override func setUpWithError() throws {
        home = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
    }
    override func tearDownWithError() throws { try FileManager.default.removeItem(at: home) }

    private func put(_ name: String, done: Bool) throws {
        let folder = home.appendingPathComponent(name)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        if done { try Data().write(to: folder.appendingPathComponent("ready")) }
    }

    /// 没送、没送完的都当没有；送了哪种就是哪种。
    func testKindFollowsWhatWasDelivered() async throws {
        let ear = PhoneEar(home: home)
        XCTAssertNil(ear.kind)
        try put("qwen", done: false)
        XCTAssertNil(ear.kind)
        do { _ = try await ear.text(Data(count: 3200), names: []); XCTFail("没有模型不该听成") } catch {}
        try put("xasr", done: true)
        XCTAssertEqual(ear.kind, .polish)
        try put("qwen", done: true)
        XCTAssertEqual(ear.kind, .exact)
    }

    /// 一开口就装；没人声回空、不去认；闲下来卸掉，再说又装上。
    func testLoadsOnceAndRests() async throws {
        try put("qwen", done: true)
        let fake = Fake()
        nonisolated(unsafe) var made = 0, voice = true
        let ear = PhoneEar(home: home, rest: 0.4, make: { _, _ in made += 1; return fake }, gate: { _ in { _ in voice } })
        try await ear.warm(names: ["停放"])
        XCTAssertTrue(ear.loaded)
        let heard = try await ear.text(Data(count: 3200), names: ["停放"])
        XCTAssertEqual(heard, "停放 企微")
        XCTAssertEqual(fake.prepared, [["停放"]])
        XCTAssertEqual(made, 1)
        voice = false
        let quiet = try await ear.text(Data(count: 3200), names: [])
        XCTAssertEqual(quiet, "")
        XCTAssertEqual(fake.asked.count, 1)
        try await Task.sleep(for: .seconds(1))
        XCTAssertFalse(ear.loaded)
        voice = true
        fake.says = " "
        do { _ = try await ear.text(Data(count: 3200), names: []); XCTFail("有人说话却没认出来，要换别的听") } catch {}
        fake.says = "好"
        _ = try await ear.text(Data(count: 3200), names: [])
        XCTAssertEqual(made, 2)
        ear.tight()
        XCTAssertFalse(ear.loaded)
    }

    /// 网页那边：报有没有模型，用模型听一句，太长的说明白不算坏。
    @MainActor
    func testBridgeSpeaksForTheModel() async throws {
        try put("xasr", done: true)
        let fake = Fake(), ear = PhoneEar(home: home, make: { _, _ in fake }, gate: { _ in { _ in true } })
        let host = WebViewController(model: AppModel()), bridge = VoiceBridge(host: host, ear: ear)
        let got = await bridge.answer(["op": "recognize", "model": true, "audio": Data(count: 3200).base64EncodedString(), "names": ["停放"]])
        XCTAssertEqual(got?["text"] as? String, "停放 企微")
        XCTAssertEqual(fake.asked, [["停放"]])
        let long = await bridge.answer(["op": "recognize", "model": true, "audio": Data(count: 96000).base64EncodedString()])
        XCTAssertEqual(long?["skip"] as? Bool, true)
        NotificationCenter.default.post(name: UIApplication.didEnterBackgroundNotification, object: nil)      // 没在听就切走：马上还内存
        XCTAssertFalse(ear.loaded)
        let none = await bridge.answer(["op": "recognize", "model": true])
        XCTAssertNotNil(none?["error"])
    }

    /// 用电脑上那份真模型：太长的交出去，库里出错当没听成，都不能把 App 带崩。没下模型的电脑跳过。
    func testRealModelNeverTakesTheAppDown() throws {
        let host = ProcessInfo.processInfo.environment["SIMULATOR_HOST_HOME"] ?? ""
        let folder = URL(fileURLWithPath: host).appendingPathComponent("Library/Application Support/Tower/voice-asr/phone/xasr")
        try XCTSkipUnless(FileManager.default.fileExists(atPath: folder.appendingPathComponent("encoder.onnx").path), "这台电脑没有模型")
        let ear = try SherpaEar(folder), hum = { (seconds: Double) in (0..<Int(seconds * 16000)).map { sin(Float($0) * 0.05) * 0.1 } }
        _ = try ear.hear(hum(SherpaEar.longest), names: ["停放"])
        XCTAssertThrowsError(try ear.hear(hum(48), names: ["停放"])) { XCTAssertEqual($0 as? EarTrouble, .tooLong) }
        XCTAssertThrowsError(try ear.hear(hum(0.02), names: ["停放"])) { XCTAssertEqual($0 as? EarTrouble, .broken) }
        _ = try ear.hear(hum(2), names: ["停放"])                // 出过错还能接着用
    }

    func testRulesAgainstMadeUpWords() {
        let names = ["会话", "Codex", "DeepSeek", "停放"]
        XCTAssertTrue(EarText.recited("会话、Codex、DeepSeek。", names))
        XCTAssertFalse(EarText.recited("让 Codex 停放这个会话", names))
        XCTAssertFalse(EarText.recited("会话", ["会话"]))
        XCTAssertTrue(EarText.looping("先别合并先别合并先别合并"))
        XCTAssertFalse(EarText.looping("先别合并，等我看过"))
        XCTAssertTrue(EarText.crammed(String(repeating: "停放会话", count: 10), 1))
        XCTAssertFalse(EarText.crammed("把这个 worktree 删掉，分支合并到 main", 3))
        XCTAssertEqual(EarText.tidy(" 這個會話， 先停放。 "), "这个会话，先停放。")
        XCTAssertEqual(EarText.hotwords(["停放", "Tower 界面", "#B 甲/乙:2", "—"]), "停 放/Tower 界 面/B 甲 乙 2")
    }

    func testSoundTurnsIntoFloats() {
        let pcm = [Int16(16384), -32768, 0].withUnsafeBytes { Data($0) }
        XCTAssertEqual(PhoneEar.floats(pcm), [0.5, -1, 0])
    }
}
#endif
