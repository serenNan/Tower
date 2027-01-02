import AVFoundation
import os

/// 边念边听：念的声音和麦克风走同一条通话通道，系统会把它自己的声音从麦克风里消掉，用户才能插嘴。状态只在 VoiceSession.queue 上碰。
final class VoiceTalk: @unchecked Sendable {
    typealias Chunk = @Sendable (Data) -> Void
    private static let log = Logger(subsystem: "com.serennan.towermirror", category: "voice")
    private let queue = VoiceSession.queue
    private var engine: AVAudioEngine?, player: AVAudioPlayerNode?, file: AVAudioFile?
    private var changes: NSObjectProtocol?
    #if DEBUG
    private var sample: VoiceSample?                        // 模拟器验证：不出声、不碰麦克风，只按时长走
    #endif
    private var onChunk: Chunk = { _ in }, onEnd: @Sendable (_ cut: Bool) -> Void = { _ in }
    var onHitch: @Sendable (String) -> Void = { _ in }      // 念到一半音频设备变了、重接过：告诉网页记一笔。只在开始用之前设一次
    private var round = 0                                   // 每放一段加一：旧的那段「放完了」不算数
    private var from: AVAudioFramePosition = 0, since: Date?  // 从哪一帧接着放、这次从几时开始放；停着时 since 为空

    /// 答案快来了，先把通道开好，念的时候不用再等。
    func warm(onChunk: @escaping Chunk) {
        queue.async {
            self.onChunk = onChunk
            do { try self.start() } catch { self.fail("边念边听没备好", error) }
        }
    }

    /// 返回这段有多少秒。
    func play(_ sound: Data, onChunk: @escaping Chunk, onEnd: @escaping @Sendable (_ cut: Bool) -> Void) async throws -> Double {
        try await withCheckedThrowingContinuation { (done: CheckedContinuation<Double, Error>) in
            queue.async {
                done.resume(with: Result {
                    do {
                        (self.onChunk, self.onEnd) = (onChunk, onEnd)
                        try self.start()
                        let file = try Self.open(sound)
                        (self.file, self.from) = (file, 0)
                        try self.speak()
                        return Double(file.length) / file.processingFormat.sampleRate
                    } catch { self.fail("边念边听没成", error); throw error }
                })
            }
        }
    }

    func hold() {
        queue.async {
            guard self.since != nil else { return }
            self.from = self.at
            self.since = nil
            self.round += 1
            self.player?.stop()
        }
    }

    func go() {
        queue.async {
            guard self.file != nil, self.since == nil else { return }
            do { try self.start(); try self.speak() } catch { self.fail("接着念没成", error) }
        }
    }

    /// 不念了；通道留着，等网页说这一轮过去了再用 stop 关。
    func hush() { queue.async { self.quiet() } }
    func stop() { queue.async { self.close() } }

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

    private var at: AVAudioFramePosition {
        guard let file else { return 0 }
        return min(file.length, from + AVAudioFramePosition((since.map { Date().timeIntervalSince($0) } ?? 0) * file.processingFormat.sampleRate))
    }

    private static func open(_ sound: Data) throws -> AVAudioFile {
        let wav = sound.starts(with: Data("RIFF".utf8)), url = FileManager.default.temporaryDirectory.appendingPathComponent("tower-voice-\(UUID().uuidString).\(wav ? "wav" : "mp3")")
        try sound.write(to: url)
        defer { try? FileManager.default.removeItem(at: url) }      // 打开之后就不再需要文件名
        return try AVAudioFile(forReading: url)
    }

    private func start() throws {
        #if DEBUG
        if sample != nil { return }
        #endif
        if engine?.isRunning == true { return }
        unplug()                                            // 设备刚变、引擎已停但通知还没到：整条重开
        #if DEBUG
        if VoiceSample.on { sample = .next(onChunk: { [weak self] in self?.onChunk($0) }); return }
        #endif
        try VoiceSession.take(self, mode: .videoChat)
        let engine = AVAudioEngine(), input = engine.inputNode
        try input.setVoiceProcessingEnabled(true)
        input.voiceProcessingOtherAudioDuckingConfiguration = .init(enableAdvancedDucking: false, duckingLevel: .min)   // 别的声音尽量别压低
        var format = input.outputFormat(forBus: 0)
        if format.channelCount > 2, let one = AVAudioFormat(standardFormatWithSampleRate: format.sampleRate, channels: 1) { format = one }      // 喇叭接不了那么多声道
        guard format.sampleRate > 0, format.channelCount > 0, let chunker = VoiceChunker(from: format, emit: { [weak self] in self?.onChunk($0) }) else { throw VoiceCapture.Failure.missing }
        input.installTap(onBus: 0, bufferSize: AVAudioFrameCount(format.sampleRate / 10), format: format) { buffer, _ in chunker.add(buffer) }
        // 消回声要求喇叭那头和麦克风这头的格式一样，不会自己对齐：不接这一下，消不掉自己的声音，放出来也发闷
        engine.connect(engine.mainMixerNode, to: engine.outputNode, format: format)
        engine.prepare()
        try engine.start()
        self.engine = engine
        changes = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil) { [weak self, weak engine] _ in
            self?.queue.async {
                guard let self, let engine, engine === self.engine, !engine.isRunning else { return }
                self.restart()
            }
        }
    }

    /// 换耳机、蓝牙切换：整条重开，从断的地方接着念。
    private func restart() {
        Self.log.info("念的时候音频设备变了，重接")
        let speaking = since != nil
        from = at
        since = nil
        unplug()
        do {
            try start()
            if speaking { try speak(); onHitch("设备变了") }
        } catch { fail("重接没成", error) }
    }

    private func speak() throws {
        guard let file else { throw VoiceCapture.Failure.busy }
        round += 1
        let mine = round, left = file.length - from
        guard left > 0 else { return finish(mine) }
        since = Date()
        #if DEBUG
        if sample != nil { return queue.asyncAfter(deadline: .now() + Double(left) / file.processingFormat.sampleRate) { self.finish(mine) } }
        #endif
        guard let engine, engine.isRunning else { throw VoiceCapture.Failure.busy }
        player.map(engine.detach)
        let player = AVAudioPlayerNode()
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: file.processingFormat)
        self.player = player
        player.scheduleSegment(file, startingFrame: from, frameCount: AVAudioFrameCount(left), at: nil, completionCallbackType: .dataPlayedBack) { [weak self] _ in
            self?.queue.async { self?.finish(mine) }
        }
        player.play()
    }

    private func finish(_ mine: Int) {
        guard mine == round, file != nil else { return }
        quiet()
        onEnd(false)
    }

    private func quiet() {
        round += 1
        (file, since, from) = (nil, nil, 0)
        player?.stop()
    }

    private func unplug() {
        #if DEBUG
        sample?.stop()
        sample = nil
        #endif
        changes.map(NotificationCenter.default.removeObserver)
        changes = nil
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        (engine, player) = (nil, nil)
    }

    /// 还没念完就关的，也要说一声，不然网页一直当它在念。
    private func close() {
        let cut = file != nil
        quiet()
        unplug()
        VoiceSession.drop(self)
        if cut { onEnd(true) }
    }

    private func fail(_ what: String, _ error: Error) {
        Self.log.error("\(what, privacy: .public)：\(error.localizedDescription, privacy: .public)")
        close()
    }
}
