import SwiftUI

/// 每个主窗口持有自己的动作，菜单始终作用于当前窗口。
final class MacWebActions: ObservableObject {
    weak var controller: MacWebController?

    func openPalette() {
        guard let webView = controller?.webView else { return }
        webView.window?.makeFirstResponder(webView)
        webView.evaluateJavaScript("window.tnPalette&&window.tnPalette()", completionHandler: nil)
    }
}

struct MacCommands: Commands {
    @ObservedObject var model: AppModel
    @ObservedObject private var importConsent = MacDropImportConsentState.shared
    @FocusedObject private var actions: MacWebActions?
    @AppStorage(Settings.menuBarEnabledKey) private var menuBarEnabled = true
    @AppStorage(DesktopVoiceBall.enabledKey) private var ballEnabled = true
    @AppStorage(DesktopVoiceBall.dodgeEnabledKey) private var ballDodgeEnabled = false
    @AppStorage(DesktopVoiceBall.musicRhythmKey) private var ballMusicRhythmEnabled = true

    private var enabled: Bool { actions != nil && model.state == .online && !model.locked }

    private func shortcut(_ id: String, _ fallback: String) -> KeyboardShortcut? {
        guard !model.recordingShortcut, let binding = (model.shortcutKeys[id] ?? [fallback]).first else { return nil }
        let parts = binding.split(separator: "+")
        guard parts.count == 2 else { return nil }
        let special: [String: KeyEquivalent] = ["ArrowUp": .upArrow, "ArrowDown": .downArrow,
            "ArrowLeft": .leftArrow, "ArrowRight": .rightArrow, "Tab": .tab, "Enter": .return]
        let key = String(parts[1])
        guard let equivalent = special[key] ?? (key.count == 1 ? key.first.map { KeyEquivalent($0) } : nil) else { return nil }
        var flags: EventModifiers = []
        if parts[0].contains("C") { flags.insert(.control) }
        if parts[0].contains("A") { flags.insert(.option) }
        if parts[0].contains("M") { flags.insert(.command) }
        if parts[0].contains("S") { flags.insert(.shift) }
        return KeyboardShortcut(equivalent, modifiers: flags)
    }

    var body: some Commands {
        CommandGroup(replacing: .printItem) {
            Button("搜索会话") { actions?.openPalette() }
                .keyboardShortcut(shortcut("palette", "M+p"))
                .disabled(!enabled)
        }
        CommandGroup(after: .appSettings) {
            Toggle("显示顶部菜单栏图标", isOn: Binding(get: { menuBarEnabled }, set: { Settings.setMenuBarEnabled($0) }))
                .disabled(Settings.runtimeBase != nil)
            Toggle("悬浮语音小球", isOn: Binding(get: { ballEnabled }, set: { DesktopVoiceBall.shared.setEnabled($0) }))
            Toggle("语音小球音乐律动", isOn: Binding(get: { ballMusicRhythmEnabled }, set: { DesktopVoiceBall.shared.setMusicRhythmEnabled($0) }))
                .disabled(!ballEnabled)
            Toggle("语音小球智能避让", isOn: Binding(get: { ballDodgeEnabled }, set: { DesktopVoiceBall.shared.setSmartDodgeEnabled($0) }))
                .disabled(!ballEnabled)
        }
        CommandMenu("看板") {
            Button("刷新") { actions?.controller?.browserNavigate(.reload) }
                .keyboardShortcut(shortcut("reload", "M+r"))
                .disabled(!enabled)
            Button("返回") { actions?.controller?.browserNavigate(.back) }
                .keyboardShortcut(shortcut("back", "M+["))
                .disabled(!enabled)
            Button("前进") { actions?.controller?.browserNavigate(.forward) }
                .keyboardShortcut(shortcut("fwd", "M+]"))
                .disabled(!enabled)
            Divider()
            Button("开关浏览器") { actions?.controller?.toggleBrowser() }
                .keyboardShortcut(shortcut("browser", "MS+b"))
                .disabled(!enabled)
        }
        // 选择导入目录：用户可指定任意实际目录（含 HOME 与 /），能否授权由 OS 决定。
        // 菜单不依赖窗口联网态：授权是应用级设置，离线也应可改。
        CommandMenu("微信拖入导入") {
            Button("选择导入目录…") { importConsent.chooseDirectory() }
            if importConsent.enabled {
                Button("停止导入并删除授权记录") { importConsent.revoke() }
            }
            if importConsent.refreshHint {
                Divider()
                Button("已改范围，需刷新页面使能力标记生效") { importConsent.acknowledgeRefreshHint() }
            }
        }
#if TOWER_DROP_IMPORT
        // 仅试验构建：把已批准的 probe 授权当作显式同意来源（不自动在任何安装上迁移）。
        if !importConsent.enabled {
            CommandMenu("微信拖入导入（试验）") {
                Button("启用已验证目录") { importConsent.enableFromProbe() }
                    .disabled(!enabled)
            }
        }
#endif
#if TOWER_DROP_DIR_PROBE
        // 验证菜单只在已连上、未锁定的窗口可用，且按钮按是否有有效捕获禁用。
        CommandMenu("拖入目录验证") {
            let fresh = MacDropDirectoryProbe.shared.hasFreshTarget
            Button("授权验证最近拖入文件…") { MacDropDirectoryProbe.shared.authorize() }
                .disabled(!enabled || !fresh)
            Button("重测最近拖入文件") { MacDropDirectoryProbe.shared.replay() }
                .disabled(!enabled || !fresh)
            Divider()
            Button("撤销验证授权") { MacDropDirectoryProbe.shared.revoke() }
        }
#endif
    }
}
