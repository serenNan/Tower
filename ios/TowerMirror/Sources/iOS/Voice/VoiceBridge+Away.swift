import UIKit
import WebKit

/// 锁屏、切到别的 App 后接着听和说：网页会被系统挂起，它把手上的对话交过来，由 App 自己跑同一份脚本，回来再还给网页。
extension VoiceBridge {
    /// 网页要先知道是真的要走了，还是只是被别的页面盖住。
    @objc func resign() {
        host?.webView.evaluateJavaScript("window.__tnResign=true", completionHandler: nil)
        // 进了后台系统就不让开卡片了：趁现在先开，最后没走成会撤掉。静音了还在念的，念完就完了，不用开
        if away || channel != nil && !island.state.muted, host?.model.locked == false { island.start() }
    }

    /// 进后台：麦克风正开着就不停，等网页交接。返回 false 表示用不着，照旧停掉。
    func goAway() -> Bool {
        if away {                                                  // 回来还没还完又走了：接着听
            returning = false
            pocket?.tell("__tnPocketStay()")
            return true
        }
        guard channel != nil, !changing, let host, !host.model.locked, let page = host.webView.url, host.trustedMirror(page) else { return false }
        away = true
        press = nil
        round += 1
        wants = (channel == .capture, channel == .talk)
        let mine = round, grace = GraceTime()
        Task {
            defer { grace.end() }
            // 话没说完时网页会等它落定，最多二十五秒
            let limit = after(28, mine) { [weak self] in Self.log.error("锁屏后没等到网页交接，停了"); self?.quit() }
            let given = try? await host.webView.callAsyncJavaScript("return window.__tnPocket?await window.__tnPocket():null", contentWorld: .page) as? String
            limit.cancel()
            guard let given else {
                if mine == round {
                    island.end()                                    // 网页说用不着接着听：不是停了，锁屏上不留话
                    quit()
                }
                return
            }
            left = given
            guard mine == round else { if UIApplication.shared.applicationState == .active { giveBack() }; return }      // 等的时候已经回来了
            if await alive(), await start(given, page, mine) { Self.log.info("锁屏后接着听") } else if mine == round { quit() }
        }
        return true
    }

    private func after(_ seconds: Double, _ mine: Int, _ run: @escaping @MainActor () -> Void) -> Task<Void, Never> {
        Task {
            try? await Task.sleep(for: .seconds(seconds))
            if !Task.isCancelled, mine == round { run() }
        }
    }

    private func alive() async -> Bool { channel == .talk ? await talk.running() : await capture.running() }

    private func start(_ given: String, _ page: URL, _ mine: Int) async -> Bool {
        guard let base = URL(string: "/", relativeTo: page)?.absoluteURL else { return false }
        let cookies = await WKWebsiteDataStore.default().httpCookieStore.allCookies()
        let next = VoicePocket(base: base, cookies: VoicePocket.fit(cookies, base), answer: { [weak self] in await self?.answer($0) ?? ["error": "不认识的请求"] },
                               over: { [weak self] rest in
            guard let self, mine == round else { return }
            left = rest
            returning ? goHome() : quit()
        }, beforeSound: { [weak self] in self?.talk.hush() })
        guard let script = await next.fetch(), mine == round else { return false }
        pocket = next
        guard next.start(script, given: given) else { return false }
        if press == .mute { next.tell("__tnPocketMute()") }
        press = nil
        if let why = island.trouble { next.tell("__tnIsland('\(why)')") }              // 开卡片时脚本还没跑起来
        return true
    }

    /// 灵动岛和锁屏卡上的按钮。返回 false 表示卡片是上次剩下的，没有语音可管。
    func pressed(ends: Bool) -> Bool {
        guard away || island.activity != nil else { return false }
        if ends { island.end() }
        if !away {                                                                      // 只是拉下通知中心，网页还醒着
            host?.webView.evaluateJavaScript("window.__tnPress?.(\(ends))", completionHandler: nil)
        } else if let pocket { pocket.tell(ends ? "__tnPocketOver()" : "__tnPocketMute()") } else if ends {
            quit()
            press = .end                                                                // 网页还没交过来：回来时让它也停下、静音
        } else {
            press = press == nil ? .mute : nil                                          // 接手后、或者回来时再静音
            island.show(phase: press == nil ? "listening" : "muted", muted: press != nil)
        }
        return true
    }

    /// 后台不听了：放开麦克风，手上的事留着，等回来还给网页。
    func quit() {
        island.end(stopped: UIApplication.shared.applicationState == .background)
        if let rest = pocket?.end() { left = rest }
        pocket = nil
        away = false
        returning = false
        round += 1
        release()
        if UIApplication.shared.applicationState == .background { ear.tight() }
    }

    /// 回到眼前：App 这份收摊，网页接上。正说到一半的等它落定，不丢。
    @objc func back() {
        host?.webView.evaluateJavaScript("window.__tnResign=false", completionHandler: nil)
        island.end()
        island.tidy()
        guard away else { return giveBack() }
        if let pocket {
            returning = true
            pocket.tell("__tnPocketWrap()")
            _ = after(9, round) { [weak self] in if self?.returning == true { self?.goHome() } }
        } else if left != nil { goHome() } else { stay() }
    }

    func goHome() {
        quit()
        giveBack()
    }

    /// 刚走就回来，网页还没交：麦克风没停过，按网页这期间的意思摆好就接着用。
    private func stay() {
        away = false
        round += 1
        if wants.talk { if channel != .talk { warm() } } else {
            shut(.talk)
            if !wants.ear { shut(.capture) }
        }
        giveBack()
    }

    /// 网页还在就叫它接上；在后台被系统收掉、正在重载的，等它自己从存的东西里接。
    private func giveBack() {
        guard let host, let page = host.webView.url, host.trustedMirror(page) else { return }
        // 麦克风已经关了，网页可能还以为开着：先说一声，它自己重开，再把东西还它
        let closed = channel == nil ? "window.__tnSaid?.(true);window.__tnEarLost?.();" : ""
        let pressed = press.map { ";window.__tnPress?.(\($0 == .end),true)" } ?? ""
        press = nil
        guard let left else {
            host.webView.evaluateJavaScript(closed + "window.__tnUnpack?.()" + pressed, completionHandler: nil)
            return talkIfAsked()                                                          // 先接上手上的，再看是不是按着按钮进来的
        }
        self.left = nil
        // 锁屏时说过「打开某个会话、某一页」：现在去开，存着的由那一页接上
        let goTo = ((try? JSONSerialization.jsonObject(with: Data(left.utf8))) as? [String: Any])?["goTo"] as? String ?? "", opens = goTo.hasPrefix("/") && !goTo.hasPrefix("//")
        host.webView.evaluateJavaScript("""
        \(closed)(left=>{const mine=key=>key.startsWith('tower.voice.'),put=(store,rows)=>{for(const key in rows)if(mine(key))store.setItem(key,rows[key])};
        try{Object.keys(sessionStorage).filter(mine).forEach(key=>sessionStorage.removeItem(key));put(sessionStorage,left.passes||{});put(localStorage,left.kept||{})}catch{}
        if(!\(opens))window.__tnUnpack?.(1)})(\(left))\(pressed)
        """) { [weak host] _, _ in if opens { host?.model.open(path: goTo) } }
        if !opens { talkIfAsked() }
    }
}
