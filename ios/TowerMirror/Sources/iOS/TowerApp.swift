import SwiftUI

@main
struct TowerApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var notifications
    @StateObject private var model = AppModel()
    @StateObject private var incoming = IncomingFiles()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            Extras.current.wrap(AnyView(RootView()), model: model)
                #if targetEnvironment(macCatalyst)
                .frame(minWidth: 900, minHeight: 600)
                .onAppear { MacWindow.configure() }
                #endif
                .environmentObject(model)
                .environmentObject(incoming)
                .onReceive(model.settings.$faceIDEnabled.dropFirst()) { _ in incoming.clearDirectory() }
                .onReceive(model.settings.$candidates.dropFirst()) { _ in incoming.clearDirectory() }
                .onReceive(model.settings.$tunnelToken.dropFirst()) { _ in incoming.clearDirectory() }
                .task(id: phase == .active && !model.locked && !model.showSettings) {
                    if phase == .active && !model.locked && !model.showSettings { await incoming.monitor() }
                }
                .alert("文件导入", isPresented: Binding(get: { incoming.issue != nil && !model.locked },
                                                       set: { if !$0 { incoming.issue = nil } })) {
                    Button("知道了", role: .cancel) {}
                } message: { Text(incoming.issue ?? "") }
                .onReceive(notifications.$destination.compactMap { $0 }) { path in
                    notifications.destination = nil
                    model.openNotification(path: path)
                }
                .task(id: phase == .active && !model.showSettings ? model.serverURL : nil) {
                    if let url = model.serverURL { PhoneScreenBroadcastShared.saveServer(url) }
                }
                .onOpenURL { url in
                    if url.isFileURL {
                        incoming.receive(url)
                        if let file = incoming.files.first, !model.locked { Task { await incoming.offer(file, reselect: false) } }
                    }
                    else if let path = DeepLink.path(from: url) { model.open(path: path) }
                }
                .onChange(of: phase) { _, new in model.scenePhaseChanged(new) }
        }
    }
}

#if targetEnvironment(macCatalyst)
import UIKit

/// Mac 窗口：最小 900x600，首次约 1400x900。
enum MacWindow {
    static func configure() {
        for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
            scene.sizeRestrictions?.minimumSize = CGSize(width: 900, height: 600)
            if !UserDefaults.standard.bool(forKey: "macSized") {  // 只在首次打开时设初始大小
                UserDefaults.standard.set(true, forKey: "macSized")
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
                    scene.requestGeometryUpdate(.Mac(systemFrame: CGRect(x: 120, y: 80, width: 1400, height: 900))) { NSLog("macSized err: \($0)") }
                }
            }
        }
    }
}
#endif
