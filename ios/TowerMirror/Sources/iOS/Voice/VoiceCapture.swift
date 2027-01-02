import AVFoundation
import os

/// 收音：转成 16k 单声道 16 位，每 0.1 秒交一段。开着才占麦克风；状态只在自己的队列上碰，不卡界面。
final class VoiceCapture: @unchecked Sendable {
    /// 原文是网页认得的麦克风错误名。
    enum Failure: String, Error { case denied = "NotAllowedError", missing = "NotFoundError", busy = "NotReadableError" }

    static let rate = 16000.0
    private static let log = Logger(subsystem: "com.serennan.towermirror", category: "voice")
    private let queue = VoiceSession.queue
    private var engine: AVAudioEngine?
    private var changes: NSObjectProtocol?
    #if DEBUG
    private var sample: VoiceSample?
    #endif

    /// 能不能用麦克风；第一次会弹系统询问。
    static func allowed() async -> Bool {
        #if DEBUG
        if VoiceSample.on { return true }
        #endif
        return await AVAudioApplication.requestRecordPermission()
    }

    func open(onChunk: @escaping @Sendable (Data) -> Void, onLost: @escaping @Sendable () -> Void) async throws {
        #if DEBUG
        if let next = VoiceSample.next(onChunk: onChunk) { queue.sync { sample?.stop(); sample = next }; return }
        #endif
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Void, Error>) in
            queue.async { done.resume(with: Result { try self.start(onChunk, onLost) }) }
        }
    }

    func close() { queue.async { self.stop() } }

    func running() async -> Bool {
        await withCheckedContinuation { done in
            queue.async {
                #if DEBUG
                if self.sample != nil { return done.resume(returning: true) }
                #endif
                done.resume(returning: self.engine?.isRunning == true)
            }
        }
    }

    private func start(_ onChunk: @escaping @Sendable (Data) -> Void, _ onLost: @escaping @Sendable () -> Void) throws {
        stop()
        do {
            try VoiceSession.take(self)
            try listen(onChunk, onLost)
        } catch {
            Self.log.error("收音没打开：\(error.localizedDescription, privacy: .public)")
            stop()
            throw error as? Failure ?? Failure.busy
        }
    }

    /// 接上当前的麦克风。换耳机、蓝牙切换时原地重接，不放开会话：放开再开会让蓝牙又切一次，来回打转。
    private func listen(_ onChunk: @escaping @Sendable (Data) -> Void, _ onLost: @escaping @Sendable () -> Void) throws {
        unplug()
        let engine = AVAudioEngine(), input = engine.inputNode, format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0, let chunker = VoiceChunker(from: format, emit: onChunk) else { throw Failure.missing }
        input.installTap(onBus: 0, bufferSize: AVAudioFrameCount(format.sampleRate / 10), format: format) { buffer, _ in chunker.add(buffer) }
        self.engine = engine
        changes = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil) { [weak self, weak engine] _ in
            self?.queue.async {
                guard let self, let engine, engine === self.engine else { return }
                Self.log.info("收音设备变了，重接")
                do { try self.listen(onChunk, onLost) } catch {
                    Self.log.error("重接失败：\(error.localizedDescription, privacy: .public)")
                    self.stop()
                    onLost()
                }
            }
        }
        engine.prepare()
        try engine.start()
    }

    private func unplug() {
        changes.map(NotificationCenter.default.removeObserver)
        changes = nil
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        engine = nil
    }

    private func stop() {
        #if DEBUG
        sample?.stop()
        sample = nil
        #endif
        unplug()
        VoiceSession.drop(self)
    }
}

/// 系统的音频占用，收音和念答案共用：都不用了才放开，免得一问一答之间开开关关、蓝牙跟着来回切。只在 queue 上碰。
enum VoiceSession {
    static let queue = DispatchQueue(label: "tower.voice", qos: .userInitiated)
    nonisolated(unsafe) private static var users: [ObjectIdentifier: AVAudioSession.Mode] = [:]

    static func take(_ user: AnyObject, mode: AVAudioSession.Mode = .default) throws {
        let session = AVAudioSession.sharedInstance()
        users[ObjectIdentifier(user)] = mode
        try tune()
        try session.setActive(true)
        guard session.isInputAvailable else { throw VoiceCapture.Failure.missing }
    }

    /// 有人在边念边听就用通话模式，提示音不能把它改回去，念到一半会变声；都念完了马上改回来，不然平时放音会变小。
    private static func tune() throws {
        let session = AVAudioSession.sharedInstance(), mode: AVAudioSession.Mode = users.values.contains(.videoChat) ? .videoChat : .default
        guard session.category != .playAndRecord || session.mode != mode else { return }
        // 和别的声音一起放，不打断用户正在听的；接了蓝牙耳机就用耳机的麦克风
        try session.setCategory(.playAndRecord, mode: mode, options: [.mixWithOthers, .defaultToSpeaker, .allowBluetoothHFP])
    }

    /// 声音从哪出、什么机型、音量多大：念第一段时记一笔，声音不对时好查。只有字、数字和下划线。
    static var how: String {
        var info = utsname()
        uname(&info)
        let model = withUnsafeBytes(of: &info.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
        let session = AVAudioSession.sharedInstance(), port = session.currentRoute.outputs.first?.portType.rawValue ?? "没有出口"
        let text = "\(model)_\(port)_\(Int(session.sampleRate / 1000))k_音量\(Int(session.outputVolume * 100))_\(session.mode.rawValue.replacingOccurrences(of: "AVAudioSessionMode", with: ""))"
        return String(text.map { $0.isLetter || $0.isNumber ? $0 : "_" }.prefix(60))
    }

    static func drop(_ user: AnyObject) {
        guard users.removeValue(forKey: ObjectIdentifier(user)) != nil else { return }
        do { try tune() } catch {
            Logger(subsystem: "com.serennan.towermirror", category: "voice").error("念完改回平时的声音没成：\(error.localizedDescription, privacy: .public)")
        }
        queue.asyncAfter(deadline: .now() + 0.6) {
            guard users.isEmpty else { return }
            do { try AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation) } catch {
                Logger(subsystem: "com.serennan.towermirror", category: "voice").error("放开麦克风时出错：\(error.localizedDescription, privacy: .public)")
            }
        }
    }
}

/// 把麦克风原始格式转成 16k 单声道，凑够 0.1 秒交一段。只在收音线程上用。
final class VoiceChunker: @unchecked Sendable {
    static let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: VoiceCapture.rate, channels: 1, interleaved: true)!
    static let bytes = Int(VoiceCapture.rate / 10) * 2
    private let converter: AVAudioConverter, emit: @Sendable (Data) -> Void
    private var kept = Data()

    init?(from format: AVAudioFormat, emit: @escaping @Sendable (Data) -> Void) {
        guard let converter = AVAudioConverter(from: format, to: Self.format) else { return nil }
        self.converter = converter
        self.emit = emit
    }

    func add(_ buffer: AVAudioPCMBuffer) {
        let room = AVAudioFrameCount(Double(buffer.frameLength) * VoiceCapture.rate / buffer.format.sampleRate) + 32
        guard let out = AVAudioPCMBuffer(pcmFormat: Self.format, frameCapacity: room) else { return }
        var given = false
        converter.convert(to: out, error: nil) { _, status in
            status.pointee = given ? .noDataNow : .haveData
            defer { given = true }
            return given ? nil : buffer
        }
        guard let samples = out.int16ChannelData?[0], out.frameLength > 0 else { return }
        kept.append(UnsafeBufferPointer(start: samples, count: Int(out.frameLength)))
        while kept.count >= Self.bytes {
            emit(Data(kept.prefix(Self.bytes)))
            kept = Data(kept.dropFirst(Self.bytes))
        }
    }
}

/// 一段声音比底噪响多少，0–1，给动效用：轻声说话也看得出起伏，一停就是 0。
struct VoiceMeter {
    private(set) var decibels = -120.0                      // 这一段的绝对音量，和平时说话比大小声用
    private var floor = 0.005                               // 底噪：安静下来马上跟下去，吵起来慢慢跟上来

    mutating func loud(_ chunk: Data) -> CGFloat {
        let sum = chunk.withUnsafeBytes { $0.bindMemory(to: Int16.self).reduce(0.0) { $0 + pow(Double($1) / 32768, 2) } }
        let level = (sum / Double(max(1, chunk.count / 2))).squareRoot()
        decibels = 20 * log10(max(level, 1e-6))
        floor = level < floor ? max(0.002, (floor + level) / 2) : min(0.025, floor * 1.006)
        return CGFloat(max(0, min(1, log2(max(level, 1e-6) / (floor * 2)) / 4)))
    }
}

#if DEBUG
/// 模拟器验证用：`-TOWER_VOICE_SAMPLE a.wav,b.wav` 每开一次麦放一段录音（16k 单声道），放完给静音；不碰电脑的麦克风。
final class VoiceSample: @unchecked Sendable {
    nonisolated(unsafe) private static var used = 0
    private let timer = DispatchSource.makeTimerSource(queue: DispatchQueue(label: "tower.voice.sample"))

    static var on: Bool { UserDefaults.standard.string(forKey: "TOWER_VOICE_SAMPLE") != nil }

    static func next(onChunk: @escaping @Sendable (Data) -> Void) -> VoiceSample? {
        guard let list = UserDefaults.standard.string(forKey: "TOWER_VOICE_SAMPLE") else { return nil }
        let files = list.split(separator: ",").map(String.init)
        defer { used += 1 }
        let sound = used < files.count ? (try? Data(contentsOf: URL(fileURLWithPath: files[used])))?.dropFirst(44) ?? Data() : Data()
        return VoiceSample(Data(count: VoiceChunker.bytes * 12) + sound, onChunk)
    }

    private init(_ sound: Data, _ onChunk: @escaping @Sendable (Data) -> Void) {
        var at = 0
        timer.schedule(deadline: .now(), repeating: 0.1)
        timer.setEventHandler {
            let part = sound.dropFirst(at).prefix(VoiceChunker.bytes)
            at += VoiceChunker.bytes
            onChunk(Data(part) + Data(count: VoiceChunker.bytes - part.count))
        }
        timer.resume()
    }

    func stop() { timer.cancel() }
}
#endif
