import SwiftUI

struct SettingsView: View {
    @ObservedObject var settings: Settings
    @EnvironmentObject var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var cleared = false
    #if os(iOS)
    @State private var broadcastStatus = PhoneScreenBroadcastShared.statusSummary()
    #endif
    #if os(macOS)
    @StateObject private var notificationPermission = MacNotificationPermission()
    @Environment(\.scenePhase) private var notificationPhase
    @AppStorage(Settings.menuBarEnabledKey) private var menuBarEnabled = true
    #endif

    var body: some View {
        NavigationStack {
            Form {
                Section(serverHeading) {
                    ForEach(settings.candidates.indices, id: \.self) { i in
                        TextField("http://主机:端口", text: binding(i))
                            #if os(iOS)
                            .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                            #endif
                    }
                    .onDelete { settings.candidates.remove(atOffsets: $0) }
                    Button("添加地址") { settings.candidates.append("") }
                    Button("恢复默认地址") { settings.resetCandidates() }
                    LabeledContent("当前使用", value: model.serverURL?.absoluteString ?? "未连接")
                }
                Section("外观") {
                    Picker("深浅色", selection: $settings.appearance) {
                        Text("跟随系统").tag(0); Text("浅色").tag(1); Text("深色").tag(2)
                    }
                    .pickerStyle(.segmented)
                }
                Section("安全") {
                    Toggle(lockLabel, isOn: $settings.faceIDEnabled)
                }
                Section {
                    SecureField("公网访问令牌", text: $settings.tunnelToken)
                        #if os(iOS)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        #endif
                } header: { Text("公网访问") } footer: {
                    Text("地址填 xxx.trycloudflare.com 时用；令牌在 Mac 上用 mirror_tunnel_auth 生成，只存本机钥匙串。")
                }
                #if os(iOS)
                Section {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("实时看屏广播")
                            Text(broadcastStatus).font(.footnote).foregroundStyle(.secondary)
                        }
                        Spacer()
                        PhoneScreenSwitch().frame(minWidth: 44, minHeight: 44)
                    }
                    .onAppear { PhoneScreenBroadcastShared.saveServer(model.serverURL) }
                    .task {
                        while !Task.isCancelled {
                            broadcastStatus = PhoneScreenBroadcastShared.statusSummary()
                            try? await Task.sleep(for: .seconds(1))
                        }
                    }
                } header: { Text("手机看屏") } footer: {
                    Text("开始后切到任意 App，Tower 都能看到手机画面，你问了才给 AI 看。说「别看了」、锁屏、十分钟没问，都会停。")
                }
                Extras.current.settingsSections(model: model)
                #endif
                #if os(macOS)
                Section("菜单栏") {
                    Toggle("显示顶部菜单栏图标", isOn: Binding(get: { menuBarEnabled }, set: { Settings.setMenuBarEnabled($0) }))
                        .disabled(Settings.runtimeBase != nil)
                }
                Section("系统通知") {
                    LabeledContent("通知权限", value: notificationPermission.statusText)
                    if notificationPermission.status == .notDetermined {
                        Button(notificationPermission.isRequesting ? "正在申请…" : "允许通知") {
                            Task { await notificationPermission.request() }
                        }
                        .disabled(notificationPermission.isRequesting)
                    } else if notificationPermission.status != nil {
                        Button("打开系统通知设置") { notificationPermission.openSettings() }
                            .disabled(notificationPermission.isRequesting)
                    }
                    Text("如需开启提醒，请到「系统设置 → 通知 → Tower」开启「允许通知」。")
                        .font(.footnote).foregroundStyle(.secondary)
                    if let error = notificationPermission.errorMessage {
                        Text(error).font(.footnote).foregroundStyle(.red)
                    }
                }
                #endif
                Section("缓存") {
                    Button(cleared ? "已清除" : "清除网页缓存") {
                        Task { await model.clearCache(); cleared = true }
                    }
                }
            }
            #if os(macOS)
            .formStyle(.grouped)
            .preferredColorScheme([nil, .light, .dark][min(max(settings.appearance, 0), 2)])
            #endif
            .navigationTitle("设置")
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("完成") { dismiss() } } }
        }
        #if os(macOS)
        .task { await notificationPermission.refresh() }
        .onChange(of: notificationPhase) { _, phase in
            if phase == .active { Task { await notificationPermission.refresh() } }
        }
        #endif
    }

    private var serverHeading: String {
        #if os(macOS)
        return "服务器地址（本机优先）"
        #else
        return "服务器地址（先通的先用）"
        #endif
    }

    private var lockLabel: String {
        #if os(macOS)
        return "Touch ID 锁（冷启动和离开 5 分钟后）"
        #else
        return "Face ID 锁（冷启动和离开 5 分钟后）"
        #endif
    }

    private func binding(_ i: Int) -> Binding<String> {
        Binding(get: { i < settings.candidates.count ? settings.candidates[i] : "" },
                set: { if i < settings.candidates.count { settings.candidates[i] = $0 } })
    }
}
