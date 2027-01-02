#if TOWER_CHROMIUM
import AppKit

extension MacBrowserPanel {
    /// 会话 AI 正等着登录当前这一页，而用户还没存过账号。
    var askingSiteLogin: Bool {
        guard let group = groups[currentGroupKey], let asked = group.asked else { return false }
        return asked.tab == group.state.selectedID
    }

    /// 给当前网站存、改、删一份账号。密码只进系统钥匙串，框里不显示存过的密码。没存成就带着填过的账号再开一次。
    func editSiteLogin(typed: String? = nil, problem: String = "") {
        guard let window = view.window, window.attachedSheet == nil else { return }
        guard let url = page.url, let host = url.host, let current = SiteLogins.site(url) else { showHint("先打开要登录的网站"); return }
        // 窗口开着时会话 AI 可能换公司、换网页，存到哪、收起哪条提示都以打开时为准。
        let group = currentGroup, company = group.company ?? "", site = siteLogins.find(url, company: company)
        let old = site.flatMap { siteLogins.login($0, company: company) }
        let user = NSTextField(frame: NSRect(x: 0, y: 32, width: 260, height: 24))
        let password = NSSecureTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        user.placeholderString = "账号"
        user.stringValue = typed ?? old?.user ?? ""
        password.placeholderString = old == nil ? "密码" : "密码（不改就留空）"
        user.nextKeyView = password
        let form = NSView(frame: NSRect(x: 0, y: 0, width: 260, height: 56))
        form.addSubview(user)
        form.addSubview(password)
        let alert = NSAlert()
        alert.messageText = "\(host) 的登录账号"
        alert.informativeText = "\(problem)只用在\(company.isEmpty ? "没选公司" : "「\(company)」")的登录空间，存进这台 Mac 的钥匙串。\n会话 AI 能用它登录这个网站，看不到密码。\n以后要改要删：地址栏点右键，进「公司、账号与常用站…」点钥匙。"
        alert.accessoryView = form
        alert.addButton(withTitle: "保存")
        alert.addButton(withTitle: "取消").keyEquivalent = "\u{1b}"
        if site != nil { alert.addButton(withTitle: "删除").hasDestructiveAction = true }
        alert.window.initialFirstResponder = user.stringValue.isEmpty ? user : password
        alert.beginSheetModal(for: window) { [weak self] response in
            guard let self else { return }
            // 不想存就收起提示；会话 AI 再要登录时还会出现。
            guard response != .alertSecondButtonReturn else { group.asked = nil; self.renderLoginStatus(); return }
            let name = user.stringValue.trimmingCharacters(in: .whitespaces)
            let word = password.stringValue.isEmpty ? old?.password ?? "" : password.stringValue
            let deleting = response == .alertThirdButtonReturn, place = site ?? current
            let trouble = !deleting && (name.isEmpty || word.isEmpty) ? "账号和密码都要填。"
                : self.siteLogins.save(deleting ? nil : .init(user: name, password: word), site: place, company: company) ? nil : "系统钥匙串没让写，没\(deleting ? "删掉" : "存上")。"
            if let trouble {
                DispatchQueue.main.async { self.editSiteLogin(typed: name, problem: trouble + "\n") }
                return
            }
            self.agentControl.fills["\(place) \(company)"] = nil
            self.groups.values.filter { $0.company == group.company }.forEach { $0.asked = nil }
            self.renderLoginStatus()
        }
    }
}
#endif
