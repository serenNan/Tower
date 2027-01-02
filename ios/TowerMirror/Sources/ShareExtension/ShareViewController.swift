import UIKit
import UniformTypeIdentifiers
import SwiftUI
import LocalAuthentication

final class ShareViewController: UIViewController {
    private var started = false

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        guard !started else { return }
        started = true
        let items = extensionContext?.inputItems.compactMap { $0 as? NSExtensionItem } ?? []
        let providers = items.flatMap { $0.attachments ?? [] }
        guard providers.count == 1, let provider = providers.first,
              let type = provider.registeredTypeIdentifiers.first(where: {
                  guard let kind = UTType($0) else { return false }
                  return kind.conforms(to: .data) && !kind.conforms(to: .url)
              }) else { finish("请一次分享一个文件或一张图片。"); return }
        Task {
            let directory = try? ShareDirectory.read(from: ShareInbox.shared())
            if directory?.protected == true {
                guard (try? await LAContext().evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "查看 Tower 会话")) == true
                else { cancel(); return }
            }
            let picker = SharePicker(filename: provider.suggestedName ?? "待导入文件", sessions: directory?.sessions ?? []) { [weak self] session in
                self?.save(provider, type: type, session: session)
            } cancel: { [weak self] in self?.cancel() }
            let controller = UIHostingController(rootView: picker)
            addChild(controller)
            controller.view.frame = view.bounds
            controller.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
            view.addSubview(controller.view)
            controller.didMove(toParent: self)
        }
    }

    private func cancel() {
        extensionContext?.cancelRequest(withError: CocoaError(.userCancelled))
    }

    private func save(_ provider: NSItemProvider, type: String, session: ShareSession?) {
        let spinner = UIActivityIndicatorView(style: .large)
        spinner.center = view.center
        spinner.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(spinner)
        spinner.startAnimating()
        provider.loadFileRepresentation(forTypeIdentifier: type) { [weak self] url, error in
            let message: String?
            do {
                guard let url else { throw error ?? CocoaError(.fileReadUnknown) }
                _ = try ShareInbox.shared().stage(url, destination: session)
                message = nil
            } catch { message = error.localizedDescription }
            DispatchQueue.main.async {
                if message == nil, session != nil { self?.extensionContext?.completeRequest(returningItems: nil) }
                else { self?.finish(message) }
            }
        }
    }

    private func finish(_ error: String?) {
        let alert = UIAlertController(title: error == nil ? "已暂存到 Tower" : "未能暂存",
                                      message: error ?? "请在 24 小时内打开 Tower，选择会话后加入草稿。文件尚未发送。",
                                      preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: "知道了", style: .default) { [weak self] _ in
            if error != nil { self?.extensionContext?.cancelRequest(withError: CocoaError(.userCancelled)) }
            else { self?.extensionContext?.completeRequest(returningItems: nil) }
        })
        present(alert, animated: true)
    }
}
