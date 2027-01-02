import AppKit

final class MacBrowserFindBar: NSView {
    let field = NSSearchField()
    private let status = NSTextField(labelWithString: "")
    var next: (() -> Void)?
    var previous: (() -> Void)?
    var onClose: (() -> Void)?

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        viewDidChangeEffectiveAppearance()
        layer?.cornerRadius = 6
        field.placeholderString = "页内查找"
        field.setAccessibilityLabel("页内查找")
        field.target = self
        field.action = #selector(findNext)
        field.widthAnchor.constraint(greaterThanOrEqualToConstant: 80).isActive = true
        field.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        status.font = .systemFont(ofSize: 11)
        status.setAccessibilityLabel("页内查找结果")
        status.textColor = .secondaryLabelColor
        status.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        let row = NSStackView(views: [field, status,
            button("chevron.up", "上一个", #selector(findPrevious)),
            button("chevron.down", "下一个", #selector(findNext)),
            button("xmark", "关闭查找", #selector(closeFind))])
        row.spacing = 3
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 6),
            row.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -6),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 4),
            row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -4),
        ])
        isHidden = true
    }

    required init?(coder: NSCoder) { fatalError() }

    /// 底色是算好的一份，不会自己变，换了深浅要重算。
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        effectiveAppearance.performAsCurrentDrawingAppearance { layer?.backgroundColor = NSColor.windowBackgroundColor.cgColor }
    }

    func showResult(found: Bool) { status.stringValue = found ? "" : "未找到" }

    private func button(_ symbol: String, _ title: String, _ action: Selector) -> NSButton {
        let button = NSButton(image: NSImage(systemSymbolName: symbol, accessibilityDescription: title)!,
                              target: self, action: action)
        button.bezelStyle = .texturedRounded
        button.toolTip = title
        button.widthAnchor.constraint(equalToConstant: 22).isActive = true
        return button
    }

    @objc private func findNext() { next?() }
    @objc private func findPrevious() { previous?() }
    @objc private func closeFind() { onClose?() }
}
