import AppKit
import WebKit

/// 主镜像专用桥。URL 只在原生短暂作选择器定位，不交给网页。
@MainActor
final class MacFileDropAccessRecovery: NSObject, WKScriptMessageHandler {
    struct PickerHint { let id: String; let url: URL }
    struct OrdinaryPicker { let id: UUID; let document: URL? }
    weak var webView: WKWebView?
    var servers: () -> [URL] = { [] }
    /// 原生捕获上下文的只读快照（导入侧只读它，不消费一次性令牌）。
    var contextSnapshot: MacDropAccessContext { context }
    /// 导入桥：同一名 `towerFileAccess` 下按 `op` 分流，不新增 handler 名。
    lazy var dropImport = MacDropImportBridge(snapshot: { [weak self] in self?.context.snapshot() ?? MacDropAccessContext.Snapshot(document: nil, urls: [], capturedAt: 0) })
    private var context = MacDropAccessContext()
    private var pickers = MacDropPickerState()
    var ordinaryPanelPresent: Bool { pickers.ordinaryPanelPresent }
    private weak var panel: NSOpenPanel?
    private var expiry: DispatchWorkItem?

    func capture(_ pasteboard: NSPasteboard, document: URL?) {
        invalidate()
        let urls = pasteboard.readObjects(forClasses: [NSURL.self],
                                          options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        context.capture(urls, document: document, now: ProcessInfo.processInfo.systemUptime)
        expireAfterDelay()
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        // 导入请求走同一个 handler，按 op 分流；互不影响彼此状态。
        if MacDropImportBridge.owns(message.body) {
            dropImport.handle(message)
            return
        }
        guard let view = webView, message.webView === view,
              trusted(message.frameInfo, in: view), let body = message.body as? [String: Any],
              let id = MacDropAccessContext.validID(body["id"]) else { return }
        if body["op"] as? String == "cancel" {
            if Set(body.keys) == ["op", "id"], context.pendingID == id,
               context.document == view.url { invalidate() }
            return
        }
        guard context.request(body, current: view.url,
                                           now: ProcessInfo.processInfo.systemUptime, trusted: true,
                                           pickerAvailable: pickers.canRecover(attachedSheet: view.window?.attachedSheet != nil)) != nil else {
            callback(open: false, id: id)
            return
        }
        expireAfterDelay()
        guard let script = MacDropAccessContext.script(open: true, id: id) else { return invalidate() }
        // 公开 evaluateJavaScript 保留系统 file input 的手势激活路径。
        view.evaluateJavaScript(script) { [weak self, weak view] value, error in
            guard let self, self.webView === view, self.context.pendingID == id else { return }
            if error != nil || value as? Bool != true { self.invalidate() }
        }
    }

    func pickerHint(for view: WKWebView, frame: WKFrameInfo) -> PickerHint? {
        guard view === webView, trusted(frame, in: view), let id = context.pendingID,
              let url = context.takePickerURL(current: view.url,
                    available: pickers.canRecover(attachedSheet: view.window?.attachedSheet != nil)) else { return nil }
        return PickerHint(id: id, url: url)
    }

    func ordinaryPickerWillBegin(for view: WKWebView) -> OrdinaryPicker? {
        guard view === webView else { return nil }
        let ticket = OrdinaryPicker(id: UUID(), document: view.url)
        pickers.begin(ticket.id)
        // 仅取消尚未打开的恢复；不关闭用户正在确认的普通/恢复选择器。
        if panel == nil { invalidate() }
        return ticket
    }

    func ordinaryPickerFinished(_ ticket: OrdinaryPicker) {
        guard pickers.finish(ticket.id), !pickers.ordinaryPanelPresent,
              ticket.document == webView?.url else { return }
        webView?.evaluateJavaScript("typeof window.towerDropAccessPickerDone==='function' && window.towerDropAccessPickerDone()",
                                   completionHandler: nil)
    }

    func track(_ panel: NSOpenPanel, id: String) {
        guard context.pendingID == id else { return }
        self.panel = panel
        expiry?.cancel()
        expiry = nil // 用户正在系统窗口确认时，不强行超时关闭。
    }

    func pickerFinished(_ id: String, selected: Bool) {
        guard context.finish(id) else { return }
        panel = nil
        expiry?.cancel()
        expiry = nil
        if !selected { callback(open: false, id: id) }
    }

    func documentChanged(to document: URL?) {
        if context.document != document { invalidate() }
    }

    func invalidate() {
        expiry?.cancel()
        expiry = nil
        let oldID = context.invalidate()
        let oldPanel = panel
        panel = nil
        oldPanel?.cancel(nil)
        if let oldID { callback(open: false, id: oldID) }
    }

    private func trusted(_ frame: WKFrameInfo, in view: WKWebView) -> Bool {
        CopyMessage.allows(isMainFrame: frame.isMainFrame, source: frame.request.url,
                           current: view.url, servers: servers())
    }

    private func callback(open: Bool, id: String) {
        guard let script = MacDropAccessContext.script(open: open, id: id) else { return }
        webView?.evaluateJavaScript(script, completionHandler: nil)
    }

    private func expireAfterDelay() {
        expiry?.cancel()
        let work = DispatchWorkItem { [weak self] in self?.invalidate() }
        expiry = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 30, execute: work)
    }

    deinit { expiry?.cancel() }
}
