import AppKit
import CoreGraphics
import Darwin

/// 自检用的窗口像素探针：抓某个窗口「真实画在屏幕上」的样子，用来挡「标题加载成功、内容整片黑」。
///
/// 只能用 CGWindowListCreateImage：macOS 15 起它在 SDK 里被标成废弃，Swift 里直接调用会编译失败，
/// 所以运行时 dlopen 取符号；换成 ScreenCaptureKit 要异步流还要用户授权，自检进程拿不到像素，
/// 这项回归就没人挡了。同一进程抓自己的窗口不需要额外授权，拿不到图时如实报「无法截图」。
enum WindowPixelProbe {
    /// kCGWindowListOptionIncludingWindow
    static let includingWindow: UInt32 = 1 << 3
    /// kCGWindowImageBoundsIgnoreFraming：去掉阴影，坐标仍是屏幕坐标
    static let boundsIgnoreFraming: UInt32 = 1 << 0

    private typealias CaptureFn = @convention(c) (CGRect, UInt32, UInt32, UInt32) -> Unmanaged<CGImage>?

    private static let capture: CaptureFn? = {
        guard let handle = dlopen("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics", RTLD_NOW),
              let symbol = dlsym(handle, "CGWindowListCreateImage") else { return nil }
        return unsafeBitCast(symbol, to: CaptureFn.self)
    }()

    static var isAvailable: Bool { capture != nil }

    static func image(window: NSWindow) -> CGImage? {
        guard let capture else { return nil }
        let image = capture(.null, includingWindow, UInt32(window.windowNumber), boundsIgnoreFraming)
        // CGWindowListCreateImage 按 Create 规则返回，持有权在我们手上；用 takeUnretainedValue
        // 会漏一张 CGImage（自检每轮抓上百次）。
        return image?.takeRetainedValue()
    }

    /// 抓图并按 sRGB 解成像素数组，返回数组与缩放后的窗口尺寸。
    struct Snapshot {
        let image: CGImage
        let pixels: [UInt8]
        let width: Int
        let height: Int

        /// 视图在抓图里占的矩形（像素坐标，原点在左上）。
        func rect(for view: NSView, in window: NSWindow) -> CGRect {
            let scale = CGFloat(width) / window.frame.width
            let inWindow = view.convert(view.bounds, to: nil)
            // NSView 坐标系原点在左下，抓图原点在左上；窗口基坐标已含标题栏高度。
            return CGRect(x: inWindow.minX * scale,
                          y: (window.frame.height - inWindow.maxY) * scale,
                          width: inWindow.width * scale,
                          height: inWindow.height * scale)
                .intersection(CGRect(x: 0, y: 0, width: width, height: height))
        }

        /// 取视图中心一小块（避开边缘与滚动条），判断颜色时更稳。
        func centerPatch(for view: NSView, in window: NSWindow, fraction: CGFloat = 0.5) -> CGRect {
            let area = rect(for: view, in: window)
            guard area.width > 4, area.height > 4 else { return area }
            let inset = (area.width * (1 - fraction) / 2, area.height * (1 - fraction) / 2)
            return area.insetBy(dx: inset.0, dy: inset.1)
        }

        /// 一块区域的平均色（0-255）；区域被裁空或全透明时返回 nil。
        func averageColor(in rect: CGRect) -> (red: Int, green: Int, blue: Int, alpha: Int)? {
            let x0 = max(0, Int(rect.minX)), y0 = max(0, Int(rect.minY))
            let x1 = min(width, Int(rect.maxX)), y1 = min(height, Int(rect.maxY))
            guard x1 > x0, y1 > y0 else { return nil }
            var sums = (r: 0, g: 0, b: 0, a: 0), count = 0
            for y in y0..<y1 {
                for x in x0..<x1 {
                    let i = (y * width + x) * 4
                    sums.r += Int(pixels[i]); sums.g += Int(pixels[i + 1])
                    sums.b += Int(pixels[i + 2]); sums.a += Int(pixels[i + 3])
                    count += 1
                }
            }
            guard count > 0 else { return nil }
            return (sums.r / count, sums.g / count, sums.b / count, sums.a / count)
        }

        /// 整张抓图里出现最多的颜色样本：判断「整片黑」时用它给证据。
        func dominantColor(step: Int = 7) -> (red: Int, green: Int, blue: Int) {
            var buckets: [Int: Int] = [:]
            var y = 0
            while y < height {
                var x = 0
                while x < width {
                    let i = (y * width + x) * 4
                    // 每通道压到 32 级：同色系轻微差异算同一个桶。
                    let key = (Int(pixels[i]) >> 3) << 10 | (Int(pixels[i + 1]) >> 3) << 5 | (Int(pixels[i + 2]) >> 3)
                    buckets[key, default: 0] += 1
                    x += step
                }
                y += step
            }
            let best = buckets.max { $0.value < $1.value }?.key ?? 0
            return ((best >> 10 & 31) * 8, (best >> 5 & 31) * 8, (best & 31) * 8)
        }
    }

    static func snapshot(window: NSWindow) -> Snapshot? {
        guard let image = image(window: window) else { return nil }
        let width = image.width, height = image.height
        guard width > 0, height > 0 else { return nil }
        var pixels = [UInt8](repeating: 0, count: width * height * 4)
        guard let space = CGColorSpace(name: CGColorSpace.sRGB) else { return nil }
        // draw 必须写在闭包里：闭包外像素指针已失效，再画就是往已释放内存写。
        let drawn = pixels.withUnsafeMutableBytes { raw -> Bool in
            guard let context = CGContext(data: raw.baseAddress, width: width, height: height,
                                          bitsPerComponent: 8, bytesPerRow: width * 4, space: space,
                                          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            else { return false }
            context.draw(image, in: CGRect(x: 0, y: 0, width: width, height: height))
            return true
        }
        guard drawn else { return nil }
        return Snapshot(image: image, pixels: pixels, width: width, height: height)
    }
}

extension CGRect {
    /// 从左上角量起的一小块，按抓图倍率换算。
    func corner(_ part: CGRect, scale: CGFloat) -> CGRect {
        CGRect(x: minX + part.minX * scale, y: minY + part.minY * scale, width: part.width * scale, height: part.height * scale)
    }
}
