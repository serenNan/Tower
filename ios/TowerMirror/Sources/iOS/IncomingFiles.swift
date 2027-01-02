import SwiftUI

@MainActor final class IncomingFiles: ObservableObject {
    @Published var files: [URL] = []
    @Published var issue: String?
    @Published var choosing = false
    @Published var sessions: [ShareSession] = []
    var offered: URL?
    var saved: ShareDirectory?
    @Published var busy = false
    weak var host: WebViewController?

    func refresh() {
        do { files = try ShareInbox.shared().pending() }
        catch { issue = error.localizedDescription }
    }

    static func isInboxCopy(_ url: URL) -> Bool {
        guard url.isFileURL, let bundle = Bundle.main.bundleIdentifier else { return false }
        let manager = FileManager.default
        let inboxes = [manager.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("Inbox"),
                       manager.temporaryDirectory.appendingPathComponent(bundle + "-Inbox")]
        let parent = url.standardizedFileURL.deletingLastPathComponent().resolvingSymlinksInPath()
        return inboxes.contains { parent.path == $0.resolvingSymlinksInPath().path }
    }

    func receive(_ url: URL) {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let copied = Self.isInboxCopy(url)
        guard scoped || copied else { issue = "无法访问此文件，请用系统分享菜单里的「存到 Tower」。"; return }
        do {
            _ = try ShareInbox.shared().stage(url)
            if copied { try FileManager.default.removeItem(at: url) }
        } catch { issue = error.localizedDescription }
        refresh()
    }

    func discard(_ file: URL) {
        do { try ShareInbox.shared().remove(file) }
        catch { issue = error.localizedDescription }
        refresh()
    }

    func trustedHost() throws -> WebViewController {
        guard let host, !host.model.locked, !host.model.showSettings, host.model.pageLoaded,
              let page = host.webView.url, host.trustedMirror(page), let server = host.model.serverURL,
              page.scheme == server.scheme, LinkPolicy.sameOrigin(page, server) else { throw ShareDraft.Issue.select }
        return host
    }

    func route(_ file: URL, to session: ShareSession) async {
        guard !busy, files.first == file else { return }
        busy = true
        defer { busy = false }
        do {
            guard !session.key.isEmpty else { throw ShareDraft.Issue.changed }
            let controller = try trustedHost()
            try await ShareDraft.select(session, in: controller.webView)
            let destination = try await waitForTarget(session, controller: controller)
            let bytes = try await Task.detached { try Data(contentsOf: file, options: .mappedIfSafe) }.value
            guard !Task.isCancelled, files.first == file, try trustedHost() === controller,
                  try await ShareDraft.attach(bytes, file: file, target: destination, web: controller.webView)
            else { throw ShareDraft.Issue.changed }
            discard(file)
        } catch { issue = "未能确认加入「\(session.name)」，请核对附件后重新选择会话。" }
    }

    private func waitForTarget(_ session: ShareSession, controller: WebViewController) async throws -> ShareDraft.Target {
        for _ in 0..<40 {
            guard try trustedHost() === controller else { throw ShareDraft.Issue.changed }
            if let target = try? await ShareDraft.target(controller.webView, expected: session) { return target }
            try await Task.sleep(for: .milliseconds(200))
        }
        throw ShareDraft.Issue.changed
    }
}

struct IncomingBar: View {
    @EnvironmentObject var incoming: IncomingFiles
    @EnvironmentObject var model: AppModel

    var body: some View {
        if let file = incoming.files.first, !model.locked {
            HStack(spacing: 12) {
                Image(systemName: "paperclip")
                VStack(alignment: .leading) {
                    Text(file.lastPathComponent).lineLimit(1).truncationMode(.middle)
                    Text(incoming.busy ? "正在加入草稿…" : "尚未发送").font(.caption).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
                Button("选择会话") { Task { await incoming.offer(file, reselect: true) } }.buttonStyle(.bordered)
                Button { incoming.discard(file) } label: { Image(systemName: "xmark.circle.fill").frame(width: 32, height: 44) }
                    .accessibilityLabel("取消导入")
            }
            .font(.subheadline).padding(.horizontal, 12).padding(.vertical, 4).background(.regularMaterial)
            .disabled(incoming.busy)
            .sheet(isPresented: $incoming.choosing) {
                SharePicker(filename: file.lastPathComponent, sessions: incoming.sessions) { session in
                    incoming.choosing = false
                    if let session { Task { await incoming.route(file, to: session) } }
                } cancel: {
                    incoming.choosing = false
                    incoming.discard(file)
                }
            }
        }
    }
}
