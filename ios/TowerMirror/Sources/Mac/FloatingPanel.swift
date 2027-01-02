import AppKit

/// 悬在别的软件上面的透明小窗，给语音小球用：跨桌面、全屏也在，不抢当前软件的焦点。
final class FloatingPanel: NSPanel {
    /// 平时不收键盘，点一下也不会把正在打字的软件挤掉；里面有字要改时才打开。
    var typing = false

    init(size: CGSize) {
        super.init(contentRect: NSRect(origin: .zero, size: size),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        level = .floating
        hidesOnDeactivate = false
        becomesKeyOnlyIfNeeded = true
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
    }

    override var canBecomeKey: Bool { typing }
}
