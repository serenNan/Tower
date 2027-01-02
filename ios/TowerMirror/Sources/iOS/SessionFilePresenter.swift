import QuickLook
import UIKit

/// 这一条下载只认原始请求，同源附件路由不需要跟随重定向。
/// 带着登录凭据的请求不跟着跳转走。
final class NoFileRedirect: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

@MainActor
final class SessionFilePresenter: NSObject, QLPreviewControllerDataSource, @preconcurrency QLPreviewControllerDelegate {
    weak var host: UIViewController?
    private var local: URL?
    private var busy = false

    init(host: UIViewController) { self.host = host }

    static func isConversation(_ url: URL) -> Bool { SessionFileTrust.isConversation(url) }

    /// 附件点击是否该交给原生下载：目标必须是与当前页同源的 `/session-file/`，页面信任口径见 `SessionFileTrust`。
    static func allowsAttachment(_ url: URL, main: Bool, source: URL?, current: URL?, servers: [URL]) -> Bool {
        guard url.path.hasPrefix("/session-file/"), let current,
              url.scheme?.lowercased() == current.scheme?.lowercased(),
              LinkPolicy.sameOrigin(url, current) else { return false }
        return SessionFileTrust.allows(main: main, source: source, current: current, servers: servers)
    }

    func open(_ url: URL, token: String) async {
        guard !busy, let host, host.presentedViewController == nil else { return }
        busy = true
        let indicator = UIActivityIndicatorView(style: .medium)
        indicator.center = CGPoint(x: host.view.bounds.midX, y: host.view.bounds.midY)
        indicator.autoresizingMask = [.flexibleTopMargin, .flexibleBottomMargin, .flexibleLeftMargin, .flexibleRightMargin]
        indicator.accessibilityLabel = "正在下载附件"
        host.view.addSubview(indicator)
        indicator.startAnimating()
        defer { indicator.removeFromSuperview() }
        let session = URLSession(configuration: .ephemeral, delegate: NoFileRedirect(), delegateQueue: nil)
        defer { session.finishTasksAndInvalidate(); busy = false }
        var request = URLRequest(url: url)
        if url.scheme?.lowercased() == "https", let cookie = PublicTunnel.cookie(token: token, for: url) {
            request.allHTTPHeaderFields = HTTPCookie.requestHeaderFields(with: [cookie])
        }
        do {
            let (tmp, response) = try await session.download(for: request)
            guard let http = response as? HTTPURLResponse, http.statusCode == 200,
                  http.mimeType == "application/octet-stream",
                  let disposition = http.value(forHTTPHeaderField: "Content-Disposition"),
                  disposition.hasPrefix("attachment; filename*=UTF-8''"),
                  let name = disposition.dropFirst("attachment; filename*=UTF-8''".count).removingPercentEncoding, !name.isEmpty, name != ".", name != "..",
                  !name.contains("/"), !name.contains("\\") else { throw URLError(.badServerResponse) }
            guard host.viewIfLoaded?.window != nil, host.presentedViewController == nil else { return }
            let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: false)
            let file = dir.appendingPathComponent(name)
            local = file
            try FileManager.default.moveItem(at: tmp, to: file)
            let share = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.contains(URLQueryItem(name: "share", value: "1")) == true
            if !share && QLPreviewController.canPreview(file as NSURL) {
                let preview = QLPreviewController()
                preview.dataSource = self
                preview.delegate = self
                host.present(preview, animated: true)
            } else {
                let sheet = UIActivityViewController(activityItems: [file], applicationActivities: nil)
                sheet.popoverPresentationController?.sourceView = host.view
                sheet.popoverPresentationController?.sourceRect = CGRect(x: host.view.bounds.midX, y: host.view.bounds.midY, width: 1, height: 1)
                sheet.completionWithItemsHandler = { [weak self] _, _, _, _ in self?.clear() }
                host.present(sheet, animated: true)
            }
        } catch {
            clear()
            let alert = UIAlertController(title: "附件下载失败", message: "请确认文件仍在，并检查 Tower 连接后重试。", preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: "好", style: .default))
            if host.presentedViewController == nil { host.present(alert, animated: true) }
        }
    }

    func numberOfPreviewItems(in controller: QLPreviewController) -> Int { local == nil ? 0 : 1 }
    func previewController(_ controller: QLPreviewController, previewItemAt index: Int) -> QLPreviewItem { local! as NSURL }
    func previewControllerDidDismiss(_ controller: QLPreviewController) { clear() }
    private func clear() {
        if let local { try? FileManager.default.removeItem(at: local.deletingLastPathComponent()) }
        local = nil
    }
}
