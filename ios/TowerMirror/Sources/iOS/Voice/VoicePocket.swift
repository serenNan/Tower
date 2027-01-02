import AVFoundation
import JavaScriptCore
import UIKit
import os

/// 进后台后向系统多要一会儿，把手上的事做完；到点还没完就先停，免得整个 App 被收掉。
@MainActor
final class GraceTime {
    private var id = UIBackgroundTaskIdentifier.invalid

    init(_ late: @escaping @MainActor () -> Void = {}) {
        id = UIApplication.shared.beginBackgroundTask { [weak self] in
            late()
            self?.end()
        }
    }

    func end() {
        guard id != .invalid else { return }
        UIApplication.shared.endBackgroundTask(id)
        id = .invalid
    }
}

/// 锁屏或切走后，在 App 自己的进程里接着跑网页那份语音脚本：网页进程这时会被系统挂起。
/// 逻辑全在脚本里，这里只给它四样：发请求、定时、收音听写那些消息、放一段声音。
@MainActor
final class VoicePocket {
    typealias Reply = @MainActor ([String: Any]) async -> [String: Any]
    private static let log = Logger(subsystem: "com.serennan.towermirror", category: "voice")
    private let base: URL, cookies: [HTTPCookie], web: URLSession, answer: Reply, over: @MainActor (String) -> Void, beforeSound: @MainActor () -> Void
    private var world: JSContext?
    private var player: AVAudioPlayer?, ends: Task<Void, Never>?
    private var tasks = [Int: Task<Void, Never>]()

    /// answer：收音、听写、念答案那些消息怎么办；over：脚本说不用再听了，附上要交还网页的东西。
    init(base: URL, cookies: [HTTPCookie], web: URLSession = .shared, answer: @escaping Reply, over: @escaping @MainActor (String) -> Void, beforeSound: @escaping @MainActor () -> Void = {}) {
        (self.base, self.cookies, self.web, self.answer, self.over, self.beforeSound) = (base, cookies, web, answer, over, beforeSound)
    }

    /// 这个网址该带哪些登录凭据。
    static func fit(_ cookies: [HTTPCookie], _ url: URL) -> [HTTPCookie] {
        let host = url.host ?? ""
        return cookies.filter { one in
            let domain = one.domain.hasPrefix(".") ? String(one.domain.dropFirst()) : one.domain
            return (host == domain || one.domain.hasPrefix(".") && host.hasSuffix("." + domain)) && "/voice/".hasPrefix(one.path) && (!one.isSecure || url.scheme == "https")
        }
    }

    /// 每次现取：网页改了语音，这边马上跟着变，不用重装。
    func fetch() async -> String? {
        guard let (data, response) = try? await web.data(for: request("/voice/pocket.js"), delegate: NoFileRedirect()), (response as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return String(data: data, encoding: .utf8)
    }

    private func request(_ path: String) -> URLRequest {
        var request = URLRequest(url: URL(string: path, relativeTo: base) ?? base, timeoutInterval: 30)
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.httpShouldHandleCookies = false                  // 只带网页那份登录，不掺 App 自己存的
        for (name, value) in HTTPCookie.requestHeaderFields(with: cookies) { request.setValue(value, forHTTPHeaderField: name) }
        return request
    }

    /// given：网页交过来的东西，原样给脚本。
    func start(_ script: String, given: String) -> Bool {
        guard let world = JSContext() else { return false }
        world.exceptionHandler = { _, error in Self.log.error("后台语音脚本出错：\(error?.toString() ?? "", privacy: .public)") }
        let tower = JSValue(newObjectIn: world)!
        // 脚本只在主线程上跑，这些回调也都在主线程
        let http: @convention(block) (Int, String, String, String, String, String) -> Void = { [weak self] id, method, path, headers, text, audio in
            MainActor.assumeIsolated { self?.http(id, method, path, headers, text, audio) }
        }
        let later: @convention(block) (Int, Double) -> Void = { [weak self] id, ms in MainActor.assumeIsolated { self?.later(id, ms) } }
        let post: @convention(block) (Int, String) -> Void = { [weak self] id, body in MainActor.assumeIsolated { self?.post(id, body) } }
        let sound: @convention(block) (Int, String) -> Void = { [weak self] id, audio in MainActor.assumeIsolated { self?.sound(id, audio) } }
        let quiet: @convention(block) () -> Void = { [weak self] in MainActor.assumeIsolated { self?.quiet() } }
        let over: @convention(block) (String, String) -> Void = { [weak self] why, left in
            MainActor.assumeIsolated {
                Self.log.info("后台语音停了：\(why, privacy: .public)")
                Task { self?.over(left) }                        // 脚本还在跑这一句，等它跑完再收摊
            }
        }
        for (name, block) in [("http", http as Any), ("later", later), ("post", post), ("sound", sound), ("quiet", quiet), ("over", over)] { tower.setObject(block, forKeyedSubscript: name as NSString) }
        tower.setObject(given, forKeyedSubscript: "given" as NSString)
        world.setObject(tower, forKeyedSubscript: "__tower" as NSString)
        world.setObject(world.globalObject, forKeyedSubscript: "window" as NSString)       // 和网页同一个叫法，送声音、报播完的话两边通用
        self.world = world
        world.evaluateScript(script)
        return world.exception == nil && world.objectForKeyedSubscript("__tnPocketEnd")?.isUndefined == false
    }

    /// 收音送来的一段、播完了这类：和对网页说的是同一句话。
    func tell(_ script: String) { world?.evaluateScript(script) }

    func ask(_ script: String) -> String? { world?.evaluateScript(script)?.toString() }

    /// 收摊；返回要交还网页的东西。
    func end() -> String? {
        let left = world?.objectForKeyedSubscript("__tnPocketEnd")?.call(withArguments: [])
        close()
        return left?.isString == true ? left?.toString() : nil                // 脚本没跑起来就没有东西可还
    }

    func close() {
        world = nil
        tasks.values.forEach { $0.cancel() }
        tasks = [:]
        quiet()
    }

    private func back(_ id: Int, _ result: Result<[String: Any], Error>) {
        tasks[id] = nil
        guard let call = world?.objectForKeyedSubscript("__tnBack") else { return }
        switch result {
        case .success(let data): call.call(withArguments: [id, "", data])
        case .failure(let error): call.call(withArguments: [id, error.localizedDescription.isEmpty ? "没成" : error.localizedDescription, [String: Any]()])
        }
    }

    private func http(_ id: Int, _ method: String, _ path: String, _ headers: String, _ text: String, _ audio: String) {
        guard path.hasPrefix("/voice/") else { return back(id, .failure(URLError(.badURL))) }
        var request = request(path)
        request.httpMethod = method
        for (name, value) in (try? JSONSerialization.jsonObject(with: Data(headers.utf8))) as? [String: String] ?? [:] { request.setValue(value, forHTTPHeaderField: name) }
        if method == "POST" {
            request.setValue(origin, forHTTPHeaderField: "Origin")
            request.httpBody = audio.isEmpty ? Data(text.utf8) : Data(base64Encoded: audio)
        }
        // 收摊时也在发：没念出声的结果要还回去，所以不随 close 取消，让它自己走完
        let task = Task { [weak self, web] in
            do {
                let (data, response) = try await web.data(for: request, delegate: NoFileRedirect())
                let reply = response as? HTTPURLResponse, type = reply?.value(forHTTPHeaderField: "Content-Type") ?? ""
                let words = type.contains("json")
                self?.back(id, .success(["status": reply?.statusCode ?? 0, "type": type, "text": words ? String(decoding: data, as: UTF8.self) : "", "data": words ? "" : data.base64EncodedString()]))
            } catch { self?.back(id, .failure(error)) }
        }
        guard method == "POST" else { tasks[id] = task; return }
        let grace = GraceTime { task.cancel() }
        Task { await task.value; grace.end() }
    }

    private var origin: String { "\(base.scheme ?? "http")://\(base.host ?? "")" + (base.port.map { ":\($0)" } ?? "") }

    private func later(_ id: Int, _ ms: Double) {
        tasks[id] = Task { [weak self] in
            try? await Task.sleep(for: .milliseconds(max(0, ms)))
            guard let self, !Task.isCancelled else { return }
            self.tasks[id] = nil                                 // 循环的定时会用同一个编号再排一次
            self.world?.objectForKeyedSubscript("__tnTick")?.call(withArguments: [id])
        }
    }

    private func post(_ id: Int, _ text: String) {
        let body = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] ?? [:]
        tasks[id] = Task { [weak self, answer] in self?.back(id, .success(await answer(body))) }
    }

    func stopSound() { quiet() }

    private func sound(_ id: Int, _ audio: String) {
        beforeSound()
        quiet()
        guard let data = Data(base64Encoded: audio), let player = try? AVAudioPlayer(data: data) else { return back(id, .failure(URLError(.cannotDecodeContentData))) }
        #if DEBUG
        if VoiceSample.on { player.volume = 0 }                  // 模拟器验证不出声
        #endif
        guard player.play() else { return back(id, .failure(URLError(.cannotDecodeContentData))) }
        self.player = player
        back(id, .success(["length": player.duration]))
        ends = Task { [weak self] in
            try? await Task.sleep(for: .seconds(player.duration + 0.1))
            guard !Task.isCancelled else { return }
            self?.tell("globalThis.__tnSoundEnd?.()")
        }
    }

    private func quiet() {
        ends?.cancel()
        player?.stop()
        player = nil
    }
}
