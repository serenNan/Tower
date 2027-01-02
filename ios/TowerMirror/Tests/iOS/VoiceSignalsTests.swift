#if os(iOS)
import AVFoundation
import XCTest
@testable import TowerMirror

@MainActor
final class VoiceSignalsTests: XCTestCase {
    private let file = URL.temporaryDirectory.appending(path: "signals-\(UUID().uuidString).log")
    private var time = Date(timeIntervalSince1970: 1_700_000_000)

    override func tearDown() async throws { try? FileManager.default.removeItem(at: file) }

    private func lines(_ signals: VoiceSignals) -> [String] {
        signals.settle()
        return ((try? String(contentsOf: file, encoding: .utf8)) ?? "").split(separator: "\n").map { String($0.dropFirst(19).prefix { $0 != "｜" }) }
    }

    /// 全零、断了送、恢复都各记一次；屋里安静不算全零。
    func testNotesSilenceAndStallsOnce() {
        let signals = VoiceSignals(file: file, now: { self.time })
        signals.microphone("收音")
        for _ in 0..<20 { signals.sound(-70) }
        for _ in 0..<8 { signals.sound(-120) }
        signals.sound(-50)
        time += 2
        signals.look()
        signals.look()
        signals.sound(-50)
        signals.microphone("收音")
        signals.microphone(nil)
        XCTAssertEqual(lines(signals).filter { !$0.contains("别的 App") }, ["麦克风收音", "收到的全是零", "全零结束，持续 8 段", "没有声音送来", "又有声音送来", "麦克风关"])
    }

    /// 别的 App 出声、停声各记一次；麦克风关了两分钟后什么都不记。
    func testNotesOthersAndStopsAfterTheMicrophone() {
        let signals = VoiceSignals(file: file, now: { self.time })
        signals.note("还没用过麦克风")
        signals.microphone("收音")
        for playing in [false, true, true, false] { signals.others(playing) }
        signals.microphone(nil)
        time += 60
        signals.note("刚关")
        time += 61
        signals.note("早关了")
        XCTAssertEqual(lines(signals), ["麦克风收音", "别的 App 有声音", "别的 App 没声音了", "麦克风关", "刚关"])
    }

    func testNamesAnInterruption() {
        let note = Notification(name: AVAudioSession.interruptionNotification, userInfo: [AVAudioSessionInterruptionTypeKey: UInt(1), AVAudioSessionInterruptionReasonKey: UInt(0)])
        XCTAssertEqual(VoiceSignals.name(note), "被打断 原因0 选项无")
    }

    func testStaysSmall() throws {
        let signals = VoiceSignals(file: file, room: 4000)
        signals.microphone("收音")
        for i in 0..<200 { signals.note("第\(i)条") }
        let kept = lines(signals)
        XCTAssertLessThanOrEqual(try Data(contentsOf: file).count, 4000)
        XCTAssertEqual(kept.last, "第199条")
        XCTAssertTrue(kept[0].hasPrefix("第"), "从整行开始留")
    }
}
#endif
