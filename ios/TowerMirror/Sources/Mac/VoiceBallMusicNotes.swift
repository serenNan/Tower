import AppKit
import QuartzCore

/// 播放音乐时在悬浮语音球周围飘出小音符的独立透明层。
/// 整扇透明窗始终 `ignoresMouseEvents = true`，在 WindowServer 层级 100% 点击穿透，绝不拦截小球周围的任何鼠标点击。
@MainActor
final class VoiceBallMusicNotes {
    static let canvasSize: CGFloat = 220

    private var window: FloatingPanel?
    private var rootLayer: CALayer?
    private var activeCount = 0
    private var generation = 0
    private var prevLevel: Float = 0
    private var lastSpawn: TimeInterval = -1e9
    private var seq = 0

    /// 供测试验证的只读状态：覆盖窗是否已建立、活跃音符数及是否始终点击穿透。
    var hasWindow: Bool { window != nil }
    var activeNoteCount: Int { activeCount }
    var isClickThrough: Bool { window?.ignoresMouseEvents ?? true }

    func pulse(level: Float, center: CGPoint, ball: CGFloat, screen: CGRect) {
        guard VoiceBallFlight.allowed else { return stop() }
        let now = ProcessInfo.processInfo.systemUptime
        defer { prevLevel = level }
        guard level > 0.01 else { return }

        let shouldSpawn = (level - prevLevel >= 0.07 && now - lastSpawn >= 0.26) || (now - lastSpawn >= 0.64)
        guard shouldSpawn, activeCount < 6 else { return }
        lastSpawn = now
        spawn(strength: CGFloat(min(1, max(0, level))), center: center, ball: ball, screen: screen)
    }

    func recenter(to center: CGPoint) {
        guard let window else { return }
        let half = Self.canvasSize / 2
        window.setFrameOrigin(CGPoint(x: (center.x - half).rounded(), y: (center.y - half).rounded()))
    }

    func quiet() {
        prevLevel = 0
    }

    func stop() {
        generation &+= 1
        prevLevel = 0
        activeCount = 0
        rootLayer?.sublayers?.forEach { $0.removeFromSuperlayer() }
        window?.orderOut(nil)
        window = nil
        rootLayer = nil
    }

    private func ensureWindow(around center: CGPoint) -> CALayer? {
        let half = Self.canvasSize / 2
        let frame = CGRect(x: (center.x - half).rounded(), y: (center.y - half).rounded(), width: Self.canvasSize, height: Self.canvasSize)
        if let window, let rootLayer {
            if window.frame.origin != frame.origin { window.setFrameOrigin(frame.origin) }
            if !window.isVisible { window.orderFrontRegardless() }
            return rootLayer
        }
        let panel = FloatingPanel(size: frame.size)
        panel.animationBehavior = .none
        panel.ignoresMouseEvents = true
        let view = NSView(frame: CGRect(origin: .zero, size: frame.size))
        view.wantsLayer = true
        panel.contentView = view
        panel.setFrame(frame, display: true)
        panel.orderFrontRegardless()
        window = panel
        rootLayer = view.layer
        return view.layer
    }

    private func spawn(strength: CGFloat, center: CGPoint, ball: CGFloat, screen: CGRect) {
        guard let host = ensureWindow(around: center) else { return }
        let half = Self.canvasSize / 2
        let side: CGFloat = (seq % 2 == 0) ? 1 : -1
        let isDouble = (seq % 3 == 0)
        let color = Self.palette[seq % Self.palette.count]
        let r = max(20, ball * 0.56)
        let tightTop = (screen.maxY - center.y) < ball * 1.15
        // AppKit/CALayer Y 向上：正 dy 向上飘，贴顶时改负 dy 向两侧/下方舒展避开菜单栏
        let spread = 0.45 + CGFloat(seq % 4) * 0.34
        let angle = tightTop ? (-CGFloat.pi / 2 + side * spread) : (CGFloat.pi / 2 - side * spread)
        let dx = side * (16 + strength * 16)
        let dy = tightTop ? -(16 + strength * 14) : (18 + strength * 16)
        seq += 1

        let start = CGPoint(x: half + cos(angle) * r, y: half + sin(angle) * r)
        let end = CGPoint(x: start.x + dx, y: start.y + dy)
        let noteSize: CGFloat = 14 + strength * 4

        let layer = CAShapeLayer()
        layer.path = isDouble ? Self.doubleNotePath(size: noteSize) : Self.singleNotePath(size: noteSize)
        layer.bounds = CGRect(x: 0, y: 0, width: noteSize, height: noteSize)
        layer.position = start
        layer.fillColor = color.cgColor
        layer.shadowColor = NSColor(srgbRed: 0.54, green: 0.41, blue: 1.0, alpha: 0.65).cgColor
        layer.shadowRadius = 4
        layer.shadowOpacity = 0.75
        layer.shadowOffset = CGSize(width: 0, height: -1)
        layer.opacity = 0
        host.addSublayer(layer)
        activeCount += 1

        let duration: CFTimeInterval = 1.55
        let move = CAKeyframeAnimation(keyPath: "position")
        let mid = CGPoint(x: (start.x + end.x) / 2 + side * 5, y: (start.y + end.y) / 2)
        let path = CGMutablePath()
        path.move(to: start)
        path.addQuadCurve(to: end, control: mid)
        move.path = path
        move.timingFunction = CAMediaTimingFunction(name: .easeOut)

        let opacity = CAKeyframeAnimation(keyPath: "opacity")
        opacity.values = [0.0, 0.92, 0.72, 0.0]
        opacity.keyTimes = [0.0, 0.18, 0.62, 1.0]

        let scale = CAKeyframeAnimation(keyPath: "transform.scale")
        scale.values = [0.62, 1.05, 0.92]
        scale.keyTimes = [0.0, 0.35, 1.0]

        let rotate = CAKeyframeAnimation(keyPath: "transform.rotation.z")
        rotate.values = [0.0, Double(side) * 0.24, Double(-side) * 0.1]
        rotate.keyTimes = [0.0, 0.55, 1.0]

        let group = CAAnimationGroup()
        group.animations = [move, opacity, scale, rotate]
        group.duration = duration
        group.isRemovedOnCompletion = false
        group.fillMode = .forwards
        layer.add(group, forKey: "float")

        let gen = generation
        Task { @MainActor [weak self, weak layer] in
            try? await Task.sleep(for: .milliseconds(Int(duration * 1000) + 40))
            guard let self, self.generation == gen else { return }
            layer?.removeFromSuperlayer()
            self.activeCount = max(0, self.activeCount - 1)
            if self.activeCount == 0, self.prevLevel <= 0.01 {
                self.window?.orderOut(nil)
            }
        }
    }

    private static let palette: [NSColor] = [
        NSColor(srgbRed: 0.25, green: 0.85, blue: 0.78, alpha: 1),
        NSColor(srgbRed: 0.29, green: 0.52, blue: 1.0, alpha: 1),
        NSColor(srgbRed: 0.54, green: 0.41, blue: 1.0, alpha: 1),
        NSColor(srgbRed: 0.97, green: 0.98, blue: 1.0, alpha: 0.95),
    ]

    private static func singleNotePath(size s: CGFloat) -> CGPath {
        let p = CGMutablePath()
        // 简洁圆润单八分音符（CALayer 原点左下，Y 向上）
        p.addEllipse(in: CGRect(x: s * 0.16, y: s * 0.10, width: s * 0.38, height: s * 0.28))
        p.addRoundedRect(in: CGRect(x: s * 0.46, y: s * 0.24, width: s * 0.12, height: s * 0.62), cornerWidth: s * 0.05, cornerHeight: s * 0.05)
        p.move(to: CGPoint(x: s * 0.52, y: s * 0.86))
        p.addQuadCurve(to: CGPoint(x: s * 0.86, y: s * 0.58), control: CGPoint(x: s * 0.86, y: s * 0.82))
        p.addQuadCurve(to: CGPoint(x: s * 0.52, y: s * 0.72), control: CGPoint(x: s * 0.74, y: s * 0.68))
        p.closeSubpath()
        return p
    }

    private static func doubleNotePath(size s: CGFloat) -> CGPath {
        let p = CGMutablePath()
        // 简洁双八分音符（CALayer 原点左下，Y 向上）
        p.addEllipse(in: CGRect(x: s * 0.08, y: s * 0.10, width: s * 0.30, height: s * 0.24))
        p.addEllipse(in: CGRect(x: s * 0.56, y: s * 0.18, width: s * 0.30, height: s * 0.24))
        p.addRect(CGRect(x: s * 0.30, y: s * 0.22, width: s * 0.10, height: s * 0.54))
        p.addRect(CGRect(x: s * 0.78, y: s * 0.30, width: s * 0.10, height: s * 0.56))
        p.move(to: CGPoint(x: s * 0.30, y: s * 0.76))
        p.addLine(to: CGPoint(x: s * 0.88, y: s * 0.88))
        p.addLine(to: CGPoint(x: s * 0.88, y: s * 0.74))
        p.addLine(to: CGPoint(x: s * 0.30, y: s * 0.62))
        p.closeSubpath()
        return p
    }
}
