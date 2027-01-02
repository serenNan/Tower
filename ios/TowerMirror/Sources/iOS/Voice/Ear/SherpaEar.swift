import Foundation

/// 有没有人声：敲键盘、关门、音乐不算。没人声就不往下认，免得模型凭空编。
final class SpeechGate {
    private let detector: OpaquePointer

    init(_ folder: URL) throws {
        let words = CWords()
        var config = SherpaOnnxVadModelConfig()
        config.silero_vad.model = words.hold(folder.appendingPathComponent("silero_vad.onnx").path)
        config.silero_vad.threshold = 0.5
        config.silero_vad.min_silence_duration = 0.5
        config.silero_vad.min_speech_duration = 0.25
        config.silero_vad.window_size = 512
        config.silero_vad.max_speech_duration = 60
        config.sample_rate = 16000
        config.num_threads = 1
        config.provider = words.hold("cpu")
        guard let made = EarMakeDetector(&config, 60) else { throw EarTrouble.broken }
        detector = made
    }

    deinit { SherpaOnnxDestroyVoiceActivityDetector(detector) }

    /// 人声累计够不够 need 秒。
    func spoken(_ sound: [Float], need: Double = 0.25) throws -> Bool {
        SherpaOnnxVoiceActivityDetectorReset(detector)
        var heard = 0
        return try sound.withUnsafeBufferPointer { all in
            for start in stride(from: 0, through: all.count - 512, by: 512) {
                guard EarFeed(detector, all.baseAddress! + start, 512) else { throw EarTrouble.broken }        // 判不了有没有人声：别硬听，换别的听
                heard += SherpaOnnxVoiceActivityDetectorDetected(detector) == 1 ? 1 : 0
                if Double(heard * 512) / 16000 >= need { return true }
            }
            return false
        }
    }
}

/// 轻量的整句识别（X-ASR）：12 Pro 上一句约 0.1 秒。
final class SherpaEar: EarModel {
    static let longest = 35.0                     // 再长它自己会出错（实测 36 秒行、44 秒不行），交给电脑
    private let engine: OpaquePointer

    init(_ folder: URL) throws {
        let words = CWords(), file = { (name: String) in words.hold(folder.appendingPathComponent(name).path) }
        var config = SherpaOnnxOfflineRecognizerConfig()
        config.feat_config.sample_rate = 16000
        config.feat_config.feature_dim = 80
        config.model_config.transducer.encoder = file("encoder.onnx")
        config.model_config.transducer.decoder = file("decoder.onnx")
        config.model_config.transducer.joiner = file("joiner.onnx")
        config.model_config.tokens = file("tokens.txt")
        config.model_config.bpe_vocab = file("bpe.vocab")
        config.model_config.modeling_unit = words.hold("bpe")
        config.model_config.model_type = words.hold("transducer")
        config.model_config.provider = words.hold("cpu")
        config.model_config.num_threads = 2
        config.decoding_method = words.hold("modified_beam_search")        // 要这样词表才管用
        config.max_active_paths = 4
        config.hotwords_score = 2.5
        guard let made = EarMakeRecognizer(&config) else { throw EarTrouble.broken }
        engine = made
    }

    deinit { SherpaOnnxDestroyOfflineRecognizer(engine) }

    func hear(_ sound: [Float], names: [String]) throws -> String {
        guard Double(sound.count) / 16000 <= Self.longest else { throw EarTrouble.tooLong }
        let words = EarText.hotwords(names)
        guard let stream = words.isEmpty ? SherpaOnnxCreateOfflineStream(engine) : SherpaOnnxCreateOfflineStreamWithHotwords(engine, words) else { throw EarTrouble.broken }
        defer { SherpaOnnxDestroyOfflineStream(stream) }
        SherpaOnnxAcceptWaveformOffline(stream, 16000, sound, Int32(sound.count))
        guard EarDecode(engine, stream), let got = SherpaOnnxGetOfflineStreamResult(stream) else { throw EarTrouble.broken }
        defer { SherpaOnnxDestroyOfflineRecognizerResult(got) }
        return got.pointee.text.map { String(cString: $0) } ?? ""
    }
}

/// 配置里的字要活到建完模型。
private final class CWords {
    private var kept: [UnsafeMutablePointer<CChar>] = []
    func hold(_ text: String) -> UnsafePointer<CChar> {
        let copy = strdup(text)!
        kept.append(copy)
        return UnsafePointer(copy)
    }
    deinit { kept.forEach { free($0) } }
}
