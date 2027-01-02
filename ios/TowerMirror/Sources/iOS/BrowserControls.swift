import UIKit

/// 地址栏和常用站均可横向滚动，窄屏分栏也能访问所有操作。
final class BrowserControls: UIView, UITextFieldDelegate {
    let address = UITextField()
    let sizeButton = UIButton(type: .system)
    private var sizeButtonWidth: NSLayoutConstraint!
    let back = UIButton(type: .system)
    let forward = UIButton(type: .system)
    let reload = UIButton(type: .system)
    let external = UIButton(type: .system)
    let add = UIButton(type: .system)
    let bookmarkItems = UIStackView()
    var submit: ((String) -> Void)?
    var visit: ((URL) -> Void)?
    var remove: ((URL) -> Void)?

    init(close: @escaping () -> Void) {
        super.init(frame: .zero)
        backgroundColor = .secondarySystemBackground
        address.borderStyle = .roundedRect
        address.placeholder = "网址或搜索关键词"
        address.accessibilityLabel = "浏览器地址栏"
        address.autocapitalizationType = .none
        address.autocorrectionType = .no
        address.keyboardType = .webSearch
        address.returnKeyType = .go
        address.clearButtonMode = .whileEditing
        address.delegate = self
        let closeButton = UIButton(type: .system)
        let row = UIStackView(arrangedSubviews: [back, forward, address, reload, external, closeButton])
        row.spacing = 4
        row.alignment = .center
        configure(back, "chevron.left", "后退")
        configure(forward, "chevron.right", "前进")
        configure(reload, "arrow.clockwise", "刷新")
        configure(external, "safari", "在系统浏览器打开")
        configure(closeButton, "xmark", "关闭浏览器")
        closeButton.addAction(UIAction { _ in close() }, for: .touchUpInside)
        address.widthAnchor.constraint(greaterThanOrEqualToConstant: 150).isActive = true
        bookmarkItems.spacing = 8
        bookmarkItems.alignment = .center
        sizeButton.translatesAutoresizingMaskIntoConstraints = false
        sizeButton.isHidden = true
        addSubview(sizeButton)
        sizeButtonWidth = sizeButton.widthAnchor.constraint(equalToConstant: 0)
        let first = scroll(row, leading: sizeButton.trailingAnchor), second = scroll(bookmarkItems)
        NSLayoutConstraint.activate([
            sizeButton.leadingAnchor.constraint(equalTo: safeAreaLayoutGuide.leadingAnchor),
            sizeButton.centerYAnchor.constraint(equalTo: first.centerYAnchor),
            sizeButton.heightAnchor.constraint(equalToConstant: 44),
            sizeButtonWidth,
        ])
        first.topAnchor.constraint(equalTo: safeAreaLayoutGuide.topAnchor, constant: 4).isActive = true
        second.topAnchor.constraint(equalTo: first.bottomAnchor, constant: 4).isActive = true
        second.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -4).isActive = true
        row.widthAnchor.constraint(greaterThanOrEqualTo: first.frameLayoutGuide.widthAnchor, constant: -16).isActive = true
        configure(add, "plus", "把当前页加入常用站")
    }

    required init?(coder: NSCoder) { fatalError() }

    private func configure(_ button: UIButton, _ symbol: String, _ label: String) {
        button.setImage(UIImage(systemName: symbol), for: .normal)
        button.accessibilityLabel = label
        button.toolTip = label
        button.widthAnchor.constraint(equalToConstant: 28).isActive = true
        button.heightAnchor.constraint(equalToConstant: 34).isActive = true
    }

    func showSizeButton(onPhone: Bool, expanded: Bool) {
        sizeButton.isHidden = !onPhone
        let width: CGFloat = onPhone ? 52 : 0
        if sizeButtonWidth.constant != width { sizeButtonWidth.constant = width }
        let title = expanded ? "弹窗" : "全屏"
        if sizeButton.currentTitle != title {
            sizeButton.setTitle(title, for: .normal)
            sizeButton.accessibilityLabel = expanded ? "恢复浏览器弹窗" : "全屏浏览器"
        }
    }

    private func scroll(_ stack: UIStackView, leading: NSLayoutXAxisAnchor? = nil) -> UIScrollView {
        let scroll = UIScrollView()
        scroll.showsHorizontalScrollIndicator = false
        scroll.translatesAutoresizingMaskIntoConstraints = false
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(scroll)
        scroll.addSubview(stack)
        NSLayoutConstraint.activate([
            scroll.leadingAnchor.constraint(equalTo: leading ?? safeAreaLayoutGuide.leadingAnchor),
            scroll.trailingAnchor.constraint(equalTo: safeAreaLayoutGuide.trailingAnchor),
            scroll.heightAnchor.constraint(equalToConstant: 38),
            stack.leadingAnchor.constraint(equalTo: scroll.contentLayoutGuide.leadingAnchor, constant: 8),
            stack.trailingAnchor.constraint(equalTo: scroll.contentLayoutGuide.trailingAnchor, constant: -8),
            stack.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor),
            stack.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor),
            stack.heightAnchor.constraint(equalTo: scroll.frameLayoutGuide.heightAnchor),
        ])
        return scroll
    }

    private func title(for node: ChromeBookmarkNode) -> String {
        node.title.isEmpty ? (node.url ?? "文件夹") : node.title
    }

    private func menuElement(_ node: ChromeBookmarkNode) -> UIMenuElement {
        if let children = node.children {
            return UIMenu(title: title(for: node), image: UIImage(systemName: "folder"),
                          children: children.map(menuElement))
        }
        let url = node.url.flatMap(BrowserURL.webURL)
        return UIAction(title: title(for: node), attributes: url == nil ? .disabled : []) { [weak self] _ in
            if let url { self?.visit?(url) }
        }
    }

    private func bookmarkButton(_ node: ChromeBookmarkNode) -> UIButton {
        let button = UIButton(type: .system)
        button.setTitle(title(for: node), for: .normal)
        button.accessibilityLabel = title(for: node)
        button.titleLabel?.lineBreakMode = .byTruncatingTail
        button.widthAnchor.constraint(lessThanOrEqualToConstant: 160).isActive = true
        if let children = node.children {
            button.setImage(UIImage(systemName: "folder"), for: .normal)
            let contents = children.map(menuElement)
            button.menu = UIMenu(children: contents.isEmpty ? [UIAction(title: "空文件夹", attributes: .disabled) { _ in }] : contents)
            button.showsMenuAsPrimaryAction = true
        } else if let url = node.url.flatMap(BrowserURL.webURL) {
            button.addAction(UIAction { [weak self] _ in self?.visit?(url) }, for: .touchUpInside)
        } else {
            button.isEnabled = false
        }
        return button
    }

    func showFavorites(_ favorites: [BrowserFavorite], imported: [ChromeBookmarkNode] = []) {
        for view in bookmarkItems.arrangedSubviews { bookmarkItems.removeArrangedSubview(view); view.removeFromSuperview() }
        for node in imported { bookmarkItems.addArrangedSubview(bookmarkButton(node)) }
        let label = UILabel()
        label.text = "常用站"
        label.font = .preferredFont(forTextStyle: .subheadline)
        label.textColor = .secondaryLabel
        if imported.isEmpty || !favorites.isEmpty { bookmarkItems.addArrangedSubview(label) }
        for favorite in favorites {
            let button = UIButton(type: .system)
            button.setTitle(String(favorite.title.prefix(24)), for: .normal)
            button.toolTip = favorite.url.absoluteString
            button.addAction(UIAction { [weak self] _ in self?.visit?(favorite.url) }, for: .touchUpInside)
            let delete = UIAction(title: "删除常用站", image: UIImage(systemName: "trash"), attributes: .destructive) {
                [weak self] _ in self?.remove?(favorite.url)
            }
            button.menu = UIMenu(children: [delete])  // 长按与 Mac 右键菜单。
            bookmarkItems.addArrangedSubview(button)
        }
        bookmarkItems.addArrangedSubview(add)
    }

    func textFieldShouldReturn(_ textField: UITextField) -> Bool {
        submit?(textField.text ?? "")
        textField.resignFirstResponder()
        return true
    }
}
