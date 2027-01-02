import UIKit

/// 刚打开语音的那一下：一片柔和的彩光从圆钮涌出、漫过整屏，页面被推一下再弹回来。放完就拆，平时不占东西。
@MainActor
enum VoiceGlowWave {
    static let length = 1.2
    static let seed: CGFloat = 44                                    // 起手和圆钮一样大

    /// 颜色按位置铺：上边淡黄和粉，中间紫，下边蓝，相邻的顺着过渡；少用橙和红，盖在深色页面上会发棕；光浪扫到哪儿，哪儿的颜色才显出来。
    private static let field: CGImage? = {
        let spots: [(x: Double, y: Double, reach: Double, color: [Double])] = [
            (0.02, 0.04, 0.34, [255, 214, 120]), (0.98, 0.08, 0.40, [255, 140, 205]), (0.06, 0.36, 0.38, [232, 150, 255]), (0.95, 0.50, 0.40, [176, 132, 255]),
            (0.10, 0.74, 0.36, [140, 140, 255]), (0.75, 0.98, 0.36, [80, 160, 255]), (0.10, 1.05, 0.34, [80, 212, 255]),
        ]
        let width = 40, height = 86                                  // 本来就是糊的，画小图拉大，几乎不费时间
        var bytes = [UInt8](repeating: 255, count: width * height * 4)
        for row in 0..<height {
            for column in 0..<width {
                let x = Double(column) / Double(width - 1), y = Double(row) / Double(height - 1)
                let weights = spots.map { exp(-(pow(x - $0.x, 2) + pow((y - $0.y) * 1.25, 2)) / (2 * pow($0.reach * 0.62, 2))) }, all = weights.reduce(0, +)
                for part in 0..<3 { bytes[(row * width + column) * 4 + part] = UInt8(zip(weights, spots).reduce(0) { $0 + $1.0 * $1.1.color[part] } / all) }
            }
        }
        return CGContext(data: &bytes, width: width, height: height, bitsPerComponent: 8, bytesPerRow: width * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                         bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)?.makeImage()
    }()

    static func run(in layer: CALayer, from start: CGPoint) {
        let size = layer.bounds.size, side = 2 * hypot(max(start.x, size.width - start.x), max(start.y, size.height - start.y)) / 0.6      // 最远的角也落进中间那片匀的
        let wave = CALayer(), front = CAGradientLayer()
        wave.frame = layer.bounds
        wave.contents = field
        wave.opacity = 0
        front.type = .radial
        front.startPoint = CGPoint(x: 0.5, y: 0.5)
        front.endPoint = CGPoint(x: 1, y: 1)
        front.colors = [0.46, 0.46, 0.62, 0.42, 0].map { UIColor(white: 0, alpha: $0).cgColor }                // 浪头略亮，边缘化开
        front.locations = [0, 0.6, 0.84, 0.93, 1]
        front.frame = CGRect(x: start.x - side / 2, y: start.y - side / 2, width: side, height: side)
        wave.mask = front
        let grow = CABasicAnimation(keyPath: "transform.scale"), fade = CAKeyframeAnimation(keyPath: "opacity")
        grow.fromValue = seed / side
        grow.toValue = 1
        grow.duration = 0.7
        grow.timingFunction = CAMediaTimingFunction(controlPoints: 0.35, 0.1, 0.5, 1)
        fade.values = [1, 1, 0.35, 0]
        fade.keyTimes = [0, 0.4, 0.7, 1]
        fade.duration = length
        CATransaction.begin()
        CATransaction.setCompletionBlock { wave.removeFromSuperlayer() }
        layer.addSublayer(wave)
        front.add(grow, forKey: "grow")
        wave.add(fade, forKey: "fade")
        CATransaction.commit()
    }

    /// 页面缩成圆角卡片，朝光浪来的反方向让一下，再回到原样；只动外观，不改排版。
    static func push(_ page: UIView, from start: CGPoint) {
        guard page.transform.isIdentity else { return }
        let away = CGVector(dx: page.bounds.midX - start.x, dy: page.bounds.midY - start.y), far = max(1, hypot(away.dx, away.dy)), x = away.dx / far, y = away.dy / far
        let clipped = page.clipsToBounds, corner = page.layer.cornerRadius
        page.clipsToBounds = true
        page.layer.cornerRadius = 44
        UIView.animateKeyframes(withDuration: length, delay: 0, options: [.allowUserInteraction, .calculationModeCubic]) {
            UIView.addKeyframe(withRelativeStartTime: 0, relativeDuration: 0.22) { page.transform = CGAffineTransform(translationX: 9 * x, y: 9 * y).scaledBy(x: 0.945, y: 0.985) }
            UIView.addKeyframe(withRelativeStartTime: 0.22, relativeDuration: 0.25) { page.transform = CGAffineTransform(translationX: -3 * x, y: -3 * y).scaledBy(x: 0.972, y: 0.984) }
            UIView.addKeyframe(withRelativeStartTime: 0.6, relativeDuration: 0.4) { page.transform = .identity }
        } completion: { _ in
            page.transform = .identity
            page.clipsToBounds = clipped
            page.layer.cornerRadius = corner
        }
    }
}

extension UIColor {
    convenience init(voice hex: UInt32, alpha: CGFloat = 1) {
        self.init(red: CGFloat(hex >> 16) / 255, green: CGFloat(hex >> 8 & 255) / 255, blue: CGFloat(hex & 255) / 255, alpha: alpha)
    }
}
