import SwiftUI

struct OfflineView: View {
    @EnvironmentObject var model: AppModel
    @Environment(\.openURL) private var openURL

    var body: some View {
        VStack(spacing: 18) {
            Image(systemName: "wifi.slash").font(.system(size: 46)).foregroundStyle(.secondary)
            Text("连不上 Mac").font(.title2.bold())
            Text("在家请连上家里的 Wi-Fi；在外面请打开 Tailscale 后再试。")
                .multilineTextAlignment(.center).foregroundStyle(.secondary)
            NoAddressHint(settings: model.settings)
            Button("重试") { Task { await model.connect() } }.buttonStyle(.borderedProminent)
            Button("打开 Tailscale") {
                if let u = URL(string: "tailscale://") { openURL(u) }
            }
            Button("设置") { model.showSettings = true }
        }
        .padding(32)
    }
}

/// 没配默认地址又没存过地址时，提示去设置里填。
private struct NoAddressHint: View {
    @ObservedObject var settings: Settings
    var body: some View {
        if settings.candidateURLs.isEmpty {
            Text("还没有服务器地址，请点「设置」添加 Mac 的地址。")
                .multilineTextAlignment(.center).foregroundStyle(.orange)
        }
    }
}

struct LockView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        ZStack {
            Color.towerBackground.ignoresSafeArea()
            VStack(spacing: 18) {
                Image(systemName: "lock.fill").font(.system(size: 46)).foregroundStyle(.secondary)
                Text("Tower 已锁定").font(.title3.bold())
                Button("解锁") { Task { await model.unlock() } }.buttonStyle(.borderedProminent)
            }
        }
    }
}
