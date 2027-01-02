#if os(macOS)
import XCTest
@testable import TowerMac

@MainActor
final class VoiceBallMusicRhythmTests: XCTestCase {
    /// 微信叮咚、系统提示等不到 0.65 秒的短声音应被过滤，小球不乱跳。
    func testShortNotificationChimeIsFilteredOut() {
        var rhythm = VoiceBallMusicRhythm()
        var published: [Float] = []
        // 持续 0.40s 的短提示音（8 帧 × 0.05s）
        for _ in 0..<8 {
            if let v = rhythm.ingest(rms: 0.18, dt: 0.05) { published.append(v) }
        }
        // 随后静音 1.0s
        for _ in 0..<20 {
            if let v = rhythm.ingest(rms: 0.0, dt: 0.05) { published.append(v) }
        }
        XCTAssertFalse(rhythm.isPlaying)
        XCTAssertEqual(rhythm.level, 0)
        XCTAssertTrue(published.isEmpty, "短提示音不应触发任何律动推送")
    }

    /// 持续播放音乐超过 0.65 秒后开始律动；停歌静音超过 1.6 秒后柔和归零。
    func testSustainedMusicDrivesRhythmAndReturnsToZeroOnSilence() {
        var rhythm = VoiceBallMusicRhythm()
        var lastPublished: Float = 0
        // 持续播放 1.2s，带强弱节拍变化
        for i in 0..<24 {
            let rms: Float = (i % 4 == 0) ? 0.22 : 0.09
            if let v = rhythm.ingest(rms: rms, dt: 0.05) { lastPublished = v }
        }
        XCTAssertTrue(rhythm.isPlaying)
        XCTAssertGreaterThan(lastPublished, 0.25)

        // 音乐中短暂休止 0.3s 不断流
        for _ in 0..<6 {
            _ = rhythm.ingest(rms: 0.0, dt: 0.05)
        }
        XCTAssertTrue(rhythm.isPlaying)

        // 停歌持续静音 2.5s 后退出播放态并衰减归零
        for _ in 0..<50 {
            if let v = rhythm.ingest(rms: 0.0, dt: 0.05) { lastPublished = v }
        }
        XCTAssertFalse(rhythm.isPlaying)
        XCTAssertEqual(rhythm.level, 0)
        XCTAssertEqual(lastPublished, 0)
    }

    /// RMS 计算准确，非法 NaN/负值输入安全归零。
    func testRMSCalculationAndSanitization() {
        let samples: [Float] = [0.5, -0.5, 0.5, -0.5]
        let computed = samples.withUnsafeBufferPointer {
            VoiceBallMusicRhythm.rms(samples: $0.baseAddress!, count: $0.count)
        }
        XCTAssertEqual(computed, 0.5, accuracy: 0.0001)

        var rhythm = VoiceBallMusicRhythm()
        XCTAssertNil(rhythm.ingest(rms: .nan, dt: 0.05))
        XCTAssertNil(rhythm.ingest(rms: -1.0, dt: 0.05))
        XCTAssertEqual(rhythm.level, 0)
    }

    /// 音乐律动开关默认开启并持久化。
    func testMusicRhythmPreferencePersists() {
        let suite = "ball-rhythm-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let ball = DesktopVoiceBall(defaults: defaults)
        XCTAssertTrue(ball.isMusicRhythmEnabled)
        ball.setMusicRhythmEnabled(false)
        XCTAssertFalse(DesktopVoiceBall(defaults: defaults).isMusicRhythmEnabled)
    }

    /// 音乐软件白名单只放行常见音乐播放器及其子进程，明确拒绝会议软件、微信、浏览器与 Tower/WebKit 自播。
    func testMusicPlayerWhitelistAllowsOnlyMusicApps() {
        let allowed = [
            "com.apple.Music",
            "com.tencent.QQMusicMac",
            "com.netease.163music",
            "com.alger.music",
            "com.alger.music.helper.Renderer",
            "com.spotify.client",
            "com.spotify.client.helper",
            "com.luna.music",
            "com.kugou.mac",
            "cn.kuwo.KuwoMusic",
            "com.tidal.desktop",
            "com.yesplaymusic",
        ]
        for bid in allowed {
            XCTAssertTrue(VoiceBallMusicRhythm.isWhitelistedMusicApp(bundleID: bid), "应放行音乐软件 \(bid)")
        }

        let rejected = [
            "",
            "com.tencent.meeting",
            "com.tencent.WeWorkMac",
            "com.electron.lark",
            "com.alibaba.DingTalkMac",
            "us.zoom.xos",
            "com.microsoft.teams2",
            "com.apple.FaceTime",
            "com.tencent.xinWeChat",
            "com.google.Chrome",
            "com.apple.Safari",
            "com.apple.WebKit.GPU",
            "com.apple.WebKit.WebContent",
            "com.serennan.towermirror",
            "com.apple.speech.speechsynthesisd",
            "com.apple.musicplayer",
            "com.alger.musicbox",
        ]
        for bid in rejected {
            XCTAssertFalse(VoiceBallMusicRhythm.isWhitelistedMusicApp(bundleID: bid), "不应放行非音乐软件 \(bid)")
        }

        // Electron Helper 子进程路径应还原到最外层宿主 .app
        let helperPath = "/Applications/AlgerMusicPlayer.app/Contents/Frameworks/AlgerMusicPlayer Helper (Renderer).app/Contents/MacOS/AlgerMusicPlayer Helper (Renderer)"
        XCTAssertEqual(VoiceBallMusicRhythm.enclosingAppPath(forExecutablePath: helperPath), "/Applications/AlgerMusicPlayer.app")
        XCTAssertNil(VoiceBallMusicRhythm.enclosingAppPath(forExecutablePath: "/usr/bin/say"))
    }

    /// 独立飘音符透明层始终保持点击穿透，绝不拦截小球周围的鼠标点击；stop() 清理干净且代次隔离无竞态。
    func testMusicNotesOverlayIsAlwaysClickThrough() {
        let overlay = VoiceBallMusicNotes()
        XCTAssertFalse(overlay.hasWindow)
        XCTAssertTrue(overlay.isClickThrough)
        overlay.pulse(level: 0.8, center: CGPoint(x: 500, y: 500), ball: 48, screen: CGRect(x: 0, y: 0, width: 1440, height: 900))
        if VoiceBallFlight.allowed {
            XCTAssertTrue(overlay.hasWindow)
            XCTAssertEqual(overlay.activeNoteCount, 1)
        }
        XCTAssertTrue(overlay.isClickThrough)
        overlay.stop()
        XCTAssertFalse(overlay.hasWindow)
        XCTAssertEqual(overlay.activeNoteCount, 0)
        XCTAssertTrue(overlay.isClickThrough)
    }
}
#endif
