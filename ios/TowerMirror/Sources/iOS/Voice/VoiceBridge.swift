import AVFoundation
import Combine
import WebKit
import os

/// 网页语音的手机端：收音、听写和动效在手机上做，断句和问答仍归网页。只认自家页面的主框架。
@MainActor
final class VoiceBridge: NSObject, WKScriptMessageHandlerWithReply {
    static let name = "towerVoice"
    static let log = Logger(subsystem: "com.serennan.towermirror", category: "voice")
    /// 眼下开着哪条麦克风：平时收音的，还是边念边听的。
    enum Channel { case capture, talk }
    weak var host: WebViewController?
    let capture = VoiceCapture(), talk = VoiceTalk()
    let island = VoiceIsland(), ear: PhoneEar
    private var meter = VoiceMeter()
    private let glow = VoiceGlow(), cue = VoiceCue()
    private(set) var channel: Channel? {
        didSet {
            if channel != .capture { between = nil }
            signals.microphone(channel.map { $0 == .talk ? "边念边听" : "收音" })
        }
    }
    let signals = VoiceSignals()
    /// 换页时麦克风不关，录到的先攒着，新页面一开麦就补给它：他正说着的话不缺字。
    private var between: Data?
    /// 没有新页面来接，最多攒这么久就关麦克风。
    var bridgeTime: Duration = .seconds(6)
    /// 平时那只麦克风是哪次开的、现在听的归哪一页。
    private var mic = 0, micPage = 0, holds = 0
    // 锁屏、切走后的事，见 VoiceBridge+Away。left：要还给网页的；wants：网页这期间想开哪条麦克风，回来照着摆；press：网页还没交过来时在卡片上按的
    enum Press { case mute, end }
    var away = false, returning = false, round = 0, pocket: VoicePocket?, left: String?, wants = (ear: false, talk: false), press: Press?
    private(set) var ticket = 0               // 换页、进后台、上锁就作废还在路上的开麦
    private var opens = 0
    private var lock: AnyCancellable?, settled: AnyCancellable?
    private var fading: Task<Void, Never>?
    private var installing: Task<Void, Never>?
    private var installed = false
    private var hasPage = false              // 眼前有一页活着的网页：冷启动还没出来、进程刚被收掉时没有

    init(host: WebViewController, ear: PhoneEar = PhoneEar()) {
        self.host = host
        self.ear = ear
        super.init()
        let center = NotificationCenter.default
        center.addObserver(self, selector: #selector(leave), name: UIApplication.didEnterBackgroundNotification, object: nil)
        center.addObserver(self, selector: #selector(resign), name: UIApplication.willResignActiveNotification, object: nil)
        center.addObserver(self, selector: #selector(back), name: UIApplication.didBecomeActiveNotification, object: nil)
        center.addObserver(self, selector: #selector(interrupted), name: AVAudioSession.interruptionNotification, object: nil)
        VoiceIslandIntent.press = { [weak self] in self?.pressed(ends: $0) ?? false }
        StartVoiceIntent.go = { [weak self] in self?.talkIfAsked() }
        island.onTrouble = { [weak self] why in self?.pocket?.tell("__tnIsland('\(why)')") }
    }

    func attach(to view: UIView) {
        glow.frame = view.bounds
        glow.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(glow)
        glow.push = { [weak host] start in if let page = host?.webView { VoiceGlowWave.push(page, from: start) } }
        talk.onHitch = { [weak self] why in Task { @MainActor in if let self { self.tell("window.__tnHitch?.('\(why)')", self.ticket) } } }
        lock = host?.model.$locked.dropFirst().removeDuplicates().sink { [weak self] in self?.lockChanged($0) }
        // 通知来的时候值还没真正改过来，晚一拍再看
        settled = host?.model.$arriving.dropFirst().filter { !$0 }.sink { [weak self] _ in Task { self?.talkIfAsked() } }
    }

    /// 锁屏页只是盖在网页上面，下面的语音要自己停：不听，也不念。
    private func lockChanged(_ locked: Bool) {
        if locked { away ? goHome() : release() }
        tell(locked ? "window.__tnVoiceLock?.()" : "window.__tnEarBack?.()", ticket)
        if !locked { Task { talkIfAsked() } }
    }

    /// 按了锁屏按钮、侧边按钮：网页在眼前、没上锁、不会马上重载，才叫它听；这会儿不行的，换页、解锁、回到眼前时再来看一次。
    func talkIfAsked() {
        guard !away, allowed, hasPage, let host, !host.model.arriving, !host.model.reconnecting, let page = host.webView.url, host.trustedMirror(page),
              let until = StartVoiceIntent.wish.take() else { return }
        host.model.showSettings = false
        host.webView.evaluateJavaScript("window.__tnTalk?window.__tnTalk():window.__tnWish=\(Int(until.timeIntervalSince1970 * 1000));0", completionHandler: nil)
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) async -> (Any?, String?) {
        let frame = message.frameInfo, origin = frame.securityOrigin
        guard let host, frame.isMainFrame, let page = host.webView.url, host.trustedMirror(page),
              LinkPolicy.captureMatches(page, scheme: origin.protocol, host: origin.host, port: origin.port),
              let body = message.body as? [String: Any] else { return (nil, "不是 Tower 页面") }
        guard let got = await answer(body) else { return (nil, "不认识的请求") }
        return (got, nil)
    }

    /// 网页和锁屏后那份脚本说的是同一套话。在后台时不换麦克风：系统不让后台新开，关了就再也开不回来。
    func answer(_ body: [String: Any]) async -> [String: Any]? {
        switch body["op"] as? String {
        case "open":
            guard away else { return await open() }
            wants.ear = true
            return channel == nil ? ["error": VoiceCapture.Failure.busy.rawValue] : await means()
        case "close": if away { wants.ear = false } else { shut(.capture) }
        case "recognize": return await body["model"] as? Bool == true ? listen(body) : recognize(body)
        case "ready":
            guard allowed || away else { return ["error": "现在不听"] }
            do { try await ear.warm(names: names(body)) } catch { return failed("装手机模型", error) }
        case "phase":
            let phase = body["phase"] as? String ?? ""
            // 网页还没交过来时按的静音，网页自己不知道：它报的状态不能把卡片改回「在听」
            island.show(phase: press == .mute ? "muted" : phase, muted: press == .mute || body["muted"] as? Bool == true)
            if away {
                wants.talk = body["talk"] as? Bool == true
                return ["locked": false, "cutin": channel == .talk, "cue": true]
            }
            show(phase, from: spot(body))
            if body["talk"] as? Bool == true, allowed { warm() } else { shut(.talk) }
            return ["locked": host?.model.locked ?? true, "cutin": true, "cue": true]          // 上着锁时才加载的页面，靠这个知道别念
        case "words": island.say(asked: body["asked"] as? String ?? "", said: body["said"] as? String ?? "", pop: body["pop"] as? Bool, stay: body["stay"] as? Double)
        case "play": return await play(body)
        case "cue":
            if allowed || away, let sound = (body["audio"] as? String).flatMap({ Data(base64Encoded: $0) }) { cue.ring(sound) }
        case "look": if VoiceBallLook.save(body) { island.redraw() }
        case "hold": talk.hold()
        case "go": talk.go()
        case "hush":
            talk.hush()
            pocket?.stopSound()
        default: return nil
        }
        return [:]
    }

    /// 先放开平时的麦克风，两条通道别抢。
    func warm() {
        capture.close()
        talk.warm(onChunk: chunks(ticket))
        channel = .talk
    }

    func shut(_ one: Channel) {
        if one == .capture { capture.close() } else { talk.stop() }
        if channel == one { channel = nil }
    }

    /// 换页：旧页面来不及说一声，由这里放开麦克风；彩光留一会儿等新页面接上，免得一闪一闪。
    func pageChanged() {
        host?.model.pageArrived()
        hasPage = true
        if away { return }                                       // 网页在后台被系统收掉重载：App 正接着办，不受影响
        if channel == .capture, allowed, let host, let page = host.webView.url, host.trustedMirror(page) { hold() } else { letGo() }
        talkIfAsked()
    }

    /// 正在两页之间：这时走开没有网页能交接。
    var changing: Bool { between != nil }

    private func hold() {
        ticket += 1
        cue.stop()
        fade()
        guard between == nil else { return }                    // 还没人来接又换了一页：接着攒，时间从头一次换页算
        between = Data()
        holds += 1
        let mine = holds
        Task { [weak self, bridgeTime] in
            try? await Task.sleep(for: bridgeTime)
            if let self, mine == self.holds, self.between != nil { self.release() }
        }
    }

    /// 网页进程被系统收掉，马上要重载：先放开麦克风，等新页面。
    func pageLost() {
        hasPage = false
        if !away { letGo() }
    }

    private func letGo() {
        release()
        fade()
    }

    private func fade() {
        fading?.cancel()
        fading = Task { [weak self] in
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { self?.glow.show(nil) }
        }
    }

    private func show(_ phase: String, from start: CGPoint?) {
        fading?.cancel()
        glow.show(VoiceGlow.Mood(phase: phase), from: start)
    }

    /// 网页报来的圆钮中心，换到光效那层的坐标；不在屏幕里的不认。
    private func spot(_ body: [String: Any]) -> CGPoint? {
        guard let page = host?.webView, let x = body["x"] as? Double, let y = body["y"] as? Double else { return nil }
        let at = page.convert(CGPoint(x: x, y: y), to: glow)
        return glow.bounds.contains(at) ? at : nil
    }

    /// 换页、进后台、上锁、来电话：不听也不念，还在路上的开麦作废。
    func release() {
        ticket += 1
        shut(.capture)
        shut(.talk)
        cue.stop()
    }

    private var allowed: Bool { host?.model.locked == false && UIApplication.shared.applicationState != .background }

    private func chunks(_ mine: Int) -> @Sendable (Data) -> Void {
        { [weak self] chunk in Task { @MainActor in self?.pass(chunk, mine) } }
    }

    /// 念一段，念的时候也听着；开不了就让网页自己放。
    private func play(_ body: [String: Any]) async -> [String: Any] {
        guard away ? channel == .talk : allowed, let sound = (body["audio"] as? String).flatMap({ Data(base64Encoded: $0) }) else { return ["error": "现在不能念"] }
        pocket?.stopSound()
        let mine = ticket
        do {
            let length = try await talk.play(sound, onChunk: chunks(mine)) { [weak self] cut in
                Task { @MainActor in self?.tell("window.__tnSaid?.(\(cut))", mine) }
            }
            guard mine == ticket else { return ["error": "AbortError"] }
            channel = .talk
            return ["length": length, "how": VoiceSession.how]
        } catch {
            if mine == ticket, channel == .talk { channel = nil }
            return ["error": error.localizedDescription]
        }
    }

    func open() async -> [String: String] {
        guard host?.model.locked == false else { return ["error": "locked"] }
        guard UIApplication.shared.applicationState != .background else { return ["error": "AbortError"] }
        if between != nil, await capture.running() {
            let mine = ticket, state = await means()
            guard mine == ticket else { return ["error": "AbortError"] }
            if let late = between {                                                  // 先交回话，后面的声音才送得到
                between = nil
                micPage = ticket
                return state.merging(["late": late.base64EncodedString()]) { $1 }
            }
        }
        between = nil                                                                // 收音已经停了：重新开，没有可补的
        opens += 1
        let mine = ticket, turn = opens
        guard await VoiceCapture.allowed() else { return ["error": VoiceCapture.Failure.denied.rawValue] }
        guard mine == ticket else { return ["error": "AbortError"] }       // 等询问时换了页：别去抢新页面的麦克风
        do {
            mic = turn
            micPage = mine
            try await capture.open(onChunk: { [weak self] chunk in Task { @MainActor in self?.hear(chunk, turn) } }, onLost: { [weak self] in
                Task { @MainActor in
                    guard let self, turn == self.mic, self.between != nil || self.micPage == self.ticket else { return }
                    if self.channel == .capture { self.channel = nil }
                    self.tell("window.__tnEarLost?.()", self.micPage)
                }
            })
            if mine == ticket { channel = .capture }
        } catch { return ["error": (error as? VoiceCapture.Failure ?? .busy).rawValue] }
        let state = mine == ticket ? await means() : [:]
        if mine == ticket { return state }
        if turn == opens { capture.close() }                               // 后面没有新的开麦才由这里放开
        return ["error": "AbortError"]
    }

    private func hear(_ chunk: Data, _ turn: Int) {
        guard turn == mic else { return }
        guard between != nil else { return pass(chunk, micPage) }
        between?.append(chunk)
        _ = meter.loud(chunk)
        signals.sound(meter.decibels)                                                // 攒着也算收到了，不然换页会记成断了
    }

    private func pass(_ chunk: Data, _ mine: Int) {
        let loud = meter.loud(chunk)
        signals.sound(meter.decibels)
        if !away { glow.hear(loud) }
        island.hear(loud, decibels: meter.decibels)
        tell("window.__tnEar?.('\(chunk.base64EncodedString())')", mine)
    }

    func tell(_ script: String, _ mine: Int) {
        guard mine == ticket else { return }
        if let pocket { return pocket.tell(script) }
        host?.webView.evaluateJavaScript(script, completionHandler: nil)
    }

    /// 手机这边拿什么听：自带听写能不能用，送没送识别模型。
    private func means() async -> [String: String] { ["dictation": await dictation(), "model": ear.kind?.rawValue ?? "", "keep": "1"] }

    private func names(_ body: [String: Any]) -> [String] { Array((body["names"] as? [String] ?? []).prefix(100)) }

    /// ready 能用；installing 正在后台下载，先用电脑；old 系统不支持。
    private func dictation() async -> String {
        guard #available(iOS 26, *) else { return "old" }
        if installed { return "ready" }
        if installing != nil { return "installing" }
        do {
            guard let missing = try await PhoneDictation.missing() else { installed = true; return "ready" }
            installing = Task { [weak self] in
                do { try await missing.downloadAndInstall(); self?.installed = true } catch {
                    Self.log.error("中文听写没装上：\(error.localizedDescription, privacy: .public)")
                }
                self?.installing = nil
            }
            return "installing"
        } catch {
            Self.log.error("手机听写不可用：\(error.localizedDescription, privacy: .public)")
            return "old"
        }
    }

    private func recognize(_ body: [String: Any]) async -> [String: String] {
        guard #available(iOS 26, *), let sound = (body["audio"] as? String).flatMap({ Data(base64Encoded: $0) }) else { return ["error": "用不了"] }
        do { return ["text": try await PhoneDictation.text(sound, names: names(body))] } catch { return failed("听写", error) }
    }

    /// 用手机上的模型听一句。skip：太长这类它本来就听不了的，不算坏。
    private func listen(_ body: [String: Any]) async -> [String: Any] {
        guard let sound = (body["audio"] as? String).flatMap({ Data(base64Encoded: $0) }) else { return ["error": "没有声音"] }
        do { return ["text": try await ear.text(sound, names: names(body))] } catch EarTrouble.tooLong { return ["error": "太长", "skip": true] } catch { return failed("手机模型", error) }
    }

    private func failed(_ what: String, _ error: Error) -> [String: String] {
        Self.log.error("\(what, privacy: .public)失败：\(error.localizedDescription, privacy: .public)")
        let why = error as NSError
        return ["error": "\(why.code < 0 ? "负" : "")\(why.code.magnitude) \(why.domain)"]      // 网页记进语音日志：只留字和数字，太长截掉尾巴，所以编号在前
    }

    @objc private func leave() {
        if goAway() { return }
        island.end()
        release()
        ear.tight()
        tell("window.__tnSaid?.(true)", ticket)                  // true：是掐断，不是念完
    }

    /// 来电话、别的 App 抢麦克风：先停；结束了让网页接着听。
    @objc nonisolated private func interrupted(_ note: Notification) {
        let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
        Task { @MainActor in
            if away {
                if raw == AVAudioSession.InterruptionType.began.rawValue { returning ? goHome() : quit() }          // 后台停了就开不回来，等用户回来
            } else if raw == AVAudioSession.InterruptionType.began.rawValue {
                release()
                tell("window.__tnSaid?.(true);window.__tnEarLost?.()", ticket)
            } else if host?.model.locked == false { tell("window.__tnEarBack?.()", ticket) }
        }
    }
}
