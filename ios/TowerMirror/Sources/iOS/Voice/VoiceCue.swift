import AVFoundation

/// 说完那一声提示音。和收音共用音频占用：响的时候别把通道放开，蓝牙耳机才不会来回切。
final class VoiceCue: NSObject, AVAudioPlayerDelegate, @unchecked Sendable {
    private var player: AVAudioPlayer?

    func ring(_ sound: Data) {
        #if DEBUG
        if VoiceSample.on { return }                         // 模拟器验证不出声
        #endif
        VoiceSession.queue.async {
            guard let player = try? AVAudioPlayer(data: sound) else { return }
            player.delegate = self
            player.volume = 0.6
            self.player = player
            if (try? VoiceSession.take(self)) == nil || !player.play() { self.done() }
        }
    }

    /// 换页、进后台、来电话：不响了，也别占着音频。
    func stop() { VoiceSession.queue.async { self.done() } }

    func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) { VoiceSession.queue.async { self.done() } }

    private func done() {
        player?.stop()
        player = nil
        VoiceSession.drop(self)
    }
}
