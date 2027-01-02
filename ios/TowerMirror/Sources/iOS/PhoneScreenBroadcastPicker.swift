import ReplayKit
import SwiftUI
import UIKit

/// iOS 27 以前用的系统录屏按钮。
struct PhoneScreenBroadcastPicker: UIViewRepresentable {
    func makeUIView(context: Context) -> RPSystemBroadcastPickerView {
        let picker = RPSystemBroadcastPickerView(frame: CGRect(x: 0, y: 0, width: 44, height: 44))
        picker.preferredExtension = PhoneScreenBroadcastShared.extensionBundleID
        picker.showsMicrophoneButton = false
        return picker
    }

    func updateUIView(_ uiView: RPSystemBroadcastPickerView, context: Context) {
        uiView.preferredExtension = PhoneScreenBroadcastShared.extensionBundleID
    }
}

/// 设置页那一行右边的开关：新系统是「开始／停止」，旧系统是系统的录屏按钮。
struct PhoneScreenSwitch: View {
    var body: some View {
        #if canImport(ScreenCaptureKit)
        if #available(iOS 27.0, *) { WatchButton() } else { PhoneScreenBroadcastPicker() }
        #else
        PhoneScreenBroadcastPicker()
        #endif
    }
}

#if canImport(ScreenCaptureKit)
@available(iOS 27.0, *)
private struct WatchButton: View {
    @ObservedObject private var watch = PhoneScreenWatch.shared

    var body: some View {
        Button(watch.watching ? "停止" : "开始") {
            if watch.watching { Task { await watch.stop("点了停止") } } else { watch.present() }
        }
        .buttonStyle(.bordered)
    }
}
#endif

@MainActor
enum PhoneScreenBroadcastTrigger {
    private static var hiddenPicker: RPSystemBroadcastPickerView?

    /// 收到语音/会话的「看我屏幕」指令时，在前台主动弹出系统「开始屏幕广播」确认框（仍由用户本人点击开始）。
    @discardableResult
    static func presentPicker() -> Bool {
        #if canImport(ScreenCaptureKit)
        if #available(iOS 27.0, *) { return PhoneScreenWatch.shared.present() }
        #endif
        let picker: RPSystemBroadcastPickerView
        if let existing = hiddenPicker {
            picker = existing
        } else {
            let p = RPSystemBroadcastPickerView(frame: CGRect(x: -100, y: -100, width: 1, height: 1))
            p.alpha = 0.01
            p.preferredExtension = PhoneScreenBroadcastShared.extensionBundleID
            p.showsMicrophoneButton = false
            hiddenPicker = p
            picker = p
        }
        if picker.superview == nil,
           let window = UIApplication.shared.connectedScenes
               .compactMap({ $0 as? UIWindowScene })
               .flatMap(\.windows)
               .first(where: \.isKeyWindow) {
            window.addSubview(picker)
        }
        guard let button = picker.subviews.compactMap({ $0 as? UIButton }).first else {
            return false
        }
        button.sendActions(for: .touchUpInside)
        return true
    }
}
