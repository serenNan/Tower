import Foundation
import ReplayKit

/// iOS 27 以前的录屏扩展；27 起在 App 里直接录，见 PhoneScreenWatch。
final class SampleHandler: RPBroadcastSampleHandler {
    private var uploader: PhoneScreenUploader?

    override func broadcastStarted(withSetupInfo setupInfo: [String: NSObject]?) {
        uploader = PhoneScreenUploader(server: PhoneScreenBroadcastShared.loadServer()) { [weak self] why in
            self?.finishBroadcastWithError(Self.said(why))
        }
        if uploader == nil {
            PhoneScreenBroadcastShared.updateStatus(active: false, framesSent: 0, error: "未配置 Tower 地址")
            finishBroadcastWithError(Self.said("请先打开 Tower App 连接服务器后再开始广播"))
        }
    }

    override func broadcastPaused() {
        uploader?.pause(true)
    }

    override func broadcastResumed() {
        uploader?.pause(false)
    }

    override func broadcastFinished() {
        guard let uploader else { return }
        let done = DispatchSemaphore(value: 0)
        Task {
            await uploader.stop()
            done.signal()
        }
        _ = done.wait(timeout: .now() + 2)
    }

    override func processSampleBuffer(_ sampleBuffer: CMSampleBuffer, with sampleBufferType: RPSampleBufferType) {
        guard sampleBufferType == .video, let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        uploader?.offer(pixels)
    }

    private static func said(_ words: String) -> NSError {
        NSError(domain: "TowerBroadcast", code: 1, userInfo: [NSLocalizedDescriptionKey: words])
    }
}
