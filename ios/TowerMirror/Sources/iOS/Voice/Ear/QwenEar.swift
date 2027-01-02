import CoreML
import Foundation

enum AudioModelError: Error { case modelLoadFailed(modelId: String, reason: String), inferenceFailed(operation: String, reason: String) }

/// 千问小号：听得最准，一句约一秒，占内存约 1.1GB。提示词没变就只算一次。
@available(iOS 18, *)
final class QwenEar: EarModel {
    static let longest = 28.0                     // 它一次最多听三十秒
    private static let end = [151645, 151643] as Set<Int32>
    private let encoder: CoreMLASREncoder, decoder: CoreMLTextDecoder, mel = WhisperFeatureExtractor(), words = Qwen3Tokenizer()
    private var ready: [String]?, base = 0

    init(_ folder: URL) throws {
        encoder = try .load(from: folder, computeUnits: .cpuAndNeuralEngine)
        do { decoder = try Self.decoder(folder, .cpuAndNeuralEngine) } catch { decoder = try Self.decoder(folder, .cpuAndGPU) }
        try words.load(from: folder.appendingPathComponent("vocab.json"))
    }

    private static func decoder(_ folder: URL, _ units: MLComputeUnits) throws -> CoreMLTextDecoder {
        let made = try CoreMLTextDecoder.load(from: folder, computeUnits: units, embeddingComputeUnits: .cpuOnly)
        try autoreleasepool { try made.warmUp() }
        return made
    }

    /// 趁用户还在说，先把提示词算好。
    func prepare(names: [String]) throws {
        guard ready != names else { return }
        ready = nil
        var hint = names.isEmpty ? [] : words.encode("可能提到的词：" + names.joined(separator: "、") + "。"), few = names
        while hint.count > 300, !few.isEmpty {                        // 它一共只记得住约九百个，要给声音和答案留地方
            few.removeLast(max(1, few.count / 8))
            hint = words.encode("可能提到的词：" + few.joined(separator: "、") + "。")
        }
        decoder.resetCache()
        let start = [151644, 8948, 198] + hint + [151645, 198, 151644, 872, 198, 151669]
        try autoreleasepool { _ = try decoder.decoderPrefillTokens(start.map(Int32.init)) }
        base = decoder.currentPosition
        ready = names
    }

    func hear(_ sound: [Float], names: [String]) throws -> String {
        let seconds = Double(sound.count) / 16000
        guard seconds <= Self.longest else { throw EarTrouble.tooLong }
        let text = try write(sound, names)
        guard EarText.recited(text, names) || EarText.looping(text) || EarText.crammed(text, seconds) else { return text }
        let again = try write(sound, [])                               // 背提示词、来回念：不给提示词重听一遍
        return EarText.crammed(again, seconds) ? "" : again
    }

    // 每一步都要收掉临时内存，不然一路涨到几个 GB 被系统杀掉
    private func write(_ sound: [Float], _ names: [String]) throws -> String {
        try prepare(names: names)
        decoder.rewind(to: base)
        let (flat, count) = try autoreleasepool {
            let got = try encoder.encode(melFeatures: mel.extractFeaturesRaw(sound))
            return (try decoder.audioEmbeddingsToFloatArray(got.embeddings, count: got.outputLength), got.outputLength)
        }
        for at in stride(from: 0, to: count, by: decoder.prefillBatchSize) {
            try autoreleasepool { _ = try decoder.decoderPrefill(flatEmbeddings: flat, offset: at, realCount: min(decoder.prefillBatchSize, count - at)) }
        }
        let tail = [151670, 151645, 198, 151644, 77091, 198] + words.encode("language Chinese") + [151704]
        var next = try autoreleasepool { decoder.argmax(logits: try decoder.decoderPrefillTokens(tail.map(Int32.init))) }
        var out: [Int] = []
        let most = min(190, 60 + sound.count / 1300)
        while out.count < most, !Self.end.contains(next) {
            out.append(Int(next))
            next = try autoreleasepool { decoder.argmax(logits: try decoder.decoderStep(embedding: decoder.embed(tokenId: next))) }
        }
        return words.decode(tokens: out).components(separatedBy: "<asr_text>").last ?? ""
    }
}
