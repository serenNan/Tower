import AppKit
import WebKit

extension MacBrowserPanel {
    func loginContext(in runtime: MacBrowserTabRuntime, group: MacBrowserRuntimeGroup) -> BrowserLoginIntent.Context? {
        guard let company = group.company, let account = chosenAccount(for: company) else { return nil }
        return .init(company: company, accountIndex: account.index, tabID: runtime.id,
                     navigationGeneration: runtime.navigationGeneration)
    }

    func loginIsForeground(_ runtime: MacBrowserTabRuntime, group: MacBrowserRuntimeGroup) -> Bool {
        guard isCurrent(group), group.state.selectedID == runtime.id,
              group.tabs[runtime.id] === runtime else { return false }
        if let loginForegroundOverride { return loginForegroundOverride() }
        // 必须看真正挂载的内核视图：Chromium 下 WKWebView 只是个没进视图树的空壳。
        let surface = runtime.page.pageView
        return isPanelVisible && view.window?.isKeyWindow == true && NSApplication.shared.isActive
            && surface.superview != nil && !surface.isHiddenOrHasHiddenAncestor
    }

    func beginLoginNavigation(in runtime: MacBrowserTabRuntime, reusingArmedIntent: Bool = false) {
        if reusingArmedIntent, runtime.armedLoadPending {
            // 这次加载就是刚武装的那次导航：撤销会把自动登录票一起作废。
            // 标记留到 loading=false 才清——同一次导航会因服务端重定向多次报 loading=true，
            // 中途清掉就会在重定向那一下把票误撤。
        } else {
            runtime.revokeLoginIntent()
            runtime.armedLoadPending = false
            runtime.navigationGeneration &+= 1
        }
        runtime.currentNavigation = nil
        runtime.navigationFinished = false
        runtime.observedLoginURL = runtime.page.url
        runtime.detectedLoginURL = nil
        renderLoginStatus()
    }

    /// 内核无关：武装本次导航的登录授权。WebKit 拿到 WKNavigation 后才调用，
    /// Chromium 没有这层对象，由发起导航的分支直接调用，否则自动登录永远不会提交。
    @discardableResult
    func armLoginIntent(in runtime: MacBrowserTabRuntime, group: MacBrowserRuntimeGroup,
                        target: URL, cause: BrowserLoginIntent.Cause) -> Bool {
        guard let context = loginContext(in: runtime, group: group),
              let account = chosenAccount(for: group.company),
              TenantLoginPolicy.matches(target, loginURL: account.loginURL) else { return false }
        observeLoginVisibility()
        let issued = runtime.loginIntent.issue(for: context, cause: cause, isForeground: loginIsForeground(runtime, group: group))
        if issued { runtime.armedLoadPending = true }
        return issued
    }

    func bindLoginNavigation(_ navigation: WKNavigation?, in runtime: MacBrowserTabRuntime,
                             group: MacBrowserRuntimeGroup, target: URL, cause: BrowserLoginIntent.Cause) {
        runtime.currentNavigation = navigation
        guard let navigation else { return }
        if armLoginIntent(in: runtime, group: group, target: target, cause: cause) {
            runtime.loginNavigation = navigation
        }
    }

    func revokePendingLoginIntents() {
        groups.values.forEach { group in group.tabs.values.forEach { $0.revokeLoginIntent() } }
    }

    /// 后退/前进/刷新这类用户操作不该被当成登录入口；内核无关，Chromium 走适配层。
    func navigateKernelNeutral(_ operation: (BrowserPage) -> Void) {
        let runtime = currentRuntime
        let finished = runtime.navigationFinished
        let previousURL = runtime.page.url
        beginLoginNavigation(in: runtime)
        operation(runtime.page)
        // 没有可前进/后退的条目时内核不会发起导航，也就没有加载回调；
        // 下一轮 run loop 若地址没变也没在加载，就把「当前文档仍然有效」还原回去。
        DispatchQueue.main.async { [weak self, weak runtime] in
            guard let self, let runtime, runtime.page.url == previousURL, !runtime.page.isLoading else { return }
            runtime.navigationFinished = finished
            self.refreshLoginDetection()
        }
    }

    /// WebKit 专用：保留 WKNavigation 以便绑定登录意图。
    func navigateWithoutLoginIntent(_ operation: (WKWebView) -> WKNavigation?) {
        let runtime = currentRuntime
        let finished = runtime.navigationFinished, previous = runtime.currentNavigation
        beginLoginNavigation(in: runtime)
        if let navigation = operation(runtime.webView) { runtime.currentNavigation = navigation }
        else {
            // 无可前进/后退的条目不产生 didFinish；仍保留当前文档，票不可恢复。
            runtime.currentNavigation = previous
            runtime.navigationFinished = finished
            refreshLoginDetection()
        }
    }

    func loginURLDidChange(in runtime: MacBrowserTabRuntime, group: MacBrowserRuntimeGroup) {
        let url = runtime.page.url
        guard runtime.observedLoginURL != url else { return }
        runtime.observedLoginURL = url
        // 加载中的服务端重定向属于同一次导航；完成后的 SPA 改址不能复用意图。
        guard runtime.navigationFinished else { return }
        runtime.revokeLoginIntent()
        runtime.navigationGeneration &+= 1
        inspectLoginState(in: runtime, group: group)
    }

    func refreshLoginDetection() {
        guard let group = groups[currentGroupKey], let runtime = group.tabs[group.state.selectedID] else { return }
        inspectLoginState(in: runtime, group: group)
    }

    /// 已在匹配登录页时，显式入口点击确认当前文档；不依赖根壳/SPA再发 didFinish。
    func confirmCurrentLoginOpening(_ target: URL) -> Bool {
        guard let group = groups[currentGroupKey], let runtime = group.tabs[group.state.selectedID],
              loginIsForeground(runtime, group: group), runtime.navigationFinished, !runtime.needsReload,
              let current = runtime.page.url, let account = chosenAccount(for: group.company),
              !runtime.login.hasAttempted(account.company),
              runtime.detectedLoginURL == current || TenantLoginPolicy.isLoginPage(current, hasForm: false),
              BrowserLoginConfirmation.matches(target: target, current: current, loginURL: account.loginURL) else { return false }
        runtime.detectedLoginURL = current
        record(runtime, in: group)
        controls.address.stringValue = current.absoluteString
        controls.address.currentEditor()?.string = current.absoluteString
        controls.showTabs(tabStates, selectedID: currentTabID)
        requestExplicitLogin()
        return true
    }

    func inspectLoginState(in runtime: MacBrowserTabRuntime, group: MacBrowserRuntimeGroup) {
        runtime.loginInspection?.cancel()
        runtime.loginInspection = nil
        runtime.loginInspectionID = nil
        runtime.detectedLoginURL = nil
        guard loginIsForeground(runtime, group: group), !runtime.needsReload, let url = runtime.page.url else {
            runtime.revokeLoginIntent()
            renderLoginStatus()
            return
        }
        // 旧登录文档可能仍显示在新 load 下面；只在该导航完成后探测/消费。
        guard runtime.navigationFinished else { renderLoginStatus(); return }
        observeLoginVisibility()
        guard let account = chosenAccount(for: group.company) else {
            if group.company != nil, url.port == 8090, TenantLoginPolicy.isLoginPage(url, hasForm: false) {
                runtime.detectedLoginURL = url
            }
            renderLoginStatus()
            return
        }
        let context = loginContext(in: runtime, group: group), snapshot = runtime.loginIntent
        let id = UUID()
        runtime.loginInspectionID = id
        runtime.loginInspection = Task { [weak self, weak group, weak runtime] in
            guard let self, let group, let runtime else { return }
            let detected = await runtime.login.inspectLoginPage(in: runtime.loginSurface, loginURL: account.loginURL)
            guard !Task.isCancelled, runtime.loginInspectionID == id, runtime.page.url == url,
                  self.loginContext(in: runtime, group: group) == context,
                  self.loginIsForeground(runtime, group: group) else { return }
            runtime.loginInspection = nil
            runtime.loginInspectionID = nil
            runtime.detectedLoginURL = detected ? url : nil
            if let context, runtime.loginIntent == snapshot {
                if let ticket = runtime.loginIntent.take(for: context, isForeground: true, isLoginPage: detected,
                                                        hasAttempted: runtime.login.hasAttempted(context.company)) {
                    self.submitLogin(ticket, runtime: runtime, group: group, url: url)
                } else { runtime.loginIntent.finish(for: context, isLoginPage: detected) }
            }
            self.renderLoginStatus()
        }
    }

    private func submitLogin(_ ticket: BrowserLoginIntent.Ticket, runtime: MacBrowserTabRuntime,
                             group: MacBrowserRuntimeGroup, url: URL) {
        runtime.login.attempt(in: runtime.loginSurface, company: ticket.context.company, accountIndex: ticket.context.accountIndex,
                             isAuthorized: { [weak self, weak runtime, weak group] in
            guard let self, let runtime, let group, runtime.page.url == url,
                  let context = self.loginContext(in: runtime, group: group) else { return false }
            return runtime.loginIntent.isCurrent(ticket, for: context, isForeground: self.loginIsForeground(runtime, group: group))
        })
    }

    func requestExplicitLogin() {
        guard let group = groups[currentGroupKey], let runtime = group.tabs[group.state.selectedID],
              loginIsForeground(runtime, group: group), runtime.navigationFinished,
              runtime.detectedLoginURL == runtime.page.url,
              let url = runtime.detectedLoginURL, let context = loginContext(in: runtime, group: group),
              !runtime.login.hasAttempted(context.company) else { return }
        runtime.revokeLoginIntent()
        runtime.loginIntent.issue(for: context, cause: .loginButton, isForeground: true)
        if let ticket = runtime.loginIntent.take(for: context, isForeground: true, isLoginPage: true, hasAttempted: false) {
            submitLogin(ticket, runtime: runtime, group: group, url: url)
        }
        renderLoginStatus()
    }

    func requestRetryLogin() {
        guard let group = groups[currentGroupKey], let runtime = group.tabs[group.state.selectedID],
              loginIsForeground(runtime, group: group) else { return }
        guard let company = group.company, let account = chosenAccount(for: company) else {
            controls.chooseAccounts?(); return
        }
        beginLoginNavigation(in: runtime)
        if runtime.page is WebKitPage {
            let navigation = runtime.login.retry(in: runtime.webView, company: company, accountIndex: account.index)
            bindLoginNavigation(navigation, in: runtime, group: group, target: account.loginURL, cause: .retry)
        } else {
            // Chromium 无 WKNavigation：意图直接武装，重试导航靠加载态回调收尾。
            armLoginIntent(in: runtime, group: group, target: account.loginURL, cause: .retry)
            runtime.login.retry(in: runtime.loginSurface, company: company, accountIndex: account.index)
        }
    }

    func renderLoginStatus() {
        guard isViewLoaded else { return }
        #if TOWER_CHROMIUM
        if askingSiteLogin {
            controls.showLoginPrompt("会话 AI 要登录 \(page.url?.host ?? "这个网站")，还没存过账号", enabled: true, button: "存账号")
            return
        }
        #endif
        guard let group = groups[currentGroupKey], let runtime = group.tabs[group.state.selectedID],
              let company = group.company else {
            controls.showLoginPrompt(nil, enabled: false)
            controls.showLoginFailure(nil)
            return
        }
        if let detected = runtime.detectedLoginURL, runtime.page.url == detected {
            if runtime.login.hasAttempted(company) {
                controls.showLoginFailure(runtime.login.state(for: company).failureMessage
                    ?? "检测到登录页，本次已尝试；点“重试”重新授权")
            } else {
                let hasAccount = chosenAccount(for: company) != nil
                let message = "检测到登录页，点“登录”自动填写" + (hasAccount ? "" : "（无账号，请手动登录）")
                controls.showLoginPrompt(message, enabled: hasAccount && loginIsForeground(runtime, group: group))
            }
        } else {
            controls.showLoginPrompt(nil, enabled: false)
            controls.showLoginFailure(runtime.login.state(for: company).failureMessage)
        }
    }
}
