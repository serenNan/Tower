import AVFoundation
import UIKit

/// 别的 App（语音输入法、来电）来占麦克风时，手机这边看得见哪些动静：只在用过麦克风的两分钟内记几点、什么事，不记声音、说了什么、是哪个输入法。取完证就删。
/// 记在 Documents/voice-signals.log，连着电脑时取：xcrun devicectl device copy from --domain-type appDataContainer
@MainActor
final class VoiceSignals: NSObject {
    static let file = URL.documentsDirectory.appending(path: "voice-signals.log")
    private let file: URL, room: Int, now: () -> Date
    private let writing = DispatchQueue(label: "tower.voice.signals", qos: .utility)
    private var watching: Timer?, until = Date.distantPast, mic = "关", heard: Date?, quiet = 0, stalled = false, shared: Bool?
    private static let clock: DateFormatter = {
        let clock = DateFormatter()
        clock.locale = Locale(identifier: "en_US_POSIX")
        clock.dateFormat = "MM-dd HH:mm:ss.SSS"
        return clock
    }()

    init(file: URL = VoiceSignals.file, room: Int = 200_000, now: @escaping () -> Date = Date.init) {
        self.file = file
        self.room = room
        self.now = now
        super.init()
        let center = NotificationCenter.default
        for name in [AVAudioSession.interruptionNotification, AVAudioSession.silenceSecondaryAudioHintNotification, AVAudioSession.routeChangeNotification, AVAudioSession.mediaServicesWereResetNotification,
                     UITextInputMode.currentInputModeDidChangeNotification, UIResponder.keyboardWillShowNotification, UIResponder.keyboardWillHideNotification,
                     UIApplication.willResignActiveNotification, UIApplication.didEnterBackgroundNotification, UIApplication.didBecomeActiveNotification] {
            center.addObserver(self, selector: #selector(happened), name: name, object: nil)
        }
    }

    /// 麦克风开着时每秒看一眼：有没有断了送、别的 App 有没有在放声音。
    func microphone(_ name: String?) {
        guard mic != name ?? "关" else { return }
        mic = name ?? "关"
        until = name == nil ? now() + 120 : .distantFuture
        note("麦克风\(mic)")
        (heard, quiet, stalled, shared) = (name == nil ? nil : now(), 0, false, nil)
        watching?.invalidate()
        watching = nil
        guard name != nil else { return }
        let timer = Timer(timeInterval: 1, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.look() } }
        RunLoop.main.add(timer, forMode: .common)                       // 滚动网页时也照样看
        watching = timer
    }

    /// 收到一段声音。系统不让听时送来的是一点起伏都没有的全零，屋里再安静也不会这样。
    func sound(_ decibels: Double) {
        if stalled { note("又有声音送来") }
        (heard, stalled) = (now(), false)
        if decibels > -119 {
            if quiet >= 5 { note("全零结束，持续 \(quiet) 段") }
            quiet = 0
        } else {
            quiet += 1
            if quiet == 5 { note("收到的全是零") }
        }
    }

    func look() {
        if let heard, !stalled, now().timeIntervalSince(heard) > 1 {
            stalled = true
            note("没有声音送来")
        }
        VoiceSession.queue.async { [weak self] in
            let other = AVAudioSession.sharedInstance().isOtherAudioPlaying
            Task { @MainActor in self?.others(other) }
        }
    }

    func others(_ playing: Bool) {
        guard mic != "关", shared != playing else { return }
        if shared != nil || playing { note(playing ? "别的 App 有声音" : "别的 App 没声音了") }
        shared = playing
    }

    @objc nonisolated private func happened(_ note: Notification) {
        let what = Self.name(note)
        Task { @MainActor in self.note(what) }
    }

    nonisolated static func name(_ note: Notification) -> String {
        let info = note.userInfo ?? [:]
        func number(_ key: String) -> String { (info[key] as? NSNumber)?.stringValue ?? "无" }
        switch note.name {
        case AVAudioSession.interruptionNotification:
            return "\(number(AVAudioSessionInterruptionTypeKey) == "1" ? "被打断" : "打断结束") 原因\(number(AVAudioSessionInterruptionReasonKey)) 选项\(number(AVAudioSessionInterruptionOptionKey))"
        case AVAudioSession.silenceSecondaryAudioHintNotification: return "系统提示让声 \(number(AVAudioSessionSilenceSecondaryAudioHintTypeKey))"
        case AVAudioSession.routeChangeNotification: return "声音通路变了 原因\(number(AVAudioSessionRouteChangeReasonKey))"
        case AVAudioSession.mediaServicesWereResetNotification: return "系统声音服务重启"
        case UITextInputMode.currentInputModeDidChangeNotification: return "键盘换了"
        case UIResponder.keyboardWillShowNotification: return "键盘出来"
        case UIResponder.keyboardWillHideNotification: return "键盘收起"
        case UIApplication.willResignActiveNotification: return "要离开"
        case UIApplication.didEnterBackgroundNotification: return "进后台"
        case UIApplication.didBecomeActiveNotification: return "回到眼前"
        default: return "别的"
        }
    }

    func note(_ what: String) {
        guard now() < until else { return }
        // 系统自带的听写会把键盘语言报成 dictation；别的输入法只报语言，看不出是哪家
        let page = UIApplication.shared.applicationState, keys = UITextInputMode.activeInputModes.contains { $0.primaryLanguage == "dictation" } ? "带听写" : "无听写"
        let line = "\(Self.clock.string(from: now())) \(what)｜麦\(mic) \(page == .active ? "眼前" : page == .background ? "后台" : "半退") \(keys)\n"
        writing.async { [file, room] in Self.write(line, file, room) }
    }

    func settle() { writing.sync {} }

    /// 写满就留后一半，不会越攒越大。
    nonisolated private static func write(_ line: String, _ file: URL, _ room: Int) {
        var all = (try? Data(contentsOf: file)) ?? Data()
        all.append(Data(line.utf8))
        if all.count > room { all = Data(all.suffix(room / 2).drop { $0 != 10 }.dropFirst()) }
        do { try all.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication]) } catch {
            VoiceBridge.log.error("占麦记录没写成：\(error.localizedDescription, privacy: .public)")
        }
    }
}
