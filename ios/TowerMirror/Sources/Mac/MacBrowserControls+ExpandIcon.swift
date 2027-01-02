import AppKit

/// 全屏/恢复图标：参考图是细线的「东北 + 西南」一对箭头，箭头尖用 Apple 那种 L 形直角，
/// 不是实心三角。SF 符号同名的内外向语义容易和参考图反，这里用 12pt 路径直接画两态。
/// 全屏（outward）：L 形尖朝东北、西南两角；恢复（restore）：L 形尖朝中心。
enum MacBrowserExpandIcon {
    static func image(outward: Bool, size: CGFloat = MacBrowserControls.iconPointSize) -> NSImage {
        let image = NSImage(size: NSSize(width: size, height: size), flipped: false) { _ in
            let pad = size * 0.08
            let lo = pad, hi = size - pad
            let center = size / 2
            let gap = size * 0.18
            let path = NSBezierPath()
            let pairs: [(outer: NSPoint, inner: NSPoint)] = [
                (NSPoint(x: hi, y: hi), NSPoint(x: center + gap, y: center + gap)),
                (NSPoint(x: lo, y: lo), NSPoint(x: center - gap, y: center - gap)),
            ]
            for pair in pairs {
                let tip = outward ? pair.outer : pair.inner
                let start = outward ? pair.inner : pair.outer
                arrow(path, from: start, to: tip, arm: size * 0.3)
            }
            path.lineWidth = size * 0.1
            path.lineCapStyle = .round
            path.lineJoinStyle = .round
            NSColor.black.setStroke()
            path.stroke()
            return true
        }
        image.isTemplate = true
        return image
    }

    /// 一截「短斜杆 + L 形尖」：尖在 `tip`，L 两臂沿坐标轴回折，不填充。
    private static func arrow(_ path: NSBezierPath, from start: NSPoint, to tip: NSPoint, arm: CGFloat) {
        let dx = tip.x - start.x, dy = tip.y - start.y
        let len = max(0.001, (dx * dx + dy * dy).squareRoot())
        let ux = dx / len, uy = dy / len
        // 斜杆只画靠尖的一半，留出中心空隙。
        let shaftStart = NSPoint(x: tip.x - ux * len * 0.6, y: tip.y - uy * len * 0.6)
        path.move(to: shaftStart)
        path.line(to: tip)
        let sx: CGFloat = dx >= 0 ? 1 : -1
        let sy: CGFloat = dy >= 0 ? 1 : -1
        path.move(to: NSPoint(x: tip.x - sx * arm, y: tip.y))
        path.line(to: tip)
        path.line(to: NSPoint(x: tip.x, y: tip.y - sy * arm))
    }
}
