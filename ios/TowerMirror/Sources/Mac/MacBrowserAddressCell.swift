import AppKit

/// 地址框去系统凸起下拉按钮：只画文本（drawInterior），不画右侧箭头。
/// 文本输入、⌘ 补全、键盘上下键仍走 NSComboBox 原逻辑——按钮只是视觉去掉。
final class MacBrowserAddressCell: NSComboBoxCell {
    /// 系统把字贴着上边排，在自绘的圆角条里会偏上；看和改都用同一个上下居中的框。
    private func centered(_ frame: NSRect) -> NSRect {
        guard let font else { return frame }
        let line = ceil(font.ascender - font.descender + font.leading)
        return frame.insetBy(dx: 0, dy: max(0, floor((frame.height - line) / 2)))
    }

    override func draw(withFrame cellFrame: NSRect, in controlView: NSView) {
        drawInterior(withFrame: centered(cellFrame), in: controlView)
    }

    override func edit(withFrame rect: NSRect, in controlView: NSView, editor: NSText, delegate: Any?, event: NSEvent?) {
        super.edit(withFrame: centered(rect), in: controlView, editor: editor, delegate: delegate, event: event)
    }

    override func select(withFrame rect: NSRect, in controlView: NSView, editor: NSText, delegate: Any?, start: Int, length: Int) {
        super.select(withFrame: centered(rect), in: controlView, editor: editor, delegate: delegate, start: start, length: length)
    }
}
