import WebKit

enum TenantLoginState: Equatable {
    case idle, submitting, succeeded, failed(String)

    var failureMessage: String? {
        if case .failed(let message) = self { return message }
        return nil
    }
}

@MainActor
final class TenantLoginSession {
    static let shared = TenantLoginSession()
    private var attempted = Set<String>()
    private var states: [String: TenantLoginState] = [:]
    private var versions: [String: Int] = [:]
    private var owners: [String: UUID] = [:]

    func state(for company: String) -> TenantLoginState { states[company] ?? .idle }
    func hasAttempted(_ company: String) -> Bool { attempted.contains(company) }
    func claim(_ company: String, owner: UUID? = nil) -> Bool {
        guard attempted.insert(company).inserted else { return false }
        owners[company] = owner
        return true
    }
    func owns(_ company: String, owner: UUID) -> Bool { owners[company] == owner }
    func version(for company: String) -> Int { versions[company] ?? 0 }
    func reset(_ company: String) {
        attempted.remove(company)
        states[company] = .idle
        versions[company] = version(for: company) + 1
        owners.removeValue(forKey: company)
    }
    func set(_ state: TenantLoginState, for company: String) { states[company] = state }
}

/// 登录脚本的运行载体。WebKit 下就是 WKWebView；Chromium 下用页面适配器，
/// token 只用于注入测试里的假求值闭包，不参与真实导航。
@MainActor
struct LoginSurface {
    /// 交给可注入求值闭包的句柄；Chromium 下不对它导航。
    let token: WKWebView
    let url: () -> URL?
    let loadLogin: (URL) -> Void

    static func webKit(_ webView: WKWebView) -> LoginSurface {
        LoginSurface(token: webView, url: { webView.url },
                     loadLogin: { _ = webView.load(URLRequest(url: $0)) })
    }

    static func chromium(_ page: BrowserPage, token: WKWebView) -> LoginSurface {
        LoginSurface(token: token, url: { page.url }, loadLogin: { page.load($0) })
    }
}

/// 自动提交次数属于本次 App 运行，不随 WKWebView 或面板重建而清零。
@MainActor
final class TenantLogin {
    typealias Evaluator = @MainActor (WKWebView, String, [String: Any]) async throws -> Any?
    /// 内核无关求值：Chromium 页面走这条；设了就优先于 Evaluator。
    typealias PageEvaluator = @MainActor (String, [String: Any]) async throws -> Any?
    private let session: TenantLoginSession
    private let owner: UUID
    private let accounts: TenantAccounts
    private var task: Task<Void, Never>?
    private var generation = 0
    private var activeCompany: String?
    private var sessionVersion = 0
    private var authorization: () -> Bool = { false }
    private var didDispatchSubmit = false
    private let evaluate: Evaluator
    private var pageEvaluate: PageEvaluator?
    var onChange: (() -> Void)?

    init(accounts: TenantAccounts, session: TenantLoginSession? = nil, owner: UUID = UUID(), evaluate: Evaluator? = nil,
         pageEvaluate: PageEvaluator? = nil) {
        self.accounts = accounts
        self.pageEvaluate = pageEvaluate
        self.session = session ?? .shared
        self.owner = owner
        self.evaluate = evaluate ?? { web, script, arguments in
            try await web.callAsyncJavaScript(script, arguments: arguments, in: nil, contentWorld: .page)
        }
    }

    func state(for company: String) -> TenantLoginState { session.state(for: company) }
    func hasAttempted(_ company: String) -> Bool { session.hasAttempted(company) }

    func cancelPendingAttempt() {
        if !didDispatchSubmit { cancel() }
    }

    func cancel() {
        task?.cancel()
        task = nil
        generation += 1
        if let company = activeCompany, session.owns(company, owner: owner), session.version(for: company) == sessionVersion,
           state(for: company) == .submitting {
            fail(company, "登录结果未确认，请手动重试")
        }
        activeCompany = nil
        authorization = { false }
        didDispatchSubmit = false
    }

    /// 返回值必须透传真实导航：调用方要靠它绑定登录意图，返回 nil 会让意图永不兑付。
    @discardableResult
    func retry(in webView: WKWebView, company: String, accountIndex: Int) -> WKNavigation? {
        cancel()
        session.reset(company)
        onChange?()
        if let selected = try? accounts.loadMetadata().first(where: {
            $0.company == company && $0.index == accountIndex
        }) {
            return webView.load(URLRequest(url: selected.loginURL.appendingPathComponent("login")))
        } else {
            fail(company, "无法读取已授权的账号文件，请重新选择文件")
        }
        return nil
    }

    /// 内核无关重试：Chromium 没有 WKNavigation，靠加载态回调判断完成。
    func retry(in surface: LoginSurface, company: String, accountIndex: Int) {
        cancel()
        session.reset(company)
        onChange?()
        if let selected = try? accounts.loadMetadata().first(where: {
            $0.company == company && $0.index == accountIndex
        }) {
            surface.loadLogin(selected.loginURL.appendingPathComponent("login"))
        } else {
            fail(company, "无法读取已授权的账号文件，请重新选择文件")
        }
    }

    func attempt(in webView: WKWebView, company: String, accountIndex: Int,
                 isAuthorized: @escaping () -> Bool = { false }) {
        attempt(in: .webKit(webView), company: company, accountIndex: accountIndex, isAuthorized: isAuthorized)
    }

    func attempt(in surface: LoginSurface, company: String, accountIndex: Int,
                 isAuthorized: @escaping () -> Bool = { false }) {
        guard isAuthorized(), !session.hasAttempted(company), task == nil,
              let url = surface.url() else { return }
        let metadata: TenantAccountMetadata
        do {
            guard let selected = try accounts.loadMetadata().first(where: {
                $0.company == company && $0.index == accountIndex
            }) else { return }
            metadata = selected
        } catch {
            if isAuthorized() { fail(company, "无法读取已授权的账号文件，请重新选择文件") }
            return
        }
        guard isAuthorized(), TenantLoginPolicy.matches(url, loginURL: metadata.loginURL) else { return }
        generation += 1
        let ticket = generation
        activeCompany = company
        sessionVersion = session.version(for: company)
        authorization = isAuthorized
        didDispatchSubmit = false
        task = Task { [weak self] in
            guard let self else { return }
            await self.performAttempt(in: surface, metadata: metadata, url: url, ticket: ticket)
        }
    }

    private func performAttempt(in surface: LoginSurface, metadata: TenantAccountMetadata, url: URL, ticket: Int) async {
        let company = metadata.company
        defer {
            if generation == ticket {
                if isCurrent(ticket), session.owns(company, owner: owner), state(for: company) == .submitting {
                    fail(company, "页面发生变化，无法确认登录结果")
                }
                task = nil
                activeCompany = nil
                authorization = { false }
                didDispatchSubmit = false
            }
        }
        do {
            let initial = try await waitForForm(in: surface, url: url, ticket: ticket)
            try requireAuthorization(ticket, in: surface, url: url)
            guard initial.href == url.absoluteString,
                  TenantLoginPolicy.isLoginPage(url, hasForm: initial.hasForm) else { return }
            guard initial.hasForm else { fail(company, "找不到完整登录表单"); return }
            let submitted = try await submit(in: surface, metadata: metadata, url: url, ticket: ticket)
            guard isCurrent(ticket) else { return }
            guard handleSubmissionResult(submitted, company: company) else { return }
            try await Task.sleep(nanoseconds: 4_000_000_000)
            try await checkResult(in: surface, metadata: metadata, ticket: ticket)
        } catch is CancellationError {
            return
        } catch {
            guard isCurrent(ticket), didDispatchSubmit || authorization() else { return }
            fail(company, "无法确认登录结果，请手动重试")
        }
    }

    func handleSubmissionResult(_ submitted: Bool, company: String) -> Bool {
        guard submitted else { fail(company, "登录表单不可提交"); return false }
        return true
    }

    private func waitForForm(in surface: LoginSurface, url: URL, ticket: Int) async throws -> Probe {
        var result = try await authorizedProbe(surface, url: url, ticket: ticket)
        for _ in 0..<3 where !result.hasForm {
            try await Task.sleep(nanoseconds: 300_000_000)
            try requireAuthorization(ticket, in: surface, url: url)
            result = try await authorizedProbe(surface, url: url, ticket: ticket)
        }
        return result
    }

    private func checkResult(in surface: LoginSurface, metadata: TenantAccountMetadata, ticket: Int) async throws {
        guard isCurrent(ticket), let url = surface.url() else { return }
        guard TenantLoginPolicy.matches(url, loginURL: metadata.loginURL) else {
            fail(metadata.company, "登录页已跳转，无法确认登录结果"); return
        }
        let result = try await probe(surface)
        guard isCurrent(ticket), surface.url() == url, result.href == url.absoluteString else { return }
        if let reason = TenantLoginPolicy.failure(url: url, hasForm: result.hasForm, error: result.error) {
            fail(metadata.company, reason)
        } else {
            session.set(.succeeded, for: metadata.company)
            onChange?()
        }
    }

    private func isCurrent(_ ticket: Int) -> Bool {
        generation == ticket && !Task.isCancelled && activeCompany.map {
            session.version(for: $0) == sessionVersion
        } == true
    }

    private func fail(_ company: String, _ reason: String) {
        // 页面文案可能回显输入值；输出前只保留常规错误文案，在探测脚本中避免读取输入框值。
        guard !session.hasAttempted(company) || session.owns(company, owner: owner) else { return }
        _ = session.claim(company, owner: owner)
        session.set(.failed("\(company) 8090 登录失败：\(reason)，已停止自动登录"), for: company)
        onChange?()
    }

    private func submit(in surface: LoginSurface, metadata: TenantAccountMetadata, url: URL, ticket: Int) async throws -> Bool {
        // 凭据仅存在这个提交调用中，不跨越后面的结果等待。
        try requireAuthorization(ticket, in: surface, url: url)
        let credential = try accounts.credential(for: metadata)
        try requireAuthorization(ticket, in: surface, url: url)
        guard TenantLoginPolicy.matches(url, loginURL: credential.loginURL) else { throw CancellationError() }
        var origin = URLComponents(url: url, resolvingAgainstBaseURL: false)!
        origin.path = ""; origin.query = nil; origin.fragment = nil
        let arguments: [String: Any] = [
            "expectedURL": url.absoluteString, "expectedOrigin": origin.string!,
            "companyField": credential.companyField, "account": credential.account,
            "secret": credential.password,
        ]
        try requireAuthorization(ticket, in: surface, url: url)
        guard session.claim(metadata.company, owner: owner) else { throw CancellationError() }
        session.set(.submitting, for: metadata.company)
        // claim 与派发之间不调用可能重入的 UI；自己的结果导航不能取消已派发的 JS。
        didDispatchSubmit = true
        let result = try await runScript(TenantLoginScripts.submit, arguments, in: surface) as? Bool == true
        if isCurrent(ticket) { onChange?() }
        return result
    }

    /// 有页面级求值器就用它（Chromium），否则退回按 token 的求值器（WebKit 与测试）。
    private func runScript(_ script: String, _ arguments: [String: Any], in surface: LoginSurface) async throws -> Any? {
        if let pageEvaluate { return try await pageEvaluate(script, arguments) }
        return try await evaluate(surface.token, script, arguments)
    }

    private typealias Probe = (hasForm: Bool, error: String, href: String)

    private func requireAuthorization(_ ticket: Int, in surface: LoginSurface, url: URL) throws {
        guard isCurrent(ticket), authorization(), surface.url() == url,
              let company = activeCompany, !session.hasAttempted(company) else { throw CancellationError() }
    }

    private func authorizedProbe(_ surface: LoginSurface, url: URL, ticket: Int) async throws -> Probe {
        try requireAuthorization(ticket, in: surface, url: url)
        let result = try await probe(surface)
        try requireAuthorization(ticket, in: surface, url: url)
        guard result.href == url.absoluteString else { throw CancellationError() }
        return result
    }

    func inspectLoginPage(in webView: WKWebView, loginURL: URL) async -> Bool {
        await inspectLoginPage(in: .webKit(webView), loginURL: loginURL)
    }

    func inspectLoginPage(in surface: LoginSurface, loginURL: URL) async -> Bool {
        guard !Task.isCancelled, let url = surface.url(), TenantLoginPolicy.matches(url, loginURL: loginURL) else { return false }
        if TenantLoginPolicy.isLoginPage(url, hasForm: false) { return true }
        guard let result = try? await probe(surface), !Task.isCancelled, surface.url() == url,
              result.href == url.absoluteString else { return false }
        return result.hasForm
    }

    private func probe(_ surface: LoginSurface) async throws -> Probe {
        let result = try await runScript(TenantLoginScripts.probe, [:], in: surface) as? [String: Any]
        return (result?["hasForm"] as? Bool ?? false, result?["error"] as? String ?? "",
                result?["href"] as? String ?? "")
    }
}
