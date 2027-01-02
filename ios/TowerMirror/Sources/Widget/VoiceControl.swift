import SwiftUI
import WidgetKit

/// 放在锁屏底部、控制中心，或指给侧边按钮的「语音助手」。
@available(iOS 18.0, *)
struct VoiceControl: ControlWidget {
    var body: some ControlWidgetConfiguration {
        StaticControlConfiguration(kind: "towermirror.voice") {
            ControlWidgetButton(action: StartVoiceIntent()) { Label("语音助手", systemImage: "waveform") }
        }
        .displayName("语音助手")
        .description("按一下，打开 Tower 就开始听你说话。")
    }
}
