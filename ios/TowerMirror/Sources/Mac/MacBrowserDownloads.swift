#if TOWER_CHROMIUM
import AppKit

/// 网页下载的一个文件。
@MainActor
final class BrowserDownload {
    let tab: UUID
    /// 只为下载弹出的窗口，记下是哪一页弹的；直接在本页下的为空。
    let opener: UUID?
    let id: UInt32
    let file: URL
    /// 会话 AI 控制期间开始的；没接管时用户自己下的不告诉它。
    let controlled: Bool
    let started = ContinuousClock.now
    var state = TowerDownloadState.started
    /// 已经告诉过会话 AI。
    var reported = false

    init(tab: UUID, opener: UUID?, id: UInt32, file: URL, controlled: Bool) {
        (self.tab, self.opener, self.id, self.file, self.controlled) = (tab, opener, id, file, controlled)
    }
}

extension MacBrowserPanel {
    /// 和 Chrome 一样直接存进下载目录，右上角提示一下；bare 表示这个新窗口只用来下载，从没打开过网页。
    func download(_ id: UInt32, _ file: URL, _ state: TowerDownloadState, from tab: UUID, bare: Bool, in group: MacBrowserRuntimeGroup) {
        let item: BrowserDownload
        if let known = group.downloads.first(where: { $0.tab == tab && $0.id == id }) { item = known } else {
            item = BrowserDownload(tab: tab, opener: group.tabs[tab]?.opener, id: id, file: file, controlled: agentControl.causes(group))
            group.downloads.append(item)
        }
        item.state = state
        // 让程序坞的「下载」跳一下，和其他浏览器一致。
        if state == .finished { DistributedNotificationCenter.default().post(name: .init("com.apple.DownloadFileFinished"), object: file.path) }
        if isCurrent(group) { downloadTip.show(file, state) }
        guard bare, let opener = group.tabs[tab]?.opener else { return }
        // 空白窗口先让开，等下完再收掉：收早了就收不到下载结果。
        DispatchQueue.main.async { [weak self, weak group] in
            guard let self, let group else { return }
            if state != .started { self.closeFromPage(tab, in: group) }
            else if self.isCurrent(group), group.state.selectedID == tab { self.selectTab(opener) }
        }
    }
}

/// 网页右上角的下载提示：开始和下完各亮几秒，下完那次点一下在访达里显示文件。
@MainActor
final class MacBrowserDownloadTip: NSButton {
    private var file: URL?
    private var hiding: Task<Void, Never>?

    init() {
        super.init(frame: .zero)
        isBordered = false
        wantsLayer = true
        layer?.backgroundColor = NSColor(srgbRed: 0.07, green: 0.10, blue: 0.16, alpha: 0.94).cgColor
        layer?.cornerRadius = 15
        target = self
        action = #selector(reveal)
        isHidden = true
        (cell as? NSButtonCell)?.lineBreakMode = .byTruncatingMiddle
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 30).isActive = true
    }

    required init?(coder: NSCoder) { fatalError() }

    override var intrinsicContentSize: NSSize {
        NSSize(width: super.intrinsicContentSize.width + 24, height: 30)
    }

    /// 放到 area 的右上角；parent 要盖得住网页画面。
    func attach(to parent: NSView, area: NSView) {
        parent.addSubview(self)
        NSLayoutConstraint.activate([
            topAnchor.constraint(equalTo: area.topAnchor, constant: 10),
            trailingAnchor.constraint(equalTo: area.trailingAnchor, constant: -10),
            widthAnchor.constraint(lessThanOrEqualTo: area.widthAnchor, constant: -20),
        ])
    }

    func show(_ target: URL, _ state: TowerDownloadState) {
        let name = target.lastPathComponent
        file = state == .finished ? target : nil
        let text = switch state {
        case .started: "正在下载 \(name)"
        case .finished: "已下载 \(name)，点击查看"
        default: "没有下载成功：\(name)"
        }
        attributedTitle = NSAttributedString(string: text, attributes: [
            .foregroundColor: NSColor.white, .font: NSFont.systemFont(ofSize: 12, weight: .medium)
        ])
        toolTip = file?.path
        setAccessibilityLabel(text)
        invalidateIntrinsicContentSize()
        isHidden = false
        hiding?.cancel()
        hiding = Task { [weak self] in
            guard (try? await Task.sleep(for: .seconds(6))) != nil else { return }
            self?.isHidden = true
        }
    }

    @objc private func reveal() {
        if let file { NSWorkspace.shared.activateFileViewerSelecting([file]) }
    }
}
#endif