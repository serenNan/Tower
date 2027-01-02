import SwiftUI

struct WebHost: UIViewControllerRepresentable {
    @EnvironmentObject var model: AppModel
    @EnvironmentObject var incoming: IncomingFiles
    let base: URL
    let tick: Int

    func makeUIViewController(context: Context) -> WebViewController {
        let host = WebViewController(model: model)
        incoming.host = host
        return host
    }

    func updateUIViewController(_ vc: WebViewController, context: Context) {
        vc.sync(base: base, tick: tick)
    }
}
