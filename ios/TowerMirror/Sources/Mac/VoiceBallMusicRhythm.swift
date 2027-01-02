import Foundation

/// 将系统播放音频的实时 RMS 能量转化为平滑的球体律动值（0...1），并自动过滤短提示音。
/// 规则：
/// - 微信叮咚、系统提示等不到 0.65 秒的短声音直接拦截，输出 0；
/// - 持续有声超过 0.65 秒（允许音乐中 ≤ 0.45 秒的短暂休止）进入持续播放态，输出自适应归一化的鼓点律动；
/// - 静音超过 1.6 秒退出播放态并柔和衰减回 0。
struct VoiceBallMusicRhythm {
    static let noiseFloor: Float = 0.008
    static let minSustainedDuration: TimeInterval = 0.65
    static let briefGapTolerance: TimeInterval = 0.45
    static let silenceExitDuration: TimeInterval = 1.60
    static let publishDelta: Float = 0.02

    private(set) var isPlaying = false
    private(set) var level: Float = 0
    private var lastPublished: Float = 0
    private var sustainedActive: TimeInterval = 0
    private var silenceDuration: TimeInterval = 0
    private var peakTracker: Float = 0.08
    private var prevRMS: Float = 0

    mutating func reset() {
        isPlaying = false
        level = 0
        lastPublished = 0
        sustainedActive = 0
        silenceDuration = 0
        peakTracker = 0.08
        prevRMS = 0
    }

    /// 喂入一帧音频 RMS 能量与帧间隔（秒），返回是否需要推送新律动值给前端（带节流）。
    mutating func ingest(rms rawRMS: Float, dt: TimeInterval) -> Float? {
        let rms = rawRMS.isFinite ? max(0, rawRMS) : 0
        let step = min(max(dt, 0.005), 0.25)

        if rms >= Self.noiseFloor {
            silenceDuration = 0
            sustainedActive += step
            if !isPlaying, sustainedActive >= Self.minSustainedDuration {
                isPlaying = true
            }
        } else {
            silenceDuration += step
            if !isPlaying {
                if silenceDuration > Self.briefGapTolerance {
                    sustainedActive = 0
                }
            } else if silenceDuration >= Self.silenceExitDuration {
                isPlaying = false
                sustainedActive = 0
            }
        }

        let target: Float
        if isPlaying, rms >= Self.noiseFloor {
            // 自适应峰值跟踪：上升快、回落慢，让不同音量歌曲都有合适起伏
            if rms > peakTracker {
                peakTracker = peakTracker * 0.65 + rms * 0.35
            } else {
                peakTracker = max(0.05, peakTracker * 0.985 + rms * 0.015)
            }
            let normalized = min(1, rms / max(peakTracker, 0.05))
            // 鼓点/重拍瞬态增量：突然增强的节拍给一点额外弹性
            let transient = max(0, rms - prevRMS) / max(peakTracker, 0.05)
            target = min(1, normalized * 0.78 + min(0.35, transient * 0.9))
        } else {
            target = 0
        }
        prevRMS = rms

        // 攻击快、释放柔和
        let blend: Float = target > level ? 0.45 : 0.18
        level = level + (target - level) * blend
        if level < 0.012, target == 0 {
            level = 0
        }

        if (level == 0 && lastPublished != 0) || abs(level - lastPublished) >= Self.publishDelta {
            lastPublished = level
            return level
        }
        return nil
    }

    /// 从交错或单声道 Float32 PCM 缓冲区计算 RMS 能量。
    static func rms(samples: UnsafePointer<Float>, count: Int) -> Float {
        guard count > 0 else { return 0 }
        var sum: Float = 0
        for i in 0..<count {
            let s = samples[i]
            sum += s * s
        }
        return sqrt(sum / Float(count))
    }

    /// 常见 macOS 音乐播放器白名单（全部小写），仅放行这些播放器及其内部子进程。
    static let musicAppBundleIDs: [String] = [
        "com.apple.music",
        "com.tencent.qqmusicmac",
        "com.netease.163music",
        "com.alger.music",
        "com.spotify.client",
        "com.luna.music",
        "com.bytedance.sodamusic",
        "com.kugou.mac",
        "com.kugou.kugoumusic",
        "cn.kuwo.kuwomusic",
        "com.kuwo.kuwomusic",
        "com.tidal.desktop",
        "com.qobuz.qobuz",
        "com.deezer.deezer-desktop",
        "com.coppertino.vox",
        "com.audirvana.audirvana-studio",
        "com.audirvana.audirvana-origin",
        "com.roon.roon",
        "org.foobar2000.mac",
        "com.yesplaymusic",
        "com.qier222.yesplaymusic",
        "com.lxmusic.desktop",
        "cn.toside.music.desktop",
        "com.musicfree.desktop",
        "fun.upup.musicfree",
        "com.github.th-ch.youtube-music",
    ]

    /// 判断 Bundle ID 是否属于白名单音乐软件（兼容 Electron / Helper 子进程前缀）。
    static func isWhitelistedMusicApp(bundleID: String) -> Bool {
        let normalized = bundleID.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !normalized.isEmpty else { return false }
        return musicAppBundleIDs.contains { candidate in
            normalized == candidate || normalized.hasPrefix(candidate + ".")
        }
    }

    /// 从可执行文件路径提取最外层 `.app` 包路径，用于识别 Electron 等子进程所属宿主音乐软件。
    static func enclosingAppPath(forExecutablePath path: String) -> String? {
        guard !path.isEmpty else { return nil }
        let components = (path as NSString).pathComponents
        var built = ""
        for part in components {
            if part == "/" {
                built = "/"
            } else {
                built = built == "/" ? "/\(part)" : "\(built)/\(part)"
            }
            if part.lowercased().hasSuffix(".app") {
                return built
            }
        }
        return nil
    }
}
