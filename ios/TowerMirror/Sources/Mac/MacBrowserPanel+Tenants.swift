import AppKit
import WebKit

extension MacBrowserPanel {
    func configureTenants() {
        controls.onCompany = { [weak self] choice in
            guard let self else { return }
            self.switchCompany(choice ?? self.history.imported?.index.defaultProfile)
        }
        controls.onAccount = { [weak self] position in
            guard let self, let company = self.tenants.currentCompany else { return }
            let available = self.companyAccounts
            guard available.indices.contains(position) else { return }
            self.selectedAccounts[company] = available[position].index
            self.cancelCompanyLogins()
            self.controls.showLoginFailure("已选择其他账号，点「重试」登录")
        }
        controls.chooseAccounts = { [weak self] in
            guard let self else { return }
            self.cancelCompanyLogins()
            guard self.accounts.chooseFile() else { return }
            self.loadAccounts()
            self.refreshSites(force: true)
            self.refreshLoginDetection()
        }
        controls.chooseHistory = { [weak self] in self?.history.chooseDirectory() }
        controls.retryLogin = { [weak self] in self?.requestRetryLogin() }
        controls.loginRequested = { [weak self] in
            #if TOWER_CHROMIUM
            if self?.askingSiteLogin == true { self?.editSiteLogin(); return }
            #endif
            self?.requestExplicitLogin()
        }
        #if TOWER_CHROMIUM
        controls.onSiteLogin = { [weak self] in self?.editSiteLogin() }
        #endif
        controls.suggestions = { [weak self] in self?.history.suggestions(for: $0) ?? [] }
        history.onChange = { [weak self] in
            guard let self else { return }
            self.controls.showHistoryStatus(self.history.status)
            self.controls.refreshSuggestions()
        }
        controls.showHistoryStatus(history.status)
        updateTenantControls()
    }

    var companyAccounts: [TenantAccountMetadata] {
        accountMetadata.filter { $0.company == tenants.currentCompany }
    }

    var chosenAccount: TenantAccountMetadata? {
        chosenAccount(for: tenants.currentCompany)
    }

    func chosenAccount(for company: String?) -> TenantAccountMetadata? {
        let available = accountMetadata.filter { $0.company == company }
        return available.first { $0.index == selectedAccounts[company ?? ""] } ?? available.first
    }

    func refreshLocalFavorites() {
        let company = tenants.currentCompany
        let scoped = company == nil ? [] : store.favorites(for: company)
        let seen = Set(scoped.map(\.url))
        controls.showFavorites(scoped + store.favorites.filter { !seen.contains($0.url) })
    }

    /// 可选的公司登录空间：服务端清单加上导入过的历史资料。
    var companyChoices: [Tenant] {
        guard let imported = history.imported else { return tenants.tenants }
        let existing = Set(tenants.tenants.map(\.company))
        return tenants.tenants + imported.index.profiles.keys.sorted().filter { !existing.contains($0) }.map {
            Tenant(company: $0, tenant: "", sites: [])
        }
    }

    func updateTenantControls() {
        let choices = companyChoices
        if history.imported != nil {
            controls.historyFile.isHidden = true
            history.selectProfile(tenants.currentCompany)
        }
        refreshLocalFavorites()
        controls.showTenants(choices, selected: tenants.currentCompany)
        let available = companyAccounts
        let position = available.firstIndex { $0.index == chosenAccount?.index } ?? 0
        controls.showAccounts(available.enumerated().map { offset, account in
            if let role = account.role, !role.isEmpty { return "账号 \(offset + 1) · \(role)" }
            return "账号 \(offset + 1)"
        }, selected: position)
        renderLoginStatus()
    }

    func switchCompany(_ company: String?) {
        _ = view
        guard tenants.currentCompany != company else { return }
        activateCompany(company)
    }

    /// 只在真实窗口打开面板时申请授权；构建及控制器单测不会弹选择窗口。
    func didOpenBrowser(base: URL?, isCurrent: () -> Bool = { true }) {
        guard isCurrent() else { return }
        mirrorBase = base
        if !didRequestAccounts {
            didRequestAccounts = true
            loadAccounts(prompt: true)
            guard isCurrent() else { return }
        }
        guard isCurrent() else { return }
        // 只在真实窗口里跟着 Chrome 走：单测建的面板不该读到这台机器上的书签。
        if controls.syncedBookmarks.file == nil {
            controls.syncedBookmarks.file = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first?
                .appendingPathComponent("Google/Chrome/Default/Bookmarks")
        }
        refreshSites()
        history.refresh()
        guard isCurrent() else { return }
        resumeSelectedTab()
        refreshLoginDetection()
        #if TOWER_CHROMIUM
        chromeLogins.offer()
        #endif
    }

    func loadAccounts(prompt: Bool = false) {
        do {
            accountMetadata = try accounts.loadMetadata(prompt: prompt)
            if tenants.tenants.isEmpty { tenants.useFallback(accounts: accountMetadata) }
            updateTenantControls()
        } catch {
            accountMetadata = []
            updateTenantControls()
            controls.showLoginFailure("账号文件不可用，请重新选择账号文件")
        }
    }

    func refreshSites(force: Bool = false) {
        guard sitesTask == nil, sitesRefreshGate.begin(at: now(), force: force) else { return }
        guard let base = mirrorBase else {
            tenants.useFallback(accounts: accountMetadata)
            updateTenantControls()
            return
        }
        sitesTask = Task.detached(priority: .utility) { [weak self] in
            let configuration = URLSessionConfiguration.ephemeral
            configuration.connectionProxyDictionary = [:]
            let session = URLSession(configuration: configuration)
            defer { session.invalidateAndCancel() }
            let result: Result<[Tenant], Error>
            do {
                let request = URLRequest(url: base.appendingPathComponent("tenant-sites"),
                                         cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 5)
                let (data, response) = try await session.data(for: request)
                try Task.checkCancellation()
                guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
                result = .success(try TenantStore.parse(data: data))
            } catch {
                result = .failure(error)
            }
            await MainActor.run { [weak self] in
                guard let self else { return }
                self.sitesTask = nil
                guard !Task.isCancelled else { return }
                switch result {
                case .success(let tenants):
                    self.tenants.apply(tenants: tenants)
                    if tenants.isEmpty { self.tenants.useFallback(accounts: self.accountMetadata) }
                case .failure: self.tenants.useFallback(accounts: self.accountMetadata)
                }
                self.updateTenantControls()
            }
        }
    }
}
