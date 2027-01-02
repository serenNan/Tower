#if canImport(ScreenCaptureKit)
import Combine
import ScreenCaptureKit
import UIKit
import os

/// 一直看着手机屏幕（iOS 27 起）：弹出系统的选择框，用户本人点开始；之后切到别的软件也接着录，画面送到 Tower。
/// 停的时候：用户说停、点系统的停止、手机锁上、太久没问，都会停并删掉最后一张。
@available(iOS 27.0, *)
@MainActor
final class PhoneScreenWatch: NSObject, ObservableObject {
    static let shared = PhoneScreenWatch()
    private static let log = Logger(subsystem: "com.serennan.towermirror", category: "screen")
    @Published private(set) var watching = false
    private let picker = SCContentSharingPicker.shared
    private let frames = DispatchQueue(label: "com.serennan.towermirror.screen", qos: .utility)
    private var stream: SCStream?, feed: Feed?
    private var listening = false

    /// 弹出系统选择框；返回 false 表示这台手机现在不让录。
    @discardableResult
    func present() -> Bool {
        guard picker.isAvailable else { return false }
        guard !watching else { return true }
        if !listening {
            listening = true
            picker.add(self)
            // 一锁屏就停；下面那条是系统正式的通知，但要等十秒左右才来，留着兜底
            CFNotificationCenterAddObserver(CFNotificationCenterGetDarwinNotifyCenter(), nil, { _, _, _, _, _ in
                Task { @MainActor in await PhoneScreenWatch.shared.stop("手机锁上了") }
            }, "com.apple.springboard.lockcomplete" as CFString, nil, .deliverImmediately)
            NotificationCenter.default.addObserver(self, selector: #selector(shut), name: UIApplication.protectedDataWillBecomeUnavailableNotification, object: nil)
        }
        picker.isActive = true
        picker.present()
        return true
    }

    @objc private func shut() { Task { await stop("手机锁上了") } }

    private func start(_ filter: SCContentFilter) async {
        await stop("换了新的")
        guard let uploader = PhoneScreenUploader(server: PhoneScreenBroadcastShared.loadServer(), ended: { why in
            Task { @MainActor in await PhoneScreenWatch.shared.stop(why) }
        }) else {
            return PhoneScreenBroadcastShared.updateStatus(active: false, framesSent: 0, error: "未配置 Tower 地址")
        }
        let config = SCStreamConfiguration()
        let scale = CGFloat(filter.pointPixelScale)
        let size = PhoneScreenBroadcastShared.scaledSize(width: filter.contentRect.width * scale, height: filter.contentRect.height * scale)
        if size.width > 0 { (config.width, config.height) = (size.width, size.height) }
        config.capturesAudio = false
        let feed = Feed(uploader), stream = SCStream(filter: filter, configuration: config, delegate: self)
        do {
            (self.stream, self.feed, watching) = (stream, feed, true)
            try stream.addStreamOutput(feed, type: .screen, sampleHandlerQueue: frames)
            try await stream.startCapture()
            guard self.stream === stream else {          // 等的工夫里已经叫停了
                try? await stream.stopCapture()
                return
            }
            Self.log.info("开始看屏 \(size.width)x\(size.height)")
        } catch {
            guard self.stream === stream else { return }
            Self.log.error("看屏没开起来：\(error.localizedDescription, privacy: .public)")
            await stop("没开起来")
            PhoneScreenBroadcastShared.updateStatus(active: false, framesSent: 0, error: "没开起来：\((error as NSError).code)")
        }
    }

    func stop(_ why: String) async {
        guard let stream, let feed else { return }
        feed.uploader.halt()
        (self.stream, self.feed, watching) = (nil, nil, false)
        picker.isActive = false
        Self.log.info("看屏停了：\(why, privacy: .public)")
        let grace = GraceTime()                  // 锁屏时也要来得及叫服务端删图
        let closed = Task { try? await stream.stopCapture() }
        await feed.uploader.stop()               // 不等停录，它卡住也照样删图
        _ = await closed.value
        grace.end()
    }

    private func dropped(_ gone: SCStream, _ error: Error) async {
        guard gone === stream else { return }
        await stop("系统停了 \((error as NSError).code)")
    }
}

@available(iOS 27.0, *)
extension PhoneScreenWatch: SCContentSharingPickerObserver {
    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didUpdateWith filter: SCContentFilter, for stream: SCStream?) {
        Task { @MainActor in await self.start(filter) }
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker, didCancelFor stream: SCStream?) {
        Task { @MainActor in if !self.watching { self.picker.isActive = false } }
    }

    nonisolated func contentSharingPickerStartDidFailWithError(_ error: Error) {
        PhoneScreenBroadcastShared.updateStatus(active: false, framesSent: 0, error: "选择框没弹出来：\((error as NSError).code)")
    }
}

@available(iOS 27.0, *)
extension PhoneScreenWatch: SCStreamDelegate {
    nonisolated func stream(_ stream: SCStream, didStopWithError error: Error) {
        Task { @MainActor in await self.dropped(stream, error) }
    }
}

/// 系统一帧帧送来，在自己的队列上挑着送走。
@available(iOS 27.0, *)
private final class Feed: NSObject, SCStreamOutput {
    let uploader: PhoneScreenUploader

    init(_ uploader: PhoneScreenUploader) { self.uploader = uploader }

    func stream(_ stream: SCStream, didOutputSampleBuffer buffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .screen, buffer.isValid,
              let notes = CMSampleBufferGetSampleAttachmentsArray(buffer, createIfNecessary: false) as? [[SCStreamFrameInfo: Any]],
              let raw = notes.first?[.status] as? Int, let status = SCFrameStatus(rawValue: raw) else { return }
        switch status {
        case .complete, .started:
            if let pixels = buffer.imageBuffer { uploader.offer(pixels) }
            uploader.pause(false)
        case .idle: uploader.pause(false)
        case .blank, .suspended: uploader.pause(true)
        default: break
        }
    }
}
#endif
