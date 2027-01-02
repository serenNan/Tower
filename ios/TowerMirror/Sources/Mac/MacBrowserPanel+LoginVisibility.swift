import AppKit

extension MacBrowserPanel {
    func observeLoginVisibility() {
        guard let window = viewIfLoaded?.window, loginVisibilityWindow !== window else { return }
        loginVisibilityObservers.forEach { NotificationCenter.default.removeObserver($0) }
        loginVisibilityObservers.removeAll()
        loginVisibilityWindow = window
        for name in [NSWindow.didResignKeyNotification, NSWindow.willCloseNotification, NSWindow.didMiniaturizeNotification] {
            loginVisibilityObservers.append(NotificationCenter.default.addObserver(forName: name, object: window, queue: .main) {
                [weak self] _ in MainActor.assumeIsolated { self?.revokePendingLoginIntents() }
            })
        }
        loginVisibilityObservers.append(NotificationCenter.default.addObserver(
            forName: NSApplication.didResignActiveNotification, object: NSApplication.shared, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.revokePendingLoginIntents() } })
        loginVisibilityObservers.append(NotificationCenter.default.addObserver(
            forName: NSWindow.didBecomeKeyNotification, object: window, queue: .main
        ) { [weak self] _ in MainActor.assumeIsolated { self?.refreshLoginDetection() } })
    }
}
