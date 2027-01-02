#if TOWER_CHROMIUM
import Foundation

@MainActor extension BrowserAgentControl {
    private enum Place {
        case file(TenantAccountMetadata), site(String)
    }

    /// 这家公司的登录空间里代填过的密码：读取、截图、网址里都要遮。
    func filled(_ company: String?) -> BrowserAgentMask { masks[company ?? ""] ?? .init() }

    func keep(_ word: String, _ company: String?) { masks[company ?? ""] = filled(company).adding(word) }

    /// 存盘用的标签：有的网站把代填的密码带进网址或标题，不能跟着写进磁盘。
    func scrubbed(_ state: BrowserTabGroup, _ company: String?) -> BrowserTabGroup {
        let filled = filled(company)
        guard !filled.words.isEmpty else { return state }
        var state = state
        for tab in state.tabs { state.update(tab.id, url: tab.url.map(filled.bare), title: filled.hide(tab.title)) }
        return state
    }

    /// 这一页该用哪份账号：8090 系统用已授权的账号文件里当前选中的，其他网站用用户存在钥匙串里的。
    private func place(_ url: URL?, _ group: MacBrowserRuntimeGroup, _ panel: MacBrowserPanel) -> Place? {
        if let url, url.port == 8090, let company = group.company {
            if panel.accountMetadata.isEmpty { panel.accountMetadata = (try? panel.accounts.loadMetadata()) ?? [] }
            // 同一家公司可能有正式、测试几套系统，只在网址对得上的里面挑。
            let fitting = panel.accountMetadata.filter { $0.company == company && TenantLoginPolicy.matches(url, loginURL: $0.loginURL) }
            if let account = fitting.first(where: { $0.index == panel.chosenAccount(for: company)?.index }) ?? fitting.first { return .file(account) }
        }
        return panel.siteLogins.find(url, company: group.company ?? "").map { .site($0) }
    }

    /// 取会话 AI 要填的账号。没存过就在网页上方请用户存；半小时里填得太勤就停手，免得账号被锁。
    func account(_ page: ChromiumPage, _ group: MacBrowserRuntimeGroup, password: Bool) throws -> BrowserLogin {
        guard let panel else { throw BrowserAgentFailure("Tower 正在关闭") }
        guard let place = place(page.url, group, panel) else {
            if let hint = Self.companyFirst(page.url, group) { throw BrowserAgentFailure(hint) }
            group.asked = (group.state.selectedID, page.url)
            panel.renderLoginStatus()
            throw BrowserAgentFailure(missing(page.url, group, panel))
        }
        let name: String
        var login: BrowserLogin
        switch place {
        case .file(let account):
            guard let saved = try? panel.accounts.credential(for: account) else {
                throw BrowserAgentFailure("账号文件读不出来，请用户在浏览器地址栏点右键，进「公司、账号与常用站…」重新选择账号文件")
            }
            name = "\(account.loginURL) \(account.index)"
            login = BrowserLogin(user: saved.account, password: saved.password, company: saved.companyField, title: account.displayName)
        case .site(let site):
            guard let saved = panel.siteLogins.login(site, company: group.company ?? "") else {
                throw BrowserAgentFailure("钥匙串里的账号读不出来，请用户在浏览器地址栏点右键，进「公司、账号与常用站…」点钥匙重新存一次")
            }
            name = "\(site) \(group.company ?? "")"
            login = BrowserLogin(user: saved.user, password: saved.password)
        }
        guard password else { return login }
        fills[name] = (fills[name] ?? []).filter { .now - $0 < .seconds(1800) }
        guard fills[name]!.count < 3 else {
            throw BrowserAgentFailure("半小时里已经填过 3 次密码，先停手，免得账号被锁；请用户核对存的账号，或自己登录")
        }
        keep(login.password, group.company)
        login.spend = { [weak self] in self?.fills[name, default: []].append(.now) }
        return login
    }

    private static func companyFirst(_ url: URL?, _ group: MacBrowserRuntimeGroup) -> String? {
        url?.port == 8090 && group.company == nil ? "8090 系统的账号按公司存：先用 company 选好公司，再打开登录页" : nil
    }

    private func missing(_ url: URL?, _ group: MacBrowserRuntimeGroup, _ panel: MacBrowserPanel) -> String {
        let others = panel.siteLogins.companies(url).map { $0.isEmpty ? "没选公司" : $0 }
        return "\(group.company ?? "没选公司")的登录空间里没存过 \(url?.host ?? "这个网站") 的账号"
            + (others.isEmpty ? "" : "（\(others.joined(separator: "、"))时存过，先和用户确认该用哪家）")
            + "。请用户在 Mac 右侧网页上方点「存账号」存一次，存好再登录"
    }

    /// 读到登录页时顺带说明，工具说明还是旧版的会话也知道怎么用。
    func loginHint(_ page: ChromiumPage, _ group: MacBrowserRuntimeGroup) -> String {
        guard let panel, place(page.url, group, panel) != nil else {
            return Self.companyFirst(page.url, group) ?? "没存过这个网站的账号：执行一次 login，用户那边会出现「存账号」按钮"
        }
        return "用户存过这个网站的账号：login 传 ref=账号框、next_ref=密码框，填好再点登录；密码不会给你"
    }
}
#endif
