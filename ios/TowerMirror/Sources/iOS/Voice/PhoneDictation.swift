import AVFoundation
import Speech

/// 手机本机听写：声音不出手机。会话名当提示词，免得听成同音字；没有人声返回空。
@available(iOS 26, macOS 26, *)
enum PhoneDictation {
    enum Failure: Error { case unsupported, badAudio }

    private static func transcriber() async throws -> DictationTranscriber {
        guard let locale = await DictationTranscriber.supportedLocale(equivalentTo: Locale(identifier: "zh-CN")) else { throw Failure.unsupported }
        return DictationTranscriber(locale: locale, contentHints: [.shortForm], transcriptionOptions: [.punctuation],
                                    reportingOptions: [], attributeOptions: [])
    }

    /// 系统默认只许同时听写两路，多了就报错；提前听写、边说边写叠在一起会超。iOS 27 起可以不受这个限制。
    private static var options: SpeechAnalyzer.Options {
        if #available(iOS 27, macOS 27, *) { return .init(priority: .userInitiated, modelRetention: .lingering, ignoresResourceLimits: true) }
        return .init(priority: .userInitiated, modelRetention: .lingering)
    }

    /// 还差什么没装；nil 就是能直接用。
    static func missing() async throws -> AssetInstallationRequest? {
        try await AssetInventory.assetInstallationRequest(supporting: [transcriber()])
    }

    /// 16k 单声道 16 位的一句话 → 文字。
    static func text(_ pcm: Data, names: [String]) async throws -> String {
        let writer = try await transcriber()
        let analyzer = SpeechAnalyzer(modules: [writer], options: options)
        let context = AnalysisContext()
        context.contextualStrings[.general] = names
        try await analyzer.setContext(context)
        let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [writer])
        let sound = try buffer(pcm, as: format)
        async let heard = writer.results.reduce(into: "") { $0 += String($1.text.characters) }
        let input = AsyncStream { feed in feed.yield(AnalyzerInput(buffer: sound)); feed.finish() }
        do {
            if let end = try await analyzer.analyzeSequence(input) { try await analyzer.finalizeAndFinish(through: end) } else { await analyzer.cancelAndFinishNow() }
        } catch {
            await analyzer.cancelAndFinishNow()      // 让等结果的那头也结束，不然一直挂着
            throw error
        }
        return try await heard
    }

    static func buffer(_ pcm: Data, as target: AVAudioFormat?) throws -> AVAudioPCMBuffer {
        let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!
        let count = pcm.count / 2
        guard count > 0, let sound = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count)) else { throw Failure.badAudio }
        sound.frameLength = AVAudioFrameCount(count)
        pcm.withUnsafeBytes { sound.int16ChannelData![0].update(from: $0.bindMemory(to: Int16.self).baseAddress!, count: count) }
        guard let target, target != format else { return sound }
        let room = AVAudioFrameCount(Double(count) * target.sampleRate / 16000) + 64
        guard let converter = AVAudioConverter(from: format, to: target), let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: room) else { throw Failure.badAudio }
        var given = false, trouble: NSError?
        converter.convert(to: out, error: &trouble) { _, status in
            status.pointee = given ? .endOfStream : .haveData
            defer { given = true }
            return given ? nil : sound
        }
        if let trouble { throw trouble }
        return out
    }
}
