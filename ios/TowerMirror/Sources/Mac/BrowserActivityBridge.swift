#if TOWER_CHROMIUM
import Combine
import WebKit

struct BrowserActivity {
    let id = UUID()
    let pane: String
    let tab: UUID
    var host: String
    var message = "正在读取网页"
    var finished = false
    private(set) var userId = ""
    private(set) var replyId = ""
    private(set) var sendId = ""

    mutating func bindAnchor(user: String, reply: String, send: String) {
        guard !finished || !userId.isEmpty || !replyId.isEmpty || !sendId.isEmpty,
              !user.isEmpty || !reply.isEmpty || !send.isEmpty,
              Self.accepts(user, existing: userId), Self.accepts(reply, existing: replyId),
              send.isEmpty || ((12...80).contains(send.utf8.count) && (sendId.isEmpty || send == sendId)
                && send.range(of: "[^A-Za-z0-9_-]", options: .regularExpression) == nil) else { return }
        if userId.isEmpty { userId = user }
        if replyId.isEmpty { replyId = reply }
        if sendId.isEmpty { sendId = send }
    }

    private static func accepts(_ value: String, existing: String) -> Bool {
        value.isEmpty || (value.utf8.count <= 256 && (existing.isEmpty || existing == value)
            && value.rangeOfCharacter(from: .controlCharacters) == nil
            && !value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
    }
}

@MainActor
final class BrowserActivityBridge: NSObject, WKScriptMessageHandler {
    static let world = WKContentWorld.world(name: "TowerBrowserActivity")
    private static let handler = "towerActivity"
    private weak var controller: MacWebController?
    private var lockObservation: AnyCancellable?

    func install(in content: WKUserContentController) {
        content.addUserScript(WKUserScript(source: BrowserActivityScript.source, injectionTime: .atDocumentEnd,
                                           forMainFrameOnly: true, in: Self.world))
        content.add(self, contentWorld: Self.world, name: Self.handler)
    }

    func attach(_ controller: MacWebController) {
        self.controller = controller
        controller.browser.agentControl.activityChanged = { [weak self] in self?.sync() }
        lockObservation = controller.model.$locked.removeDuplicates().dropFirst().receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.sync() }
    }

    func sync() {
        guard let controller, let current = controller.webView.url, controller.trustedMirror(current) else { return }
        var payload: Any = NSNull()
        if !controller.model.locked, let pane = BrowserURL.pane(current),
           let data = controller.browser.agentControl.payload(for: pane) { payload = data }
        controller.webView.callAsyncJavaScript("""
            if (location.href === href && typeof globalThis.towerActivityUpdate === 'function') {
              globalThis.towerActivityUpdate(payload);
            }
            """, arguments: ["href": current.absoluteString, "payload": payload], in: nil,
            in: Self.world, completionHandler: nil)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let controller, message.webView === controller.webView, message.world == Self.world,
              message.name == Self.handler, message.frameInfo.isMainFrame,
              let source = message.frameInfo.request.url, controller.trustedMirror(source),
              let current = controller.webView.url, controller.trustedMirror(current),
              source.scheme == current.scheme, LinkPolicy.sameOrigin(source, current),
              !controller.model.locked, !controller.webView.isLoading,
              let pane = BrowserURL.pane(current), let body = message.body as? [String: String],
              body["pane"] == pane, let raw = body["id"], raw.utf8.count == 36, let id = UUID(uuidString: raw),
              let action = body["action"], body.count == (action == "anchor" ? 6 : 3) else { return }
        let control = controller.browser.agentControl
        guard let activity = control.activity(for: pane), activity.id == id else { return }
        switch action {
        case "anchor":
            guard let user = body["userId"], let reply = body["replyId"], let send = body["sendId"] else { return }
            control.bindAnchor(pane, id: id, user: user, reply: reply, send: send)
        case "view":
            control.visitActivity(pane, id: id) { [weak controller] in
                guard let controller, !controller.model.locked, !controller.webView.isLoading,
                      controller.webView.url == current, controller.trustedMirror(current) else { return }
                controller.browser.agentControl.reveal(pane, true)
            }
        case "stop" where !activity.finished, "dismiss" where activity.finished:
            control.endActivity(pane, id: id)
        case "allow", "deny":
            control.answer(pane, id: id, allow: action == "allow")
        default: return
        }
    }
}
#endif
