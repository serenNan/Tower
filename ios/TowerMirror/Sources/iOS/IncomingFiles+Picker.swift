import SwiftUI

extension IncomingFiles {
    func clearDirectory() {
        saved = nil
        sessions = []
        choosing = false
        do {
            let queue = try ShareInbox.shared()
            let url = queue.root.appendingPathComponent("sessions.json")
            if FileManager.default.fileExists(atPath: url.path) { try FileManager.default.removeItem(at: url) }
        } catch { issue = "无法清除分享会话缓存。" }
    }

    func updateSessions() async throws {
        let controller = try trustedHost()
        let page = controller.webView.url
        guard !controller.webView.isLoading else { throw ShareDraft.Issue.select }
        let rows = try await ShareDraft.sessions(controller.webView)
        guard try trustedHost() === controller, controller.webView.url == page, !Task.isCancelled else { throw ShareDraft.Issue.changed }
        if rows != sessions { sessions = rows }
        let protected = controller.model.settings.faceIDEnabled
        if saved?.sessions == rows, saved?.protected == protected, let saved, saved.date.timeIntervalSinceNow > -3600 { return }
        let directory = ShareDirectory(date: Date(), sessions: rows, protected: protected)
        try directory.save(to: ShareInbox.shared())
        saved = directory
    }

    func monitor() async {
        refresh()
        while !Task.isCancelled {
            if let file = files.first, offered != file, !busy, !choosing, issue == nil {
                await offer(file, reselect: false)
            } else if !choosing, !busy {
                try? await updateSessions()
            }
            try? await Task.sleep(for: .seconds(files.first == nil && saved != nil ? 10 : 1))
        }
    }

    func offer(_ file: URL, reselect: Bool) async {
        guard !busy, !choosing, files.first == file else { return }
        do {
            let controller = try trustedHost()
            guard !controller.webView.isLoading, let path = controller.webView.url?.path else { return }
            if path != "/s", !path.hasPrefix("/s/") {
                guard !reselect || offered == file else { return }
                controller.model.open(path: "/s")
                return
            }
            try await updateSessions()
            guard !busy, !choosing, files.first == file, reselect || offered != file else { return }
            offered = file
            if !reselect, let selected = try ShareInbox.shared().destination(file) {
                await route(file, to: selected)
            } else {
                choosing = true
            }
        } catch {
            if reselect { issue = "会话列表尚未就绪，请稍后再试。" }
        }
    }
}
