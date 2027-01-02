import ActivityKit
import SwiftUI
import WidgetKit

/// 离开 Tower 后语音还在听：灵动岛上一眼看到状态，长按展开看刚才的一问一答。
struct VoiceCard: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: VoiceActivity.self) { context in
            let state = context.current
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    VoiceTitle(state: state)
                    Spacer()
                    if state.phase != .over { VoiceButtons(muted: state.muted) }
                }
                VoiceWords(state: state)
            }
            .padding(16)
            .activityBackgroundTint(Color.black.opacity(0.8))
            .activitySystemActionForegroundColor(.white)
            .environment(\.colorScheme, .dark)
        } dynamicIsland: { context in
            let state = context.current
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) { VoiceTitle(state: state).padding(.leading, 6).frame(maxHeight: .infinity) }
                DynamicIslandExpandedRegion(.trailing) {
                    if state.phase != .over { VoiceButtons(muted: state.muted) }
                }
                DynamicIslandExpandedRegion(.bottom) { VoiceWords(state: state).padding(.horizontal, 6) }
            } compactLeading: {
                VoiceMark(state: state)
            } compactTrailing: {
                VoiceNote(state: state).font(.caption.weight(.medium)).foregroundStyle(.secondary)
            } minimal: {
                VoiceMark(state: state)
            }
        }
    }
}

private extension ActivityViewContext<VoiceActivity> {
    /// 太久没更新：App 多半已经被系统收掉了，不能还说「在听」。只为收起岛写成过期的不算。
    var current: VoiceActivity.ContentState { isStale && state.folds != true ? .init(phase: .over) : state }
}

private struct VoiceMark: View {
    let state: VoiceActivity.ContentState
    var size: CGFloat = 26

    var body: some View {
        VoiceBall(phase: state.phase, loud: state.height, size: size)
            .accessibilityElement()
            .accessibilityLabel("语音助手" + state.label)
    }
}

/// 球旁边写不写字：平时不写，要用户留意的才写。
private struct VoiceNote: View {
    let state: VoiceActivity.ContentState

    var body: some View {
        if let note = state.note { Text(note).lineLimit(1).fixedSize().accessibilityHidden(true) }
    }
}

private struct VoiceTitle: View {
    let state: VoiceActivity.ContentState

    var body: some View {
        HStack(spacing: 8) {
            VoiceMark(state: state, size: 32)
            VoiceNote(state: state).font(.headline)
        }
    }
}

private struct VoiceButtons: View {
    let muted: Bool

    var body: some View {
        HStack(spacing: 8) {
            Button(intent: VoiceIslandIntent(ends: false)) { Image(systemName: muted ? "mic.fill" : "mic.slash.fill").frame(width: 42, height: 42) }
                .background(.white.opacity(0.16), in: Circle())
                .accessibilityLabel(muted ? "继续听" : "静音")
            Button(intent: VoiceIslandIntent(ends: true)) { Image(systemName: "xmark").frame(width: 42, height: 42) }
                .background(Color.red, in: Circle())
                .accessibilityLabel("结束")
        }
        .buttonStyle(.plain)
        .font(.subheadline.weight(.semibold))
    }
}

/// 问的一行、答的几行；锁屏时要不要遮住由系统设置决定。
private struct VoiceWords: View {
    let state: VoiceActivity.ContentState

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            if state.phase == .over { Text("打开 Tower 接着说").foregroundStyle(.secondary) } else if state.asked.isEmpty, state.said.isEmpty {
                Text(state.muted ? "点一下麦克风接着听" : state.phase == .standby ? "叫一声「小克」再说" : "直接说话就行").foregroundStyle(.secondary)
            } else {
                if state.asking { Text(state.asked).lineLimit(3) } else if !state.asked.isEmpty { Text(state.asked).font(.footnote).foregroundStyle(.secondary).lineLimit(1) }
                if !state.said.isEmpty { Text(state.said).lineLimit(3) }
            }
        }
        .font(.subheadline)
        .fixedSize(horizontal: false, vertical: true)       // 灵动岛展开时会把字压成一行，要多高得说清
        .privacySensitive()
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
