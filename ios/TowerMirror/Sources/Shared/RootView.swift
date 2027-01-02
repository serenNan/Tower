import SwiftUI

struct RootView: View {
    @EnvironmentObject var model: AppModel
    #if os(macOS)
    @Environment(\.openSettings) private var openSettings
    #endif

    var body: some View {
        Themed(settings: model.settings) { main }
    }

    /// Mac 版标题栏是透明的、会盖住内容，网页顶部让出它的高度；iOS 为 0。
    private static var macTitleBar: CGFloat {
        #if os(macOS)
        return 0  // 原生窗口由安全区域避开标题栏
        #elseif targetEnvironment(macCatalyst)
        return 30
        #else
        return 0
        #endif
    }

    private var main: some View {
        ZStack {
            Color.towerBackground.ignoresSafeArea()
            content
            if model.reconnecting { banner }
            if model.locked { LockView() }
        }
        #if os(macOS)
        .onChange(of: model.showSettings) { _, requested in
            if requested { openSettings(); model.showSettings = false }
        }
        #else
        .sheet(isPresented: $model.showSettings, onDismiss: { Task { await model.connect() } }) {
            SettingsView(settings: model.settings)
        }
        #endif
    }

    @ViewBuilder private var content: some View {
        switch model.state {
        case .connecting: ProgressView().controlSize(.large)
        case .online:
            #if os(macOS)
            if let url = model.serverURL {
                MacWebHost(base: url, tick: model.reloadTick)
                    .ignoresSafeArea(.container, edges: .top)
            }
            #else
            if let url = model.serverURL {
                VStack(spacing: 0) {
                    IncomingBar()
                    WebHost(base: url, tick: model.reloadTick).ignoresSafeArea().padding(.top, Self.macTitleBar)
                }
            }
            #endif
        case .offline: OfflineView()
        }
    }

    private var banner: some View {
        VStack {
            HStack(spacing: 8) {
                ProgressView().tint(.white)
                Text("连接已断开，正在重连…").font(.footnote.weight(.medium))
            }
            .foregroundStyle(.white)
            .padding(.horizontal, 14).padding(.vertical, 8)
            .background(Color.orange, in: Capsule())
            .padding(.top, 4)
            Spacer()
        }
        .transition(.move(edge: .top).combined(with: .opacity))
        .allowsHitTesting(false)
    }
}

/// 按设置里的外观覆盖深浅色；WKWebView 的 prefers-color-scheme 跟着变，网页不用改。
private struct Themed<C: View>: View {
    @ObservedObject var settings: Settings
    @ViewBuilder var content: () -> C
    var body: some View {
        content().preferredColorScheme([nil, .light, .dark][min(max(settings.appearance, 0), 2)])
    }
}
