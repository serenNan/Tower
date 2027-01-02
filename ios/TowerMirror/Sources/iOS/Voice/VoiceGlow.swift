import UIKit

/// 语音开着时屏幕四边的流动彩光。只转两层渐变、不重画内容，交给系统的渲染进程；省电模式和「减弱动态效果」下只亮不动。
final class VoiceGlow: UIView {
    enum Mood: String {
        case listening, hearing, thinking, speaking
        /// 网页的状态名；开麦途中算在听，听写算在想，其余熄灭。
        init?(phase: String) {
            switch phase {
            case "listening", "opening": self = .listening
            case "hearing": self = .hearing
            case "recognizing", "thinking": self = .thinking
            case "speaking": self = .speaking
            default: return nil
            }
        }
        var speed: Float { switch self { case .listening: 0.5; case .hearing: 1; case .thinking: 2.6; case .speaking: 1.2 } }
        var rim: Float { self == .listening ? 0.8 : 1 }
        var halo: Float { switch self { case .listening: 0.45; case .hearing: 0.5; case .thinking: 0.8; case .speaking: 0.95 } }
    }

    private static let quiet = 8.0                // 灭了这么久再亮才算重新打开，换页、换句话不重放启动光浪

    private(set) var mood: Mood?
    var push: ((CGPoint) -> Void)?                // 启动时推一下页面，朝光浪来的反方向
    private let rim = Ring(reach: 14, turn: 7, clockwise: true), halo = Ring(reach: 52, turn: 11, clockwise: false)
    private var drawn = CGSize.zero, darkSince = -Double.infinity, loud: CGFloat = 0

    override init(frame: CGRect) {
        super.init(frame: frame)
        isUserInteractionEnabled = false
        isAccessibilityElement = false
        clipsToBounds = true
        isHidden = true
        alpha = 0
        for ring in [halo, rim] { layer.addSublayer(ring) }
        for name in [UIAccessibility.reduceMotionStatusDidChangeNotification, .NSProcessInfoPowerStateDidChange, UIApplication.willEnterForegroundNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(changed), name: name, object: nil)
        }
    }

    required init?(coder: NSCoder) { fatalError() }

    static var still: Bool { UIAccessibility.isReduceMotionEnabled || ProcessInfo.processInfo.isLowPowerModeEnabled }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard bounds.size != drawn, bounds.width > 0 else { return }
        drawn = bounds.size
        let corner: CGFloat = (window?.safeAreaInsets.bottom ?? 0) > 0 ? (traitCollection.userInterfaceIdiom == .pad ? 20 : 55) : 0
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for ring in [halo, rim] { ring.fit(bounds, corner: corner) }
        CATransaction.commit()
        settle()
    }

    /// from：圆钮的中心，光浪从那儿展开；旧网页不带，就从右边出来。
    func show(_ next: Mood?, from: CGPoint? = nil) {
        guard next != mood else { return }
        let fresh = mood == nil && next == .listening && CACurrentMediaTime() - darkSince > Self.quiet && !Self.still
        mood = next
        if next != nil { isHidden = false } else { darkSince = CACurrentMediaTime() }
        if fresh { dawn(from ?? CGPoint(x: bounds.width, y: bounds.height * 0.27)) }
        UIView.animate(withDuration: next == nil ? 0.5 : fresh ? 0.05 : 0.35, delay: 0, options: [.beginFromCurrentState, .allowUserInteraction]) { self.alpha = next == nil ? 0 : 1 } completion: { _ in
            if self.mood == nil { self.isHidden = true; self.settle() }      // 看不见就一层都不动
        }
        settle()
    }

    /// 刚打开：光浪从圆钮扫过整屏，扫到了四边才亮起来。
    private func dawn(_ start: CGPoint) {
        VoiceGlowWave.run(in: layer, from: start)
        push?(start)
        for ring in [halo, rim] {
            let rise = CABasicAnimation(keyPath: "opacity")
            rise.fromValue = 0
            rise.beginTime = ring.convertTime(CACurrentMediaTime(), from: nil) + 0.3
            rise.duration = 0.4
            rise.fillMode = .backwards
            ring.add(rise, forKey: "rise")
        }
    }

    /// 四边的光跟着说话声明暗：越响越亮，一停就暗下来。只在听的时候跟；一直没声音就不重画。
    func hear(_ level: CGFloat) {
        guard mood == .hearing || mood == .listening, level > 0 || loud > 0, !Self.still else { return }
        loud = level
        let low: (rim: Float, halo: Float) = mood == .hearing ? (0.5, 0.15) : (Mood.listening.rim, Mood.listening.halo)
        rim.light(low.rim + (1 - low.rim) * Float(level), over: 0.12)
        halo.light(low.halo + (1 - low.halo) * Float(level), over: 0.12)
    }

    /// 省电模式的通知在后台线程上发，图层只能在主线程改。
    @objc nonisolated private func changed() { DispatchQueue.main.async { self.settle() } }

    private func settle() {
        guard let mood else { return [halo, rim].forEach { $0.rest() } }
        for (ring, light) in [(rim, mood.rim), (halo, mood.halo)] {
            ring.light(light, over: 0.35)
            Self.still ? ring.rest() : ring.spin(mood.speed)
            ring.breathe(mood == .speaking && !Self.still)
        }
    }

    /// 一圈光：转动的彩色渐变，遮罩从屏幕边缘往里渐隐。遮罩只在尺寸变了时画一次。
    private final class Ring: CALayer {
        private let color = CAGradientLayer(), shape = CALayer()
        private var reach: CGFloat = 0, turn = 8.0, clockwise = true

        convenience init(reach: CGFloat, turn: Double, clockwise: Bool) {
            self.init()
            (self.reach, self.turn, self.clockwise) = (reach, turn, clockwise)
            color.type = .conic
            color.startPoint = CGPoint(x: 0.5, y: 0.5)
            color.endPoint = CGPoint(x: 0.5, y: 0)
            let hues: [UInt32] = [0x8B5CF6, 0xD946EF, 0xF43F5E, 0xFB923C, 0xFDBA74, 0xF472B6, 0x818CF8, 0x38BDF8, 0x8B5CF6]
            color.colors = hues.map { UIColor(red: CGFloat($0 >> 16) / 255, green: CGFloat($0 >> 8 & 255) / 255, blue: CGFloat($0 & 255) / 255, alpha: 1).cgColor }
            addSublayer(color)
            mask = shape
        }

        func fit(_ bounds: CGRect, corner: CGFloat) {
            frame = bounds
            shape.frame = bounds
            let side = hypot(bounds.width, bounds.height)
            color.bounds = CGRect(x: 0, y: 0, width: side, height: side)
            color.position = CGPoint(x: bounds.midX, y: bounds.midY)
            let format = UIGraphicsImageRendererFormat()
            format.scale = 1                           // 本来就是糊的，按一倍画就够，省显存
            shape.contents = UIGraphicsImageRenderer(bounds: bounds, format: format).image { context in
                // 屏幕外画一圈实心框，只让它的影子落进来：贴边最亮，往里自然变淡
                let frame = UIBezierPath(rect: bounds.insetBy(dx: -200, dy: -200))
                frame.append(UIBezierPath(roundedRect: bounds, cornerRadius: corner))
                frame.usesEvenOddFillRule = true
                context.cgContext.setShadow(offset: .zero, blur: reach, color: UIColor.white.cgColor)
                UIColor.white.setFill()
                frame.fill()
                frame.fill()
            }.cgImage
        }

        func light(_ value: Float, over time: Double) {
            CATransaction.begin()
            CATransaction.setAnimationDuration(time)
            opacity = value
            CATransaction.commit()
        }

        /// 已经在转就只改快慢，接着当前角度转，不跳。
        func spin(_ rate: Float) {
            if color.animation(forKey: "spin") == nil {
                let spin = CABasicAnimation(keyPath: "transform.rotation.z")
                spin.byValue = (clockwise ? 2 : -2) * Double.pi
                spin.duration = turn
                spin.repeatCount = .infinity
                spin.isRemovedOnCompletion = false
                spin.preferredFrameRateRange = CAFrameRateRange(minimum: 15, maximum: 30, preferred: 30)
                color.add(spin, forKey: "spin")
            }
            guard color.speed != rate else { return }
            let now = CACurrentMediaTime(), local = color.convertTime(now, from: nil)
            color.speed = rate
            color.timeOffset = local
            color.beginTime = now
        }

        func breathe(_ on: Bool) {
            guard on != (animation(forKey: "breathe") != nil) else { return }
            guard on else { return removeAnimation(forKey: "breathe") }
            let breath = CABasicAnimation(keyPath: "opacity")
            breath.fromValue = opacity * 0.55
            breath.toValue = opacity
            breath.duration = 0.7
            breath.autoreverses = true
            breath.repeatCount = .infinity
            breath.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            breath.preferredFrameRateRange = CAFrameRateRange(minimum: 15, maximum: 30, preferred: 30)
            add(breath, forKey: "breathe")
        }

        func rest() { color.removeAnimation(forKey: "spin"); removeAnimation(forKey: "breathe") }
    }
}
