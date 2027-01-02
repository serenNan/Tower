import AppKit
import Combine
import SwiftUI

/// 原生菜单栏状态项控制器：左键弹待拍浮层，右键（或 Control+左键）弹快捷菜单支持直接隐藏。
@MainActor
final class MacMenuBarController: NSObject {
    static let shared = MacMenuBarController()

    private var statusItem: NSStatusItem?
    private var popover: NSPopover?
    private weak var store: MacMenuBarStore?
    private weak var model: AppModel?
    private var cancellables: Set<AnyCancellable> = []
    private var defaultsObserver: NSObjectProtocol?
    private var appliedVisible: Bool?
    private var started = false

    func start(store: MacMenuBarStore, model: AppModel) {
        guard !started else { return }
        started = true
        self.store = store
        self.model = model

        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = item.button {
            button.imagePosition = .imageLeading
            button.sendAction(on: [.leftMouseUp, .rightMouseUp])
            button.target = self
            button.action = #selector(handleClick(_:))
        }
        statusItem = item

        store.$snapshot.combineLatest(store.$isOnline)
            .receive(on: RunLoop.main)
            .sink { [weak self] _, _ in self?.updateButton() }
            .store(in: &cancellables)

        observeDefaults()
        updateButton()
        syncVisibility()
    }

    func observeDefaults() {
        guard defaultsObserver == nil else { return }
        // 不能用 queue: .main：后台写偏好时会同步等主线程，而主线程可能正等这次写入（清理标签），两边死锁。
        defaultsObserver = NotificationCenter.default.addObserver(
            forName: UserDefaults.didChangeNotification, object: nil, queue: nil
        ) { [weak self] _ in
            Task { @MainActor in self?.syncVisibility() }
        }
    }

    static func isContextClick(eventType: NSEvent.EventType?, modifierFlags: NSEvent.ModifierFlags) -> Bool {
        if eventType == .rightMouseUp || eventType == .rightMouseDown { return true }
        return eventType == .leftMouseUp && modifierFlags.contains(.control)
    }

    static func buildContextMenu(
        isolated: Bool = Settings.runtimeBase != nil,
        onHide: @escaping () -> Void,
        onRefresh: @escaping () -> Void,
        onOpenMain: @escaping () -> Void,
        onToggleBall: @escaping () -> Void = {},
        onQuit: @escaping () -> Void
    ) -> NSMenu {
        let menu = NSMenu()
        menu.autoenablesItems = false
        let hide = makeItem("隐藏顶部菜单栏图标", enabled: !isolated, action: onHide)
        menu.addItem(hide)
        menu.addItem(.separator())
        menu.addItem(makeItem("刷新状态", action: onRefresh))
        menu.addItem(makeItem("打开 Tower", action: onOpenMain))
        menu.addItem(makeItem("语音小球显隐", action: onToggleBall))
        menu.addItem(.separator())
        menu.addItem(makeItem("退出 Tower", action: onQuit))
        return menu
    }

    private static func makeItem(_ title: String, enabled: Bool = true, action: @escaping () -> Void) -> NSMenuItem {
        let box = MenuActionBox(action)
        let item = NSMenuItem(title: title, action: #selector(MenuActionBox.invoke), keyEquivalent: "")
        item.target = box
        item.representedObject = box
        item.isEnabled = enabled
        return item
    }

    /// 幂等应用显隐：先落 appliedVisible（写完即释放独占访问）再改 NSStatusItem.isVisible，
    /// 防止 AppKit 内部写 autosave 键同步发 UserDefaults.didChangeNotification 触发重入死循环或独占冲突。
    @discardableResult
    func applyVisibility(desired: Bool, apply: (Bool) -> Void) -> Bool {
        guard appliedVisible != desired else { return false }
        appliedVisible = desired
        apply(desired)
        return true
    }

    private func syncVisibility() {
        let visible = Settings.menuBarEnabled()
        applyVisibility(desired: visible) { next in
            statusItem?.isVisible = next
            if !next { popover?.performClose(nil) }
        }
    }

    private func updateButton() {
        guard let button = statusItem?.button, let store else { return }
        button.image = MacMenuBarLabel.statusIcon(online: store.isOnline, hasWaiting: store.hasWaitingDot)
        if let num = store.barNumber {
            let attrs: [NSAttributedString.Key: Any] = [
                .font: NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .medium),
            ]
            button.attributedTitle = NSAttributedString(string: " \(num)", attributes: attrs)
        } else {
            button.title = ""
        }
    }

    @objc private func handleClick(_ sender: NSStatusBarButton) {
        let event = NSApp.currentEvent
        if Self.isContextClick(eventType: event?.type, modifierFlags: event?.modifierFlags ?? []) {
            showContextMenu(from: sender)
        } else {
            togglePopover(from: sender)
        }
    }

    private func togglePopover(from button: NSStatusBarButton) {
        if let pop = popover, pop.isShown {
            pop.performClose(nil)
            return
        }
        guard let store, let model else { return }
        let pop = NSPopover()
        pop.behavior = .transient
        pop.animates = true
        pop.contentViewController = NSHostingController(
            rootView: MacMenuBarPopover(store: store, model: model) { [weak pop] in
                pop?.performClose(nil)
            }
        )
        popover = pop
        pop.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        pop.contentViewController?.view.window?.makeKey()
        let base = model.serverURL ?? MacMenuBarStore.defaultLocalURL
        let token = model.settings.tunnelToken
        Task { await store.refresh(base: base, token: token) }
    }

    private func showContextMenu(from button: NSStatusBarButton) {
        popover?.performClose(nil)
        guard let statusItem else { return }
        let menu = Self.buildContextMenu(
            onHide: {
                DispatchQueue.main.async { Settings.setMenuBarEnabled(false) }
            },
            onRefresh: { [weak self] in
                guard let self, let store = self.store, let model = self.model else { return }
                let base = model.serverURL ?? MacMenuBarStore.defaultLocalURL
                let token = model.settings.tunnelToken
                Task { await store.refresh(base: base, token: token) }
            },
            onOpenMain: {
                MacReminderDelegate.mainWindowOpener?()
                NSApplication.shared.activate(ignoringOtherApps: true)
            },
            onToggleBall: { DesktopVoiceBall.shared.toggle() },
            onQuit: { NSApplication.shared.terminate(nil) }
        )
        statusItem.menu = menu
        button.performClick(nil)
        statusItem.menu = nil
    }
}

private final class MenuActionBox: NSObject {
    private let handler: () -> Void
    init(_ handler: @escaping () -> Void) { self.handler = handler }
    @objc func invoke() { handler() }
}

/// 右上角极简菜单栏图标：仅显示塔台图标 + 在跑数字（无汉字）；有待拍时附小圆点。
struct MacMenuBarLabel: View {
    @ObservedObject var store: MacMenuBarStore

    var body: some View {
        HStack(spacing: 3) {
            Image(nsImage: Self.statusIcon(online: store.isOnline, hasWaiting: store.hasWaitingDot))
            if let num = store.barNumber {
                Text(num)
                    .font(.system(size: 12, weight: .medium).monospacedDigit())
            }
        }
    }

    /// 组合 SF Symbol 与右上角待拍橙点；无橙点时保持系统模板色，有橙点时按菜单栏深浅色绘主体 + 橙点。
    static func statusIcon(online: Bool, hasWaiting: Bool) -> NSImage {
        let symbolName = online ? "antenna.radiowaves.left.and.right" : "antenna.radiowaves.left.and.right.slash"
        let cfg = NSImage.SymbolConfiguration(pointSize: 13.5, weight: .medium)
        let base = NSImage(systemSymbolName: symbolName, accessibilityDescription: "Tower")?
            .withSymbolConfiguration(cfg) ?? NSImage(size: NSSize(width: 16, height: 16))
        guard hasWaiting else {
            base.isTemplate = true
            return base
        }
        let size = NSSize(width: 19, height: 16)
        let img = NSImage(size: size, flipped: false) { rect in
            let iconSize = base.size
            let drawRect = NSRect(
                x: 0,
                y: (rect.height - iconSize.height) / 2,
                width: iconSize.width,
                height: iconSize.height
            )
            // 随系统菜单栏外观取前景色，确保浅色/深色菜单栏都清晰。
            let fg = NSColor.labelColor
            if let tinted = base.copy() as? NSImage {
                tinted.lockFocus()
                fg.set()
                NSRect(origin: .zero, size: tinted.size).fill(using: .sourceAtop)
                tinted.unlockFocus()
                tinted.draw(in: drawRect, from: .zero, operation: .sourceOver, fraction: 1)
            }
            NSColor.systemOrange.setFill()
            NSBezierPath(ovalIn: NSRect(x: size.width - 5.5, y: size.height - 6, width: 5, height: 5)).fill()
            return true
        }
        img.isTemplate = false
        return img
    }
}

/// 点开后的毛玻璃浮层（`.menuBarExtraStyle(.window)`），版式对齐网页版「待你指示」浮层：
/// 顶栏「待你指示」+ 全部/工作/个人三胶囊，下面按 急/普通/稍后 分组，每行「紧急图标 · 标题/摘要 · 等待时长」。
/// 不写任何操作说明行；点行即走 `MacReminderDelegate.route(path:)` 切会话并收起。
struct MacMenuBarPopover: View {
    @ObservedObject var store: MacMenuBarStore
    @ObservedObject var model: AppModel
    var onDismiss: (() -> Void)? = nil
    @Environment(\.dismiss) private var dismiss
    @State private var hub: MenuBarHubFilter = .all

    private func closePopover() {
        if let onDismiss { onDismiss() } else { dismiss() }
    }

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider().opacity(0.5)
            if store.isOnline, let snap = store.snapshot {
                list(snap)
            } else {
                offlinePlaceholder
            }
            Divider().opacity(0.5)
            footer
        }
        .frame(width: 348)
        .background(.ultraThinMaterial)
    }

    private var header: some View {
        HStack(spacing: 8) {
            Text("待你指示")
                .font(.system(size: 13, weight: .semibold))
            Spacer(minLength: 6)
            ForEach(MenuBarHubFilter.allCases, id: \.self) { item in
                hubPill(item)
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
    }

    private func hubPill(_ item: MenuBarHubFilter) -> some View {
        let selected = hub == item
        let count = store.snapshot.map { item.count($0.counts) } ?? 0
        return Button {
            hub = item
        } label: {
            Text("\(item.label) \(count)")
                .font(.system(size: 11.5, weight: selected ? .semibold : .regular).monospacedDigit())
                .foregroundStyle(selected ? Color.primary : Color.secondary)
                .padding(.horizontal, 9)
                .padding(.vertical, 3.5)
                .background(
                    Capsule().fill(selected ? Color.primary.opacity(0.16) : Color.primary.opacity(0.06))
                )
                .overlay(
                    Capsule().strokeBorder(selected ? Color.primary.opacity(0.22) : .clear, lineWidth: 1)
                )
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .help(item.label)
    }

    @ViewBuilder
    private func list(_ snap: MenuBarSnapshot) -> some View {
        let groups = snap.groups(hub)
        if groups.isEmpty {
            Text(emptyText(snap))
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 26)
        } else {
            ScrollView {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(groups, id: \.urgency) { group in
                        sectionHeader(group)
                        ForEach(group.items, id: \.identity) { row in
                            MenuBarWaitRow(item: row) {
                                jump(to: row.routePath)
                            }
                        }
                    }
                }
                .padding(.horizontal, 6)
                .padding(.vertical, 6)
            }
            .frame(height: listHeight(groups))
        }
    }

    private func sectionHeader(_ group: MenuBarSnapshot.Group) -> some View {
        HStack(spacing: 5) {
            Text(group.urgency.label)
                .font(.system(size: 11.5, weight: .semibold))
                .foregroundStyle(group.urgency == .urgent ? Color.red : Color.secondary)
            Text("\(group.items.count)")
                .font(.system(size: 11.5, weight: .semibold).monospacedDigit())
                .foregroundStyle(.secondary)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 8)
        .padding(.top, 6)
        .padding(.bottom, 3)
    }

    /// 行高约 44pt + 组标题 22pt，最多放到 400pt 再滚。
    private func listHeight(_ groups: [MenuBarSnapshot.Group]) -> CGFloat {
        let rows = groups.reduce(0) { $0 + $1.items.count }
        let raw = CGFloat(rows) * 44 + CGFloat(groups.count) * 24 + 12
        return min(max(raw, 52), 400)
    }

    private func emptyText(_ snap: MenuBarSnapshot) -> String {
        if !snap.structured { return "服务端版本较旧，重启 Tower 后这里会显示待拍列表" }
        return hub == .all ? "当前没有待你指示的会话" : "该分类下暂无待你指示的会话"
    }

    private var offlinePlaceholder: some View {
        VStack(spacing: 6) {
            Image(systemName: "bolt.slash")
                .font(.system(size: 18))
                .foregroundStyle(.secondary)
            Text("Tower 服务未连接（8792）")
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 28)
    }

    private var footer: some View {
        HStack(spacing: 10) {
            footerButton("打开 Tower") { openMainWindow() }
            footerButton("刷新") {
                let base = model.serverURL ?? MacMenuBarStore.defaultLocalURL
                let token = model.settings.tunnelToken
                Task { await store.refresh(base: base, token: token) }
            }
            Spacer(minLength: 0)
            footerButton("隐藏") { Settings.setMenuBarEnabled(false); closePopover() }
                .help("隐藏顶部菜单栏图标，可在设置页或 Tower 菜单里重新打开")
            footerButton("退出") { NSApplication.shared.terminate(nil) }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
    }

    private func footerButton(_ title: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.system(size: 11.5))
                .foregroundStyle(.secondary)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private func openMainWindow() {
        MacReminderDelegate.mainWindowOpener?()
        NSApplication.shared.activate(ignoringOtherApps: true)
        closePopover()
    }

    private func jump(to path: String) {
        MacReminderDelegate.route(path: path)
        closePopover()
    }
}

/// 一行待拍：左侧紧急图标、中间标题 + 一行灰色摘要、右侧等待时长。
private struct MenuBarWaitRow: View {
    let item: MenuBarWaitItem
    let onTap: () -> Void
    @State private var hovered = false

    private var iconName: String {
        switch item.urgency {
        case .urgent: return "flame.fill"
        case .normal: return "circle.fill"
        case .later: return "clock"
        }
    }

    private var iconColor: Color {
        switch item.urgency {
        case .urgent: return .red
        case .normal: return Color.secondary.opacity(0.7)
        case .later: return Color.secondary.opacity(0.55)
        }
    }

    private var iconSize: CGFloat {
        switch item.urgency {
        case .urgent: return 13
        case .normal: return 8
        case .later: return 12
        }
    }

    var body: some View {
        Button(action: onTap) {
            HStack(spacing: 9) {
                Image(systemName: iconName)
                    .font(.system(size: iconSize, weight: .medium))
                    .foregroundStyle(iconColor)
                    .frame(width: 16, height: 16)
                VStack(alignment: .leading, spacing: 2) {
                    Text(item.displayTitle)
                        .font(.system(size: 12.5))
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                        .truncationMode(.tail)
                    if !item.summary.isEmpty {
                        Text(item.summary)
                            .font(.system(size: 11))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .truncationMode(.tail)
                    }
                }
                Spacer(minLength: 6)
                Text(item.age)
                    .font(.system(size: 11).monospacedDigit())
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(hovered ? Color.primary.opacity(0.09) : .clear)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { hovered = $0 }
    }
}
