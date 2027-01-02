#if os(iOS)
import AVFoundation
import WebKit
import XCTest
@testable import TowerMirror

@MainActor
final class VoiceBridgeTests: XCTestCase {
    func testMicrophoneSoundBecomesTenthsOfASecondAt16k() throws {
        let format = try XCTUnwrap(AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 1))
        nonisolated(unsafe) var chunks: [Data] = []
        let chunker = try XCTUnwrap(VoiceChunker(from: format) { chunks.append($0) })
        for part in 0..<10 {
            let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 4800))
            buffer.frameLength = 4800
            for i in 0..<4800 { buffer.floatChannelData![0][i] = 0.5 * sin(Float(part * 4800 + i) * 2 * .pi * 440 / 48000) }
            chunker.add(buffer)
        }
        XCTAssertGreaterThanOrEqual(chunks.count, 9)
        XCTAssertTrue(chunks.allSatisfy { $0.count == 3200 })
        var meter = VoiceMeter()
        XCTAssertGreaterThan(meter.loud(chunks[5]), 0.9)
        XCTAssertEqual(meter.loud(Data(count: 3200)), 0)
    }

    /// 动效跟着说话声走：响的比轻的高，轻声也看得见，停下来归零，一直嗡嗡响的底噪过一会儿就不算。
    func testMeterFollowsTheVoiceAboveTheRoom() {
        func hum(_ size: Double) -> Data {
            [Int16](unsafeUninitializedCapacity: 1600) { room, count in
                for i in 0..<1600 { room[i] = Int16(size * 1.414 * 32767 * sin(Double(i) * 2 * .pi * 200 / 16000)) }
                count = 1600
            }.withUnsafeBytes { Data($0) }
        }
        var meter = VoiceMeter()
        for _ in 0..<20 { XCTAssertEqual(meter.loud(hum(0.003)), 0) }
        let soft = meter.loud(hum(0.015)), mid = meter.loud(hum(0.05)), high = meter.loud(hum(0.15))
        XCTAssertGreaterThan(soft, 0.15)
        XCTAssertGreaterThan(mid, soft + 0.15)
        XCTAssertGreaterThan(high, mid + 0.15)
        XCTAssertEqual(meter.loud(hum(0.003)), 0)
        for _ in 0..<350 { _ = meter.loud(hum(0.02)) }
        XCTAssertLessThan(meter.loud(hum(0.02)), 0.05)
    }

    /// 边念边听时响提示音，不能把通话模式改掉；念完了平时收音再改回来。
    func testChimeKeepsTheCallModeWhileTalking() {
        let talk = NSObject(), chime = NSObject(), session = AVAudioSession.sharedInstance()
        VoiceSession.queue.sync {
            try? VoiceSession.take(talk, mode: .videoChat)
            XCTAssertEqual(session.mode, .videoChat)
            try? VoiceSession.take(chime)
            XCTAssertEqual(session.mode, .videoChat)
            XCTAssertNotNil(VoiceSession.how.range(of: #"^\w{1,60}$"#, options: .regularExpression), VoiceSession.how)
            VoiceSession.drop(talk)
            XCTAssertEqual(session.mode, .default)
            VoiceSession.drop(chime)
        }
    }

    func testGlowFollowsThePhaseAndStopsWhenOff() {
        let glow = VoiceGlow(frame: CGRect(x: 0, y: 0, width: 390, height: 844))
        XCTAssertTrue(glow.isHidden)
        for (phase, mood) in [("opening", VoiceGlow.Mood.listening), ("listening", .listening), ("hearing", .hearing), ("recognizing", .thinking),
                              ("thinking", .thinking), ("speaking", .speaking)] {
            glow.show(VoiceGlow.Mood(phase: phase))
            XCTAssertEqual(glow.mood, mood)
            XCTAssertFalse(glow.isHidden)
        }
        XCTAssertFalse(glow.isUserInteractionEnabled)
        for phase in ["muted", "off", "denied", "elsewhere", "lost", "别的"] { XCTAssertNil(VoiceGlow.Mood(phase: phase)) }
    }

    /// 启动光浪只在刚打开时放一次：一问一答、换页接着听都不重放；放完什么都不留。
    func testOpeningWavePlaysOnce() async throws {
        try XCTSkipIf(VoiceGlow.still, "这台设备关了动态效果")
        let glow = VoiceGlow(frame: CGRect(x: 0, y: 0, width: 390, height: 844)), page = UIView(frame: CGRect(x: 0, y: 0, width: 390, height: 844))
        var pushed = 0
        glow.push = { pushed += 1; VoiceGlowWave.push(page, from: $0) }
        let layers = glow.layer.sublayers?.count
        glow.show(.listening)
        for mood in [VoiceGlow.Mood.hearing, .thinking, .speaking, .listening] { glow.show(mood) }
        glow.show(nil)
        glow.show(.listening)
        XCTAssertEqual(pushed, 1)
        try await wait { glow.layer.sublayers?.count == layers && page.transform.isIdentity && !page.clipsToBounds }
        XCTAssertEqual(page.layer.cornerRadius, 0)
    }

    /// 光浪从圆钮所在的位置展开，起手和圆钮一样大，页面朝反方向让；旧网页没报位置就从右边出来。
    func testOpeningWaveStartsAtTheButton() throws {
        try XCTSkipIf(VoiceGlow.still, "这台设备关了动态效果")
        for (spot, center) in [(CGPoint(x: 352, y: 694), CGPoint(x: 352, y: 694)), (CGPoint(x: 324, y: 822), CGPoint(x: 324, y: 822)), (nil, CGPoint(x: 390, y: 844 * 0.27))] as [(CGPoint?, CGPoint)] {
            let glow = VoiceGlow(frame: CGRect(x: 0, y: 0, width: 390, height: 844))
            var pushed: CGPoint?
            glow.push = { pushed = $0 }
            glow.show(.listening, from: spot)
            let front = try XCTUnwrap(glow.layer.sublayers?.compactMap { $0.animation(forKey: "fade") == nil ? nil : $0.mask }.first)
            XCTAssertEqual(front.position.x, center.x, accuracy: 0.5)
            XCTAssertEqual(front.position.y, center.y, accuracy: 0.5)
            XCTAssertEqual(try XCTUnwrap(pushed).x, center.x, accuracy: 0.5)
            let grow = try XCTUnwrap(front.animation(forKey: "grow") as? CABasicAnimation)
            XCTAssertEqual(try XCTUnwrap(grow.fromValue as? CGFloat) * front.bounds.width, 44, accuracy: 0.5)
        }
    }

    /// 页面朝光浪来的反方向让：圆钮在右下就往左上让。
    func testPageLeansAwayFromTheButton() {
        let page = UIView(frame: CGRect(x: 0, y: 0, width: 390, height: 844))
        VoiceGlowWave.push(page, from: CGPoint(x: 352, y: 694))
        let moves = (page.layer.animationKeys() ?? []).compactMap { page.layer.animation(forKey: $0) as? CAKeyframeAnimation }.filter { $0.keyPath == "transform" }
        let first = moves.compactMap { $0.values?.dropFirst().first as? NSValue }.first?.caTransform3DValue
        XCTAssertLessThan(first?.m41 ?? 1, -1)
        XCTAssertLessThan(first?.m42 ?? 1, -1)
    }

    /// 边念边听：能停、能从停的地方接着念，念完只报一次；叫停的不算念完。用假麦克风，不出声。
    func testAnswerCanBeHeldAndResumed() async throws {
        UserDefaults.standard.set("", forKey: "TOWER_VOICE_SAMPLE")
        defer { UserDefaults.standard.removeObject(forKey: "TOWER_VOICE_SAMPLE") }
        let format = VoiceChunker.format, url = FileManager.default.temporaryDirectory.appendingPathComponent("a.wav")
        do {
            let file = try AVAudioFile(forWriting: url, settings: format.settings, commonFormat: .pcmFormatInt16, interleaved: true)
            let quiet = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 9600))
            quiet.frameLength = 9600
            try file.write(from: quiet)
        }
        let sound = try Data(contentsOf: url), talk = VoiceTalk()
        nonisolated(unsafe) var ends = 0, chunks = 0, cuts: [Bool] = []
        let length = try await talk.play(sound, onChunk: { _ in chunks += 1 }, onEnd: { ends += 1; cuts.append($0) })
        XCTAssertEqual(length, 0.6, accuracy: 0.01)
        try await Task.sleep(for: .seconds(0.2))
        talk.hold()
        try await Task.sleep(for: .seconds(0.8))
        XCTAssertEqual(ends, 0, "停着时不能算念完，掐断：\(cuts)")
        XCTAssertGreaterThan(chunks, 3, "念着、停着都要听得见")
        talk.go()
        try await wait { ends == 1 }
        _ = try await talk.play(sound, onChunk: { _ in }, onEnd: { ends += 1; cuts.append($0) })
        talk.hush()
        try await Task.sleep(for: .seconds(0.8))
        XCTAssertEqual(ends, 1, "网页自己叫停的不用再报")
        _ = try await talk.play(sound, onChunk: { _ in }, onEnd: { ends += 1; cuts.append($0) })
        talk.stop()
        try await wait { ends == 2 }
        XCTAssertEqual(cuts, [false, true], "念完和掐断要分得清")
    }

    /// 只认自家页面：别的网站喊同样的话，既开不了麦也亮不了灯。
    func testOnlyTowerPagesCanUseTheMicrophone() async throws {
        let model = AppModel()
        model.settings.candidates = ["http://tower.test:8792"]
        let controller = WebViewController(model: model)
        controller.loadViewIfNeeded()
        controller.webView.navigationDelegate = nil          // 平时外站根本打不开；这里放进来，专测桥自己的把关
        let home = "http://tower.test:8792/voice"
        for (page, allowed) in [(home, true), ("https://example.test/voice", false)] {
            let url = try XCTUnwrap(URL(string: page))
            controller.webView.loadHTMLString("<p>页面</p>", baseURL: url)
            try await wait { controller.webView.url?.host == url.host && !controller.webView.isLoading }
            let got = try? await controller.webView.callAsyncJavaScript(
                "return await webkit.messageHandlers.towerVoice.postMessage({op:'phase',phase:'listening'}).then(()=>'行',e=>String(e))", contentWorld: .page) as? String
            XCTAssertEqual(got == "行", allowed, "\(page) \(got ?? "")")
        }
    }

    /// 上了锁就放开麦克风、不让再开；解锁后照常。声音来自静音样本，不碰真麦克风。
    func testLockedAppDoesNotListen() async throws {
        UserDefaults.standard.set("none", forKey: "TOWER_VOICE_SAMPLE")
        defer { UserDefaults.standard.removeObject(forKey: "TOWER_VOICE_SAMPLE") }
        let model = AppModel()
        model.settings.candidates = ["http://tower.test:8792"]
        model.locked = false
        let controller = WebViewController(model: model)
        controller.loadViewIfNeeded()
        controller.webView.navigationDelegate = nil
        controller.webView.loadHTMLString("<p>页面</p>", baseURL: URL(string: "http://tower.test:8792/voice"))
        try await wait { controller.webView.url?.host == "tower.test" && !controller.webView.isLoading }
        func run(_ script: String) async throws -> String {
            try await controller.webView.callAsyncJavaScript(script, contentWorld: .page) as? String ?? ""
        }
        let open = "const got=await webkit.messageHandlers.towerVoice.postMessage({op:'open'});return got.error||'开了'"
        let heard = "const at=window.n;await new Promise(ok=>setTimeout(ok,500));return window.n>at?'有声':'没声'"
        _ = try await run("window.n=0;window.log='';window.__tnEar=()=>window.n++;window.__tnVoiceLock=()=>window.log+='锁';window.__tnEarBack=()=>window.log+='开';return ''")
        var got = try await run(open)
        XCTAssertEqual(got, "开了")
        got = try await run(heard)
        XCTAssertEqual(got, "有声")
        model.locked = true
        got = try await run("await new Promise(ok=>setTimeout(ok,300));" + heard)
        XCTAssertEqual(got, "没声")
        got = try await run(open)
        XCTAssertEqual(got, "locked")
        got = try await run("return String((await webkit.messageHandlers.towerVoice.postMessage({op:'phase',phase:'muted'})).locked)")
        XCTAssertEqual(got, "true", "上着锁时才加载的页面也要能知道")
        model.locked = false
        got = try await run(open)
        XCTAssertEqual(got, "开了")
        got = try await run("return window.log")
        XCTAssertEqual(got, "锁开")
        controller.voice.pageChanged()
        got = try await run("await new Promise(ok=>setTimeout(ok,300));" + heard)
        XCTAssertEqual(got, "没声", "换页要放开麦克风")
    }

    private func wait(_ ready: () -> Bool) async throws {
        for _ in 0..<100 where !ready() { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(ready())
    }
}
#endif
