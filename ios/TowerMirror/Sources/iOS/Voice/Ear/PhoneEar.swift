import Foundation
import UIKit
import os

enum EarTrouble: Error { case none, broken, tooLong, unheard }

protocol EarModel: AnyObject {
    func prepare(names: [String]) throws
    func hear(_ sound: [Float], names: [String]) throws -> String
}

extension EarModel { func prepare(names: [String]) throws {} }

/// 手机上的识别模型：文件由电脑装机时送进来，送了哪种就用哪种，没送就没有。一开口装上，闲半分钟卸掉。
final class PhoneEar: @unchecked Sendable {
    /// 原文是网页认得的说法：exact 听得准不用再改字，polish 还要改错字。
    enum Kind: String { case exact, polish }

    static let home = URL.applicationSupportDirectory.appendingPathComponent("VoiceModel")
    private static let log = Logger(subsystem: "com.serennan.towermirror", category: "voice")
    private let home: URL, rest: Double, make: (Kind, URL) throws -> EarModel, gate: (URL) throws -> (([Float]) throws -> Bool)
    private let queue = DispatchQueue(label: "tower.voice.ear", qos: .userInitiated)
    private var model: EarModel?, spoken: (([Float]) throws -> Bool)?, sleep: DispatchWorkItem?

    init(home: URL = PhoneEar.home, rest: Double = 30, make: @escaping (Kind, URL) throws -> EarModel = PhoneEar.build,
         gate: @escaping (URL) throws -> (([Float]) throws -> Bool) = { let one = try SpeechGate($0); return { try one.spoken($0) } }) {
        (self.home, self.rest, self.make, self.gate) = (home, rest, make, gate)
        NotificationCenter.default.addObserver(self, selector: #selector(tight), name: UIApplication.didReceiveMemoryWarningNotification, object: nil)
    }

    /// 送完最后才写 ready 这个文件；没写完的当没有。
    private var found: (kind: Kind, folder: URL)? {
        for (name, kind) in [("qwen", Kind.exact), ("xasr", .polish)] {
            let folder = home.appendingPathComponent(name)
            if FileManager.default.fileExists(atPath: folder.appendingPathComponent("ready").path) { return (kind, folder) }
        }
        return nil
    }

    var kind: Kind? { found?.kind }

    static func build(_ kind: Kind, _ folder: URL) throws -> EarModel {
        guard kind == .exact else { return try SherpaEar(folder) }
        guard #available(iOS 18, *) else { throw EarTrouble.none }
        return try QwenEar(folder)
    }

    /// 用户开口了：装模型、算提示词，弄好了才返回。
    func warm(names: [String]) async throws {
        try await withCheckedThrowingContinuation { done in
            queue.async { [self] in
                done.resume(with: Result { try load().prepare(names: names) })
                idle(after: rest * 2)                       // 一句最长六十秒，等他说完
            }
        }
    }

    /// 16k 单声道 16 位的一句话 → 文字；没有人声回空。
    func text(_ pcm: Data, names: [String]) async throws -> String {
        try await withCheckedThrowingContinuation { done in
            queue.async { [self] in
                done.resume(with: Result {
                    let engine = try load(), sound = Self.floats(pcm)
                    guard try spoken?(sound) == true else { return "" }
                    let words = EarText.tidy(try engine.hear(sound, names: names))
                    if words.isEmpty { throw EarTrouble.unheard }                 // 有人说话却没认出来：算没听成，换别的听
                    return words
                })
                idle(after: rest)
            }
        }
    }

    var loaded: Bool { queue.sync { model != nil } }

    private func load() throws -> EarModel {
        sleep?.cancel()
        if let model { return model }
        guard let (kind, folder) = found else { throw EarTrouble.none }
        let began = Date(), check = try gate(folder), made = try make(kind, folder)
        (model, spoken) = (made, check)
        var kept = home, values = URLResourceValues()
        values.isExcludedFromBackup = true                   // 近 1GB，别进 iCloud 备份
        try? kept.setResourceValues(values)
        Self.log.info("手机模型装好了 \(kind.rawValue, privacy: .public) \(Date().timeIntervalSince(began), format: .fixed(precision: 1)) 秒")
        return made
    }

    private func idle(after seconds: Double) {
        sleep?.cancel()
        let next = DispatchWorkItem { [weak self] in self?.drop() }
        sleep = next
        queue.asyncAfter(deadline: .now() + seconds, execute: next)
    }

    private func drop() {
        sleep?.cancel()
        (model, spoken) = (nil, nil)
    }

    /// 内存紧张，或者 App 要被系统挂起：定时不走了，得现在就还。
    @objc func tight() { queue.async { self.drop() } }

    static func floats(_ pcm: Data) -> [Float] {
        pcm.withUnsafeBytes { raw in (0..<raw.count / 2).map { Float(Int16(littleEndian: raw.loadUnaligned(fromByteOffset: $0 * 2, as: Int16.self))) / 32768 } }
    }
}
