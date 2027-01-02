#if TOWER_CHROMIUM
import AppKit

/// 盖在网页上的控制提示：AI 在哪、在做什么、怎么收回。整个授权期都在，空闲久了收成角落里的小按钮，不挡网页。
@MainActor
final class BrowserAgentFeedback: NSView {
    private let stop = NSButton(title: "", target: nil, action: nil)
    private var onStop: (() -> Void)?
    private var edges: [CAGradientLayer] = []
    private static let waiting = "AI 待命中"
    private var status = BrowserAgentFeedback.waiting
    private var bar = CGRect.zero
    private var target = CGRect.zero
    private var pointer = CGPoint.zero
    private var previous: CGPoint?
    private var confirmed = false
    private var progress: CGFloat = 0
    private var reduced = false
    /// 提示条靠上还是靠下：挡住目标才换边，换了就不再跳回来，免得在眼前来回跳。
    private var above = false
    /// 空闲收起：只剩角落里的小按钮，边光变淡并停住。
    private var quiet = false
    /// 光标还剩多少：停手后淡掉，不压着刚填的字。
    private var ghost: CGFloat = 0
    private var idle: Task<Void, Never>?
    private let ink = NSColor(srgbRed: 0.19, green: 0.52, blue: 1, alpha: 1)
    private let graphite = NSColor(srgbRed: 0.07, green: 0.10, blue: 0.16, alpha: 1)

    override var isFlipped: Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? {
        guard let superview, !isHidden, !stop.isHidden else { return nil }
        return stop.hitTest(convert(point, from: superview))
    }

    func mount(_ view: NSView, onStop: @escaping () -> Void) {
        guard let host = view.superview else { return }
        self.onStop = onStop
        identifier = NSUserInterfaceItemIdentifier("TowerAgentFeedback")
        frame = view.frame
        autoresizingMask = [.width, .height]
        wantsLayer = true
        layer?.masksToBounds = true
        stop.target = self
        stop.action = #selector(takeOver)
        stop.isBordered = false
        stop.isTransparent = true
        stop.setAccessibilityLabel("收回 AI 浏览器控制权")
        addSubview(stop)
        host.addSubview(self, positioned: .above, relativeTo: view)
        NSWorkspace.shared.notificationCenter.addObserver(self, selector: #selector(updateMotion),
            name: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification, object: nil)
        updateMotion()
        rest()
    }

    @objc private func takeOver() { onStop?() }

    @objc private func updateMotion() {
        reduced = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        edges.forEach { $0.removeFromSuperlayer() }
        edges = (0..<4).map { index in
            let edge = CAGradientLayer()
            edge.colors = [0.58, 0.22, 0.055, 0].map { ink.withAlphaComponent($0).cgColor }
            edge.locations = [0, 0.12, 0.55, 1]
            edge.startPoint = index < 2 ? CGPoint(x: index, y: 0) : CGPoint(x: 0, y: index - 2)
            edge.endPoint = index < 2 ? CGPoint(x: 1 - index, y: 0) : CGPoint(x: 0, y: 3 - index)
            edge.opacity = quiet ? 0.3 : 0.68
            layer?.addSublayer(edge)
            if !reduced, !quiet {
                let wave = CABasicAnimation(keyPath: "opacity")
                wave.fromValue = 0.36
                wave.toValue = 1
                wave.duration = 2.4
                wave.autoreverses = true
                wave.repeatCount = .infinity
                wave.timeOffset = [0, 2.4, 1.2, 3.6][index]
                wave.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
                edge.add(wave, forKey: "breathe")
            }
            return edge
        }
        needsLayout = true
        needsDisplay = true
    }

    override func layout() {
        super.layout()
        let depth = min(36, min(bounds.width, bounds.height) * 0.12)
        for (index, side) in [CGRectEdge.minXEdge, .maxXEdge, .minYEdge, .maxYEdge].enumerated() where index < edges.count {
            edges[index].frame = bounds.divided(atDistance: depth, from: side).slice
        }
        positionBar()
    }

    private func positionBar() {
        let width = min(quiet || bounds.width < 228 ? 92 : 244, max(0, bounds.width - 16))
        func place(_ above: Bool) -> CGRect {
            CGRect(x: quiet ? bounds.maxX - width - 12 : floor(bounds.midX - width / 2), y: above ? 12 : bounds.height - 60, width: width, height: 44)
        }
        func covers(_ above: Bool) -> Bool { !target.isEmpty && place(above).insetBy(dx: -8, dy: -8).intersects(target) }
        if covers(above), !covers(!above) { above.toggle() }
        bar = place(above)
        stop.isHidden = width < 92 || bounds.height < 68
        stop.frame = CGRect(x: bar.maxX - 84, y: bar.minY + 7, width: 77, height: 30)
    }

    private func show(_ value: String) {
        status = value
        setAccessibilityValue(value)
        positionBar()
        needsDisplay = true
    }

    /// 读取、滚动、等待这类没有落点的动作：只写在做什么，光标收起来。
    func note(_ value: String) {
        wake()
        ghost = 0
        show(value)
    }

    /// 停手：光标淡掉；一阵子没有下一步就把提示条收起来，动画也停住。
    func rest() {
        target = .zero
        confirmed = false
        show(Self.waiting)
        idle?.cancel()
        idle = Task { [weak self] in
            guard (try? await Task.sleep(for: .seconds(1))) != nil else { return }
            while let self, self.ghost > 0 {
                self.ghost = self.reduced ? 0 : max(0, self.ghost - 0.08)
                self.needsDisplay = true
                guard (try? await Task.sleep(for: .milliseconds(30))) != nil else { return }
            }
            guard (try? await Task.sleep(for: .seconds(14))) != nil, let self else { return }
            (self.quiet, self.above) = (true, false)
            self.updateMotion()
            self.positionBar()
        }
    }

    private func wake() {
        idle?.cancel()
        idle = nil
        guard quiet else { return }
        quiet = false
        updateMotion()
        positionBar()
    }

    func approach(_ view: NSView, geometry: [Double], status: String) async throws {
        guard let host = view.superview, superview === host, geometry.count == 6, geometry.allSatisfy({ $0.isFinite }),
              geometry[4] > 0, geometry[5] > 0 else { throw CancellationError() }
        wake()
        ghost = 1
        let original = view.frame
        frame = original
        let horizontal = bounds.width / geometry[4]
        let vertical = bounds.height / geometry[5]
        target = CGRect(x: geometry[0] * horizontal, y: geometry[1] * vertical,
                        width: geometry[2] * horizontal, height: geometry[3] * vertical)
        let end = CGPoint(x: target.midX, y: target.midY)
        guard bounds.contains(end) else { throw CancellationError() }
        let start = previous.flatMap { bounds.contains($0) ? $0 : nil } ??
            CGPoint(x: bounds.width * 0.78, y: min(44, bounds.midY))
        show(status)
        try await animate(duration: 0.12) { fraction in
            let eased = fraction * fraction * (3 - 2 * fraction)
            let arc = min(30, abs(end.x - start.x) * 0.10) * sin(.pi * eased)
            self.pointer = CGPoint(x: start.x + (end.x - start.x) * eased,
                                   y: max(1, start.y + (end.y - start.y) * eased - arc))
        }
        guard view.frame == original, frame == original, view.superview === host else { throw CancellationError() }
        previous = end
    }

    func confirm(_ value: String) async throws {
        confirmed = true
        show(value)
        try await animate(duration: 0.08) { _ in }
    }

    private func animate(duration: TimeInterval, update: (CGFloat) -> Void) async throws {
        let start = ProcessInfo.processInfo.systemUptime
        repeat {
            guard superview != nil else { throw CancellationError() }
            progress = reduced ? 1 : min(1, (ProcessInfo.processInfo.systemUptime - start) / duration)
            update(progress)
            needsDisplay = true
            if reduced { try await Task.sleep(for: .seconds(duration)) }
            else if progress < 1 { try await Task.sleep(for: .milliseconds(16)) }
        } while progress < 1
    }

    override func draw(_ dirtyRect: NSRect) {
        if !target.isEmpty {
            let intensity = confirmed ? 1 - progress : progress
            let outline = NSBezierPath(roundedRect: target.insetBy(dx: -3, dy: -3), xRadius: 7, yRadius: 7)
            ink.withAlphaComponent(0.65 * intensity).setStroke()
            outline.lineWidth = 1.5
            outline.stroke()
            if confirmed && !reduced {
                let radius = 4 + progress * 25
                ink.withAlphaComponent(intensity).setStroke()
                let ring = NSBezierPath(ovalIn: CGRect(x: pointer.x - radius, y: pointer.y - radius,
                                                       width: radius * 2, height: radius * 2))
                ring.lineWidth = 2
                ring.stroke()
            }
            // 提示条窄得放不下字时，才在光标旁边写在做什么。
            if bar.width < 212 { drawBadge() }
        }
        if ghost > 0 { drawPointer() }
        if !stop.isHidden { drawBar() }
    }

    private func drawPointer() {
        NSGraphicsContext.saveGraphicsState()
        defer { NSGraphicsContext.restoreGraphicsState() }
        if target.isEmpty { NSGraphicsContext.current?.cgContext.setAlpha(0.5 * ghost) }
        let shadow = NSShadow()
        shadow.shadowColor = ink.withAlphaComponent(0.7)
        shadow.shadowBlurRadius = 9
        shadow.shadowOffset = .zero
        shadow.set()
        let arrow = NSBezierPath()
        arrow.move(to: pointer)
        for offset in [(5, 20), (9, 13), (18, 11)] {
            arrow.line(to: CGPoint(x: pointer.x + CGFloat(offset.0), y: pointer.y + CGFloat(offset.1)))
        }
        arrow.close()
        arrow.lineJoinStyle = .round
        arrow.lineWidth = 3
        NSColor.white.setStroke()
        arrow.stroke()
        graphite.setFill()
        arrow.fill()
        if !target.isEmpty { text("✦", color: ink).draw(at: CGPoint(x: pointer.x + 11, y: pointer.y - 11)) }
    }

    private func text(_ value: String, color: NSColor) -> NSAttributedString {
        NSAttributedString(string: value, attributes: [
            .foregroundColor: color, .font: NSFont.systemFont(ofSize: 12, weight: .semibold)
        ])
    }

    private func pill(_ rect: CGRect, color: NSColor) {
        color.setFill()
        NSBezierPath(roundedRect: rect, xRadius: rect.height / 2, yRadius: rect.height / 2).fill()
    }

    private func drawBar() {
        pill(bar, color: graphite.withAlphaComponent(0.94))
        pill(stop.frame, color: .white)
        let title = text("收回控制", color: graphite)
        title.draw(at: CGPoint(x: floor(stop.frame.midX - title.size().width / 2),
                               y: floor(stop.frame.midY - title.size().height / 2)))
        if bar.width < 212 { return }
        text("✦", color: NSColor(srgbRed: 0.5, green: 0.8, blue: 1, alpha: 1))
            .draw(at: CGPoint(x: bar.minX + 15, y: bar.midY - 8))
        text(status, color: .white).draw(at: CGPoint(x: bar.minX + 36, y: bar.midY - 8))
    }

    private func drawBadge() {
        let label = text("AI · " + status, color: graphite)
        let width = ceil(label.size().width) + 20
        let left = pointer.x + 20 + width > bounds.width - 4 ? pointer.x - width - 8 : pointer.x + 20
        let gap = min(56, max(20, target.height / 2 + 8))
        let top = pointer.y + gap + 30 > bounds.height ? pointer.y - gap - 26 : pointer.y + gap
        let badge = CGRect(x: max(4, min(left, bounds.width - width - 4)), y: max(4, top), width: width, height: 26)
        pill(badge, color: .white)
        ink.withAlphaComponent(0.35).setStroke()
        NSBezierPath(roundedRect: badge, xRadius: 13, yRadius: 13).stroke()
        label.draw(at: CGPoint(x: badge.minX + 10, y: badge.midY - label.size().height / 2))
    }
}
#endif
