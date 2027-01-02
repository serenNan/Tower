#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// 系统 SF Symbol 栅格化后作为网页蒙版，颜色仍跟随按钮的 currentColor。
enum BrowserSymbol {
    static let pointSize: CGFloat = 34

    static let css: String = {
        let symbols = [(".browserbtn", "globe"), ("#fdl", "sidebar.left"), ("#fdr", "sidebar.right")]
        // 三个符号按同一像素比例显示（globe 为 19px 基准），避免 contain 把宽扁的 sidebar 缩得比 globe 小。
        let ref = pngData(systemName: "globe").flatMap(pixelSize)?.width ?? 0
        let masks = symbols.compactMap { selector, name -> String? in
            guard let png = pngData(systemName: name), let px = pixelSize(png), ref > 0 else { return nil }
            let image = "url(\"data:image/png;base64,\(png.base64EncodedString())\")"
            let w = String(format: "%.2f", 19 * px.width / ref), h = String(format: "%.2f", 19 * px.height / ref)
            return "\(selector)::after{width:\(w)px;height:\(h)px;-webkit-mask-image:\(image);mask-image:\(image)}"
        }
        guard masks.count == symbols.count else { return "" } // 任一符号不可用时保留服务端 SVG 后备。
        return """
        .browserbtn>svg,.foldbtn>svg{display:none}
        .browserbtn,.foldbtn{align-items:center;justify-content:center;align-self:center;height:30px;line-height:0}
        .browserbtn::after,.foldbtn::after{content:"";position:static;inset:auto;flex:none;display:block;margin:0;background-color:currentColor;-webkit-mask-size:contain;mask-size:contain;-webkit-mask-repeat:no-repeat;mask-repeat:no-repeat;-webkit-mask-position:center;mask-position:center}
        """ + masks.joined()
    }()

    /// 读 PNG IHDR 的宽高（像素）。
    static func pixelSize(_ png: Data) -> (width: CGFloat, height: CGFloat)? {
        guard png.count >= 24 else { return nil }
        let b = [UInt8](png[16..<24])
        let w = b[0..<4].reduce(0) { $0 << 8 | Int($1) }, h = b[4..<8].reduce(0) { $0 << 8 | Int($1) }
        return w > 0 && h > 0 ? (CGFloat(w), CGFloat(h)) : nil
    }

    static func pngData(systemName: String) -> Data? {
        #if os(macOS)
        guard let symbol = NSImage(systemSymbolName: systemName, accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(pointSize: pointSize, weight: .regular)),
              let data = symbol.tiffRepresentation,
              let bitmap = NSBitmapImageRep(data: data) else { return nil }
        return bitmap.representation(using: .png, properties: [:])
        #else
        guard let symbol = UIImage(systemName: systemName, withConfiguration: UIImage.SymbolConfiguration(pointSize: pointSize, weight: .regular)) else { return nil }
        return UIGraphicsImageRenderer(size: symbol.size).image { _ in symbol.draw(at: .zero) }.pngData()
        #endif
    }
}
