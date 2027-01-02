#if TOWER_CHROMIUM
import AppKit

/// 一家公司的登录空间。后台开一张空白页当通道：内核正用着的文件不能直接改，得让它自己写。
/// 只用 Network 开头的命令，它们认这张页面所在的空间；Storage 开头的不管从哪张页面发，都落在同一个默认空间，各家会混在一起。
@MainActor final class LoginSpace {
    enum Failure: Error { case closed, refused }
    private let view = TowerChromiumView(frame: NSRect(x: 0, y: 0, width: 1, height: 1))

    init(_ profile: String) { view.navigate(URL(string: "about:blank")!, profile: profile) }

    /// 带进来，再读回来核对；返回换成 Chrome 那份的网站数，和其中没带全的网站。
    func bring(_ chrome: [SiteCookie]) async throws -> (sites: Int, short: [String]) {
        let plan = LoginPlan(chrome: chrome, tower: try await cookies())
        await write(plan.write)
        let missed = plan.missed(in: try await cookies())
        // 写一条早就过期的，内核会把原来那条删掉。
        await write(plan.clear(except: missed).map { old in
            var gone = old
            gone.expires = Date(timeIntervalSince1970: 1)
            return gone
        })
        let short = plan.short(of: try await cookies())
        await save()
        return (plan.sites.count, short)
    }

    /// Tower 退出不走内核的收尾，不主动存会丢最近半分钟写的。
    func save() async { await withCheckedContinuation { done in view.saveLogins { done.resume() } } }

    /// 空间第一次打开要等内核建好；它自己 15 秒建不成就放弃。
    func cookies() async throws -> [SiteCookie] {
        let end = Date().addingTimeInterval(16)
        while Date() < end {
            if let answer = try? await send("Network.getAllCookies") {
                return (answer["cookies"] as? [[String: Any]] ?? []).compactMap(SiteCookie.init(reported:))
            }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        throw Failure.closed
    }

    func write(_ cookies: [SiteCookie]) async {
        for start in stride(from: 0, to: cookies.count, by: 100) {
            let batch = cookies[start..<min(start + 100, cookies.count)].map(\.parameters)
            if (try? await send("Network.setCookies", ["cookies": batch])) != nil { continue }
            // 有一条内核不认，整批都不收：逐条再来，只丢那一条。
            for one in batch { _ = try? await send("Network.setCookies", ["cookies": [one]]) }
        }
    }

    /// 关页面是异步的，内核收完尾才能放手，不然它会去关宿主窗口。
    func close() async {
        view.closePage()
        for _ in 0..<100 where !view.subviews.isEmpty { try? await Task.sleep(nanoseconds: 50_000_000) }
    }

    private func send(_ method: String, _ arguments: [String: Any] = [:]) async throws -> [String: Any] {
        try await withCheckedThrowingContinuation { done in
            view.loginCommand(method, arguments: arguments) { value, _ in
                if let value = value as? [String: Any] { done.resume(returning: value) } else { done.resume(throwing: Failure.refused) }
            }
        }
    }
}

/// 把 Chrome 各个身份的登录，带进各自对应公司的登录空间。
@MainActor enum LoginImport {
    struct Job { let company: String, profile: URL, space: String }
    struct Outcome { var sites = 0, short: [String] = [], failed: [String] = [] }

    /// 开空间才会启动内核，启动内核才知道锁上了没有：没锁上就不带，免得别的程序读得到。
    static func ready(_ space: String) async -> Bool {
        await LoginSpace(space).close()
        return BrowserLock.locked
    }

    /// progress 给正在带第几家；全带完、只等存好的时候给 nil。
    static func run(_ jobs: [Job], password: Data, progress: (Int?) -> Void) async -> Outcome {
        var outcome = Outcome()
        let run = UUID().uuidString.prefix(8)
        for (index, job) in jobs.enumerated() {
            progress(index + 1)
            let space = LoginSpace(job.space), profile = job.profile
            do {
                let cookies = try await Task.detached { try SiteCookie.chrome(profile, password: password) }.value
                let result = try await space.bring(cookies)
                outcome.sites += result.sites
                outcome.short += result.short
                NSLog("带 Chrome 登录 %@：第 %d 家，%d 个网站，没带全 %d 个", String(run), index + 1, result.sites, result.short.count)
            } catch {
                outcome.failed.append(job.company)
                NSLog("带 Chrome 登录 %@：第 %d 家没带成，%@", String(run), index + 1, String(describing: error))
            }
            await space.close()
        }
        // 「没写期限的登录也留着」这条设置，内核十秒才存一次。没存就退出 Tower，最后几家的这种登录下次打开就没了。
        guard outcome.failed.count < jobs.count else { return outcome }
        progress(nil)
        try? await Task.sleep(nanoseconds: 11_000_000_000)
        return outcome
    }
}
#endif
