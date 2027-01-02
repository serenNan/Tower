import AppKit
import WebKit

/// macOS 的 WKWebView 没有默认文件面板，两个容器共用系统选择器。
enum MacFilePicker {
    @discardableResult
    static func open(_ parameters: WKOpenPanelParameters, for webView: WKWebView,
                     hint: URL? = nil, completion: @escaping ([URL]?) -> Void) -> NSOpenPanel {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        if let hint {
            panel.directoryURL = hint.deletingLastPathComponent()
            panel.nameFieldStringValue = hint.lastPathComponent
            panel.message = "确认读取拖入的「\(hint.lastPathComponent)」，选择后不会自动发送。"
        }
        let selected: (NSApplication.ModalResponse) -> Void = { response in
            completion(response == .OK ? panel.urls : nil)
        }
        if let window = webView.window { panel.beginSheetModal(for: window, completionHandler: selected) }
        else { panel.begin(completionHandler: selected) }
        return panel
    }
}
