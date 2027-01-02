import AppKit
import ApplicationServices

/// 单次系统探测得到的底层障碍快照（AppKit 屏幕坐标）。
struct VoiceBallProbeResult: Equatable {
    var hasAccessibility: Bool
    var focusedInputRect: CGRect?
    var underBallControlRect: CGRect?
    var windowChromeRect: CGRect?
}

/// 探测悬浮小球底下的交互控件、输入焦点/光标与窗口顶部控制区。
/// 所有坐标统一转换为 AppKit 屏幕坐标（主屏左下为原点，Y 向上）。
enum VoiceBallObstructionProbe {
    static let editableRoles: Set<String> = [
        kAXTextFieldRole as String,
        kAXTextAreaRole as String,
        "AXSearchField",
        kAXComboBoxRole as String,
    ]

    static let interactiveRoles: Set<String> = [
        kAXButtonRole as String,
        "AXLink",
        kAXTextFieldRole as String,
        kAXTextAreaRole as String,
        "AXSearchField",
        kAXComboBoxRole as String,
        kAXPopUpButtonRole as String,
        kAXMenuButtonRole as String,
        kAXCheckBoxRole as String,
        kAXRadioButtonRole as String,
        kAXMenuItemRole as String,
        kAXMenuBarItemRole as String,
        "AXTabButton",
        kAXSliderRole as String,
        kAXIncrementorRole as String,
        kAXDisclosureTriangleRole as String,
        "AXSegmentedControl",
        kAXColorWellRole as String,
        "AXDateField",
        "AXSwitch",
    ]

    /// 将 AX / CGWindow 坐标（主屏左上角为原点，Y 向下）转为 AppKit 屏幕坐标（左下为原点，Y 向上）。
    static func appKitRect(fromAX rect: CGRect, primaryScreenHeight: CGFloat) -> CGRect {
        CGRect(x: rect.minX, y: primaryScreenHeight - rect.maxY, width: rect.width, height: rect.height)
    }

    /// 将 AppKit 屏幕点转为 AX 屏幕点（主屏左上角为原点，Y 向下）。
    static func axPoint(fromAppKit point: CGPoint, primaryScreenHeight: CGFloat) -> CGPoint {
        CGPoint(x: point.x, y: primaryScreenHeight - point.y)
    }

    /// 过滤过小噪点或整窗大容器，只把真正需要让路的控件框当成障碍。
    static func isReasonableControlSize(_ rect: CGRect) -> Bool {
        rect.width >= 8 && rect.height >= 8 && rect.width <= 520 && rect.height <= 160
    }

    static func probe(
        home: CGPoint,
        pointer: CGPoint,
        checkUnderBall: Bool,
        ownWindowTitle: String = "Tower Voice Ball"
    ) -> VoiceBallProbeResult {
        let trusted = AXIsProcessTrusted()
        guard let primaryHeight = NSScreen.screens.first?.frame.height, primaryHeight > 0 else {
            return VoiceBallProbeResult(hasAccessibility: trusted)
        }
        guard let frontApp = NSWorkspace.shared.frontmostApplication else {
            return VoiceBallProbeResult(hasAccessibility: trusted)
        }

        if trusted {
            let appElement = AXUIElementCreateApplication(frontApp.processIdentifier)
            let focusedRect = focusedInputRect(in: appElement, primaryHeight: primaryHeight)
            let controlRect = checkUnderBall
                ? underlyingControlRect(
                    in: appElement,
                    home: home,
                    pointer: pointer,
                    primaryHeight: primaryHeight,
                    ownWindowTitle: ownWindowTitle
                )
                : nil
            return VoiceBallProbeResult(
                hasAccessibility: true,
                focusedInputRect: focusedRect,
                underBallControlRect: controlRect,
                windowChromeRect: nil
            )
        }

        let chromeRect = checkUnderBall
            ? frontWindowChromeRect(pid: frontApp.processIdentifier, primaryHeight: primaryHeight)
            : nil
        return VoiceBallProbeResult(
            hasAccessibility: false,
            focusedInputRect: nil,
            underBallControlRect: nil,
            windowChromeRect: chromeRect
        )
    }

    static func asAXElement(_ ref: CFTypeRef?) -> AXUIElement? {
        guard let ref, CFGetTypeID(ref) == AXUIElementGetTypeID() else { return nil }
        return (ref as! AXUIElement)
    }

    private static func focusedInputRect(in app: AXUIElement, primaryHeight: CGFloat) -> CGRect? {
        var focusedValue: CFTypeRef?
        guard AXUIElementCopyAttributeValue(app, kAXFocusedUIElementAttribute as CFString, &focusedValue) == .success,
              let element = asAXElement(focusedValue) else { return nil }
        let role = stringAttribute(element, kAXRoleAttribute) ?? ""
        let isEditable = editableRoles.contains(role) || isEditableElement(element)
        guard isEditable else { return nil }

        // 优先取当前文本光标矩形：大段编辑区里只避开光标周围，不整屏触发
        if let caretAX = caretRect(of: element), caretAX.width >= 0, caretAX.height > 0 {
            let caret = appKitRect(fromAX: caretAX, primaryScreenHeight: primaryHeight)
            let paddedWidth = max(caret.width, 24)
            let paddedHeight = max(caret.height, 22)
            return CGRect(
                x: caret.midX - paddedWidth / 2,
                y: caret.midY - paddedHeight / 2,
                width: paddedWidth,
                height: paddedHeight
            )
        }

        // 取不到光标（例如某些网页输入框）时，退回使用小型输入框整体区域
        if let frameAX = elementFrame(element) {
            let frame = appKitRect(fromAX: frameAX, primaryScreenHeight: primaryHeight)
            if isReasonableControlSize(frame) { return frame }
        }
        return nil
    }

    private static func underlyingControlRect(
        in app: AXUIElement,
        home: CGPoint,
        pointer: CGPoint,
        primaryHeight: CGFloat,
        ownWindowTitle: String
    ) -> CGRect? {
        let mid = CGPoint(x: (home.x + pointer.x) / 2, y: (home.y + pointer.y) / 2)
        for sample in [home, mid] {
            let axPt = axPoint(fromAppKit: sample, primaryScreenHeight: primaryHeight)
            var hit: AXUIElement?
            guard AXUIElementCopyElementAtPosition(app, Float(axPt.x), Float(axPt.y), &hit) == .success,
                  let element = hit else { continue }
            if belongsToWindow(element, titled: ownWindowTitle) { continue }
            if let rect = findInteractiveAncestorFrame(from: element, primaryHeight: primaryHeight) {
                return rect
            }
        }
        return nil
    }

    /// 按钮或链接内的命中元素常是 AXStaticText / AXImage，向上爬最多 3 层找最近的可交互父控件。
    private static func findInteractiveAncestorFrame(from start: AXUIElement, primaryHeight: CGFloat) -> CGRect? {
        var current: AXUIElement? = start
        for _ in 0..<4 {
            guard let element = current else { break }
            if let role = stringAttribute(element, kAXRoleAttribute), interactiveRoles.contains(role),
               let frameAX = elementFrame(element) {
                let frame = appKitRect(fromAX: frameAX, primaryScreenHeight: primaryHeight)
                if isReasonableControlSize(frame) { return frame }
            }
            var parentValue: CFTypeRef?
            guard AXUIElementCopyAttributeValue(element, kAXParentAttribute as CFString, &parentValue) == .success,
                  let parent = asAXElement(parentValue) else { break }
            current = parent
        }
        return nil
    }

    private static func belongsToWindow(_ element: AXUIElement, titled title: String) -> Bool {
        var winValue: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, kAXWindowAttribute as CFString, &winValue) == .success,
              let win = asAXElement(winValue) else { return false }
        return stringAttribute(win, kAXTitleAttribute) == title
    }

    private static func isEditableElement(_ element: AXUIElement) -> Bool {
        var settable = DarwinBoolean(false)
        if AXUIElementIsAttributeSettable(element, kAXValueAttribute as CFString, &settable) == .success,
           settable.boolValue {
            var rangeValue: CFTypeRef?
            return AXUIElementCopyAttributeValue(element, kAXSelectedTextRangeAttribute as CFString, &rangeValue) == .success
        }
        return false
    }

    private static func caretRect(of element: AXUIElement) -> CGRect? {
        var rangeValue: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, kAXSelectedTextRangeAttribute as CFString, &rangeValue) == .success,
              let range = rangeValue else { return nil }
        var boundsValue: CFTypeRef?
        guard AXUIElementCopyParameterizedAttributeValue(
            element,
            kAXBoundsForRangeParameterizedAttribute as CFString,
            range,
            &boundsValue
        ) == .success, let bounds = boundsValue, CFGetTypeID(bounds) == AXValueGetTypeID() else { return nil }
        var rect = CGRect.zero
        return AXValueGetValue(bounds as! AXValue, .cgRect, &rect) ? rect : nil
    }

    private static func elementFrame(_ element: AXUIElement) -> CGRect? {
        var posValue: CFTypeRef?
        var sizeValue: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, kAXPositionAttribute as CFString, &posValue) == .success,
              AXUIElementCopyAttributeValue(element, kAXSizeAttribute as CFString, &sizeValue) == .success,
              let pos = posValue, let size = sizeValue,
              CFGetTypeID(pos) == AXValueGetTypeID(), CFGetTypeID(size) == AXValueGetTypeID() else { return nil }
        var point = CGPoint.zero
        var cgSize = CGSize.zero
        guard AXValueGetValue(pos as! AXValue, .cgPoint, &point),
              AXValueGetValue(size as! AXValue, .cgSize, &cgSize) else { return nil }
        return CGRect(origin: point, size: cgSize)
    }

    private static func stringAttribute(_ element: AXUIElement, _ attribute: String) -> String? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success else { return nil }
        return value as? String
    }

    /// 无辅助功能权限时的降级：取前台应用最前窗口的顶部 36pt 标题栏按钮区。
    private static func frontWindowChromeRect(pid: pid_t, primaryHeight: CGFloat) -> CGRect? {
        guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        for info in list {
            guard let ownerPID = info[kCGWindowOwnerPID as String] as? pid_t, ownerPID == pid,
                  let layer = info[kCGWindowLayer as String] as? Int, layer == 0,
                  let dict = info[kCGWindowBounds as String] as? NSDictionary,
                  let bounds = CGRect(dictionaryRepresentation: dict),
                  bounds.width >= 120, bounds.height >= 80 else { continue }
            let chromeAX = CGRect(x: bounds.minX, y: bounds.minY, width: bounds.width, height: min(36, bounds.height))
            return appKitRect(fromAX: chromeAX, primaryScreenHeight: primaryHeight)
        }
        return nil
    }
}
