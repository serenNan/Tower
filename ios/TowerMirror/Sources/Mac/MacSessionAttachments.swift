import AppKit
import AVFoundation
import WebKit

enum MacAttachmentAction {
    case finder, audio, share

    init(file: URL, share: Bool) {
        if share { self = .share }
        else if ["aac", "aif", "aiff", "caf", "flac", "m4a", "mp3", "ogg", "oga", "opus", "wav"].contains(file.pathExtension.lowercased()) {
            self = .audio
        } else { self = .finder }
    }

    @MainActor
    func show(_ file: URL, in view: NSView) async {
        switch self {
        case .finder:
            NSWorkspace.shared.activateFileViewerSelecting([file])
        case .audio:
            guard (try? await AVURLAsset(url: file).load(.isPlayable)) == true else {
                NSWorkspace.shared.activateFileViewerSelecting([file])
                return
            }
            // Explicit system player, including when the extension has another default handler.
            let player = URL(fileURLWithPath: "/System/Applications/QuickTime Player.app")
            do {
                _ = try await NSWorkspace.shared.open([file], withApplicationAt: player, configuration: .init())
            } catch {
                NSWorkspace.shared.activateFileViewerSelecting([file])
            }
        case .share:
            let picker = NSSharingServicePicker(items: [file])
            let anchor = NSRect(x: view.bounds.midX, y: view.bounds.midY, width: 1, height: 1)
            picker.show(relativeTo: anchor, of: view, preferredEdge: .minY)
        }
    }
}

@MainActor
final class MacSessionAttachments: NSObject, WKScriptMessageHandler {
    static let world = WKContentWorld.world(name: "TowerSessionAttachments")
    static let handler = "towerAttachment"
    // The page cannot call this world's handler, replace Event accessors, or forge isTrusted.
    static let script = """
        if (!globalThis.attachmentClicksInstalled) {
          globalThis.attachmentClicksInstalled = true;
          window.addEventListener('click', e => {
            if (!e.isTrusted || e.defaultPrevented || e.button !== 0) return;
            const a = e.target.closest?.('.session-file a.sf-file, .session-file a.sf-share');
            if (!a || a.matches('.shot') || a.target && a.target !== '_self') return;
            const u = new URL(a.href);
            if (u.origin !== location.origin || !u.pathname.startsWith('/session-file/')) return;
            e.preventDefault();
            webkit.messageHandlers.towerAttachment.postMessage(u.href);
          });
        }
        """
    /// 用户脚本形式：`forMainFrameOnly: false` 才会在 `/steward` 嵌的同源会话子帧里也装上监听。
    static var userScript: WKUserScript {
        WKUserScript(source: script, injectionTime: .atDocumentEnd, forMainFrameOnly: false,
                     in: world)
    }
    weak var controller: MacWebController?
    var fetch: (URL, String) async throws -> URL = MacSessionAttachments.download

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let controller, message.webView === controller.webView, message.world == Self.world,
              let href = message.body as? String, let url = URL(string: href),
              Self.allows(url, main: message.frameInfo.isMainFrame, source: message.frameInfo.request.url,
                          current: controller.webView.url, servers: controller.servers) else { return }
        open(url, token: controller.model.settings.tunnelToken, web: controller.webView)
    }

    var present: (URL, MacAttachmentAction, NSView) async throws -> Void = { file, action, view in
        await action.show(file, in: view)
    }
    private var task: Task<Void, Never>?

    static func allows(_ url: URL, main: Bool, source: URL?, current: URL?, servers: [URL]) -> Bool {
        guard let current, SessionFileTrust.allows(main: main, source: source, current: current, servers: servers),
              url.scheme == current.scheme, LinkPolicy.sameOrigin(url, current),
              url.user == nil, url.password == nil, url.fragment == nil,
              url.query == nil || url.query == "share=1" else { return false }
        let parts = url.path(percentEncoded: true).components(separatedBy: "/")
        guard parts.count >= 5, parts[0].isEmpty, parts[1] == "session-file",
              parts[2].utf8.count == 64, parts[2].utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
        else { return false }
        return parts.dropFirst(3).allSatisfy { safeName($0.removingPercentEncoding) != nil }
    }

    nonisolated private static func safeName(_ name: String?) -> String? {
        guard let name, !name.isEmpty, !name.hasPrefix("."), !name.contains("/"), !name.contains("\\"),
              name.rangeOfCharacter(from: .controlCharacters) == nil else { return nil }
        return name
    }

    nonisolated static func filename(_ response: URLResponse, for url: URL) -> String? {
        let prefix = "attachment; filename*=UTF-8''"
        guard let http = response as? HTTPURLResponse, http.url == url, http.statusCode == 200,
              http.mimeType == "application/octet-stream",
              let header = http.value(forHTTPHeaderField: "Content-Disposition"), header.hasPrefix(prefix)
        else { return nil }
        return safeName(String(header.dropFirst(prefix.count)).removingPercentEncoding)
    }

    nonisolated static func download(_ url: URL, token: String) async throws -> URL {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        let session = URLSession(configuration: config, delegate: NoAttachmentRedirect(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        var request = URLRequest(url: url)
        if url.scheme == "https", let cookie = PublicTunnel.cookie(token: token, for: url) {
            request.allHTTPHeaderFields = HTTPCookie.requestHeaderFields(with: [cookie])
        }
        let (tmp, response) = try await session.download(for: request)
        guard let name = filename(response, for: url) else { throw URLError(.badServerResponse) }
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        do {
            let file = dir.appendingPathComponent(name, isDirectory: false)
            try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: tmp.path)
            try fm.moveItem(at: tmp, to: file)
            return file
        } catch {
            try? fm.removeItem(at: dir)
            throw error
        }
    }

    private func open(_ url: URL, token: String, web: WKWebView) {
        task?.cancel()
        let document = web.url
        let indicator = NSProgressIndicator()
        indicator.style = .spinning
        indicator.setAccessibilityLabel("正在下载附件")
        indicator.sizeToFit()
        indicator.frame.origin = NSPoint(x: web.bounds.midX - indicator.frame.width / 2,
                                         y: web.bounds.midY - indicator.frame.height / 2)
        web.addSubview(indicator)
        indicator.startAnimation(nil)
        task = Task { [weak web] in
            defer { indicator.removeFromSuperview() }
            do {
                let file = try await fetch(url, token)
                guard !Task.isCancelled, let web, web.url == document else {
                    try? FileManager.default.removeItem(at: file.deletingLastPathComponent())
                    return
                }
                try await present(file, MacAttachmentAction(file: file, share: url.query == "share=1"), web)
            } catch {
                guard !Task.isCancelled, let web, web.url == document, let window = web.window else { return }
                let alert = NSAlert()
                alert.messageText = "附件下载失败"
                alert.informativeText = "请检查 Tower 连接并确认原文件仍在，再点附件重试。"
                alert.beginSheetModal(for: window, completionHandler: nil)
            }
        }
    }

    func cancel() { task?.cancel() }
}

private final class NoAttachmentRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}
