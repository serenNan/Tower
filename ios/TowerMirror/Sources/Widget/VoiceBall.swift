import SwiftUI
import WidgetKit

/// 语音的状态只用一颗光球表示，就是网页那颗。长什么样、怎么动都照 VoiceBallLook 带来的说明，这里不按状态写。
struct VoiceBall: View {
    let phase: VoiceActivity.Phase
    /// 用户说得多响，0–1。
    let loud: Double
    let size: CGFloat
    private let look = VoiceBallLook.load()
    @Environment(\.isLuminanceReduced) private var dimmed
    @Environment(\.accessibilityReduceMotion) private var still

    var body: some View {
        ZStack {
            if let look, let play = look.play[phase.rawValue] {
                let ball = cell(play.cell), reach = play.reach ?? 0
                switch dimmed || still ? .still : play.moves {
                case .still: ball
                case .follow: ball.scaleEffect(1 + reach * loud).animation(.easeInOut(duration: loud > 0 ? 0.3 : 0.7), value: loud)      // 起得快，落得慢
                case .breathe:
                    // 岛上放不了循环的缩放：同一张图化开垫在下面，一亮一灭，看着就是在起伏。遮罩一圈两明两暗
                    if let turn = SystemTurn.every((play.seconds ?? 0) * 2) { ball.scaleEffect(1 + reach).blur(radius: size * 0.03).mask { Breath(turn: turn) } }
                    ball
                case .turn: if let turn = SystemTurn.every(play.seconds ?? 0) { ball.turned(by: turn) } else { ball }
                }
                if let light = play.light { cell(light) }
            }
        }
        .frame(width: size, height: size)
    }

    @ViewBuilder private func cell(_ one: Int) -> some View {
        if let look, let picture = look.picture(one) { Image(decorative: picture, scale: 3).resizable().interpolation(.high).frame(width: size * look.rest, height: size * look.rest) }
    }
}

/// 一圈两明两暗的圆盘在后面转，把边上一小点放大到盖住整个球：转起来就是整块一亮一灭。
private struct Breath: View {
    let turn: any ViewModifier

    var body: some View {
        AngularGradient(colors: [.clear, .black, .clear, .black, .clear], center: .center)
            .turned(by: turn)
            .scaleEffect(40, anchor: .init(x: 0.5, y: 0.1))
    }
}

/// 系统小组件里钟面指针的转动：自己一直转，不用 App 更新。苹果没公开它，所以运行时去取；哪天没有了，球就不转不闪，别的照常。
private enum SystemTurn {
    static func every(_ seconds: Double) -> (any ViewModifier)? {
        guard seconds > 0, let type = _typeByName("9WidgetKit24_ClockHandRotationEffectV") as? any (ViewModifier & Decodable).Type else { return nil }
        let json = #"{"period":\#(seconds),"timeZone":{"identifier":"GMT"},"anchor":[0.5,0.5],"honorIdealizedDate":false}"#
        return try? JSONDecoder().decode(type, from: Data(json.utf8))
    }
}

private extension View {
    func turned(by turn: any ViewModifier) -> AnyView {
        func apply(_ turn: some ViewModifier) -> AnyView { AnyView(modifier(turn)) }
        return apply(turn)
    }
}
