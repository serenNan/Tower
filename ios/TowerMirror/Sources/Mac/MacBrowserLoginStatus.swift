import AppKit

/// 展示提示和失败两种互斥状态；只转发明确点击，不接触凭据或公司次数锁。
final class MacBrowserLoginStatus: NSView {
    /// 折成几行要先知道有多宽：宽度一定就告诉它，高度再跟着变。
    private final class Message: NSTextField {
        override func setFrameSize(_ size: NSSize) {
            super.setFrameSize(size)
            let width = alignmentRect(forFrame: NSRect(origin: .zero, size: size)).width
            if preferredMaxLayoutWidth != width { preferredMaxLayoutWidth = width }
        }
    }
    let messageLabel: NSTextField = Message(wrappingLabelWithString: "")
    let loginButton = NSButton(title: "登录", target: nil, action: nil)
    let retryButton = NSButton(title: "重试", target: nil, action: nil)
    /// 不想理会、收起这一行用的；没给它文字就不出现。
    let dismissButton = NSButton(title: "", target: nil, action: nil)
    var onLogin: (() -> Void)?
    var onRetry: (() -> Void)?
    var onDismiss: (() -> Void)?
    /// 普通文字的颜色，跟 Tower 主题走：系统是浅色、Tower 是深色时，系统的字色会看不清。
    var ink = NSColor.labelColor { didSet { paint() } }
    private enum Mode { case hidden, prompt, failure }
    private var mode = Mode.hidden

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 4
        messageLabel.font = .systemFont(ofSize: 12)
        // 窄窗口放不下就折行，最多三行；再长才省略，鼠标停上去看全文。
        messageLabel.isSelectable = false
        messageLabel.maximumNumberOfLines = 3
        messageLabel.cell?.truncatesLastVisibleLine = true
        messageLabel.setAccessibilityLabel("浏览器登录状态")
        messageLabel.setContentCompressionResistancePriority(.init(1), for: .horizontal)
        messageLabel.setContentHuggingPriority(.init(1), for: .horizontal)
        loginButton.target = self
        loginButton.action = #selector(login)
        loginButton.setAccessibilityLabel("登录")
        retryButton.target = self
        retryButton.action = #selector(retry)
        retryButton.setAccessibilityLabel("重试")
        dismissButton.target = self
        dismissButton.action = #selector(dismiss)
        let row = NSStackView(views: [messageLabel, loginButton, retryButton, dismissButton])
        row.spacing = 6
        row.translatesAutoresizingMaskIntoConstraints = false
        addSubview(row)
        NSLayoutConstraint.activate([
            row.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 6),
            row.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -6),
            row.topAnchor.constraint(equalTo: topAnchor, constant: 4),
            row.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -4),
        ])
        render(.hidden, message: "", enabled: false)
    }

    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        effectiveAppearance.performAsCurrentDrawingAppearance { paint() }
    }

    /// button 给 nil 就只有文字，比如正在进行时。
    func showPrompt(_ message: String?, enabled: Bool, button: String? = "登录", dismiss: String? = nil) {
        guard let message, !message.isEmpty else {
            if mode == .prompt { render(.hidden, message: "", enabled: false) }
            return
        }
        loginButton.title = button ?? ""
        loginButton.setAccessibilityLabel(button)
        // 有两个按钮时分清主次。
        loginButton.bezelColor = dismiss == nil ? nil : .controlAccentColor
        render(.prompt, message: message, enabled: enabled, dismiss: dismiss)
    }

    func showFailure(_ message: String?, dismiss: String? = nil) {
        guard let message, !message.isEmpty else {
            if mode == .failure { render(.hidden, message: "", enabled: false) }
            return
        }
        render(.failure, message: message, enabled: true, dismiss: dismiss)
    }

    func clear() { render(.hidden, message: "", enabled: false) }

    private func render(_ mode: Mode, message: String, enabled: Bool, dismiss: String? = nil) {
        self.mode = mode
        paint()
        messageLabel.stringValue = message
        messageLabel.toolTip = message.isEmpty ? nil : message
        loginButton.isHidden = mode != .prompt || loginButton.title.isEmpty
        loginButton.isEnabled = mode == .prompt && enabled
        retryButton.isHidden = mode != .failure
        retryButton.isEnabled = mode == .failure
        dismissButton.title = dismiss ?? ""
        dismissButton.setAccessibilityLabel(dismiss)
        dismissButton.isHidden = dismiss == nil
        isHidden = mode == .hidden
    }

    /// 请用户点一下不是出错，只有失败才用红色。
    private func paint() {
        layer?.backgroundColor = (mode == .failure ? NSColor.systemRed : .controlAccentColor).withAlphaComponent(0.1).cgColor
        messageLabel.textColor = mode == .failure ? .systemRed : ink
    }

    @objc private func login() {
        guard mode == .prompt, !isHiddenOrHasHiddenAncestor, loginButton.isEnabled, !loginButton.isHidden else { return }
        onLogin?()
    }

    @objc private func dismiss() { onDismiss?() }

    @objc private func retry() {
        guard mode == .failure, !isHiddenOrHasHiddenAncestor, retryButton.isEnabled, !retryButton.isHidden else { return }
        onRetry?()
    }
}
