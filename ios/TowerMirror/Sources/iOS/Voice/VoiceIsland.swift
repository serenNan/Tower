import ActivityKit
import UIKit
import os

/// 离开 Tower 后语音还在听的那段时间，灵动岛和锁屏上的卡片。只在离开前那一刻能开，回来就撤。
@MainActor
final class VoiceIsland {
    private static let log = Logger(subsystem: "com.serennan.towermirror", category: "voice")
    private(set) var state = VoiceActivity.ContentState()
    private(set) var activity: Activity<VoiceActivity>?
    /// 开不成，或重发几次系统还是没收下：系统拒收时不报错，所以自己核对，记一笔好查。
    var trouble: String? { didSet { if let trouble, trouble != oldValue { onTrouble?(trouble) } } }
    var onTrouble: ((String) -> Void)?
    /// 送一次更新、撤一次卡片；测试里换成会被拒收的。
    var send: (Activity<VoiceActivity>, ActivityContent<VoiceActivity.ContentState>, AlertConfiguration?) async -> Void = { await $0.update($1, alertConfiguration: $2) }
    var shut: (Activity<VoiceActivity>, ActivityContent<VoiceActivity.ContentState>?, ActivityUIDismissalPolicy) async -> Void = { await $0.end($1, dismissalPolicy: $2) }
    /// 发到第几次、系统收下的是第几次；要展开几回、展开过几回。
    private var stamp = 0, landed = 0, wanted = 0, popped = 0
    /// 最近一次要展开是什么时候、至少要开几秒；岛开到几时，没在开着就是过去的时间。
    private var popAt = Date(), stay: Double?, until = Date.distantPast
    /// opened：叫它长开过，还没收；folding：等着收。
    private var opened = false, folding = false
    /// 这一轮要展开几次、系统收下几次、最慢多久收下，收起几次：一轮完了记一笔，真机上有没有展开靠它查。
    private var tally = (asked: 0, kept: 0, slow: 0.0, shut: 0)
    /// 岛能不能长开着：没有灵动岛的手机弹的是横幅，锁着屏时卡片本来就摊开着，都照系统默认的来。
    var stays: () -> Bool = {
        UIApplication.shared.isProtectedDataAvailable && UIApplication.shared.connectedScenes.contains {
            // 没有公开办法问有没有灵动岛，看顶上让出多高：刘海最多 50，灵动岛 59 起
            ($0 as? UIWindowScene)?.windows.contains { max($0.safeAreaInsets.top, $0.safeAreaInsets.left) >= 55 } == true
        }
    }
    /// 光球跟着声音胀缩（日志里仍叫波纹，和以前的好比）：眼下该多大、手上那次更新送的是不是它；这一轮收下、没收下几次，最慢多久收下，真机上跟不跟得上靠它查。
    private var pace = VoicePace(), waving = false, flying = false, waves = (kept: 0, lost: 0, slow: 0.0)
    /// iOS 27 要等那一帧画好才真的展开：画好之前又来更新，这次展开就作废；这时去收，岛反而会一直开着。所以展开后停一下再送别的，攒着的一起送。
    private var opensBy = Date.distantPast
    static let settle = 1.5
    /// 自己停了的那张，锁屏上还留着几分钟。
    private var past: Activity<VoiceActivity>?
    private var work: Task<Void, Never>?, watch: [Task<Void, Never>] = [], calming: Task<Void, Never>?, dirty = false, resent = false, stuck = false

    /// 上次没来得及撤的，先清掉。
    init() { Task { await VoiceActivity.clear() } }

    func start() {
        guard activity == nil, ActivityAuthorizationInfo().areActivitiesEnabled else { return }
        tidy()
        (state, trouble, popped, resent, stuck, tally) = (.init(phase: state.phase, muted: state.muted, loud: state.loud), stuck ? "上一张没撤掉" : nil, wanted, false, false, (0, 0, 0, 0))      // 撤的时候脚本已经收掉，留到这次一起报
        (waves, opensBy, until, opened, folding) = ((0, 0, 0), .distantPast, .distantPast, false, false)
        do { activity = try Activity.request(attributes: VoiceActivity(), content: content(state), pushType: nil) } catch {
            Self.log.error("灵动岛没开成：\(error.localizedDescription, privacy: .public)")
            trouble = "没开成"
        }
        guard let activity else { return }
        watch = [Task { [weak self] in for await one in activity.contentUpdates { self?.landed = one.state.stamp ?? 0 } },
                 // 一锁屏岛就收了，解锁后要重新展开
                 Task { [weak self] in for await _ in NotificationCenter.default.notifications(named: UIApplication.protectedDataWillBecomeUnavailableNotification).map({ _ in }) { self?.until = .distantPast } },
                 // 一直没人说话也要让系统知道 App 还在
                 Task { [weak self] in
                     while (try? await Task.sleep(for: .seconds(240))) != nil { self?.push() }
                 }]
    }

    func show(phase: String, muted: Bool) {
        var next = state
        (next.phase, next.muted) = (.init(web: phase), muted)
        next.loud = next.phase != .hearing ? nil : state.phase == .hearing ? state.loud : pace.want      // 本来就在说，高低归 hear 管，不多送
        calming?.cancel()
        if ![.hearing, .thinking, .speaking].contains(next.phase), !opened { sum() }        // 岛还开着的，收起时再记
        guard activity != nil, state.phase == .hearing, next.phase == .listening else { return put(next) }
        // 关门、咳嗽也算开口，却没有下文：晚一点再停。吵的地方来回更新得太密，系统会拦，「在想」「在说」也跟着晚
        calming = Task {
            try? await Task.sleep(for: .seconds(1.5))
            guard !Task.isCancelled else { return }
            var calm = state
            (calm.phase, calm.muted, calm.loud) = (.listening, muted, nil)
            put(calm)
        }
    }

    /// 每 0.1 秒来一次，说得多响光球就胀多大。只有它变时，等手上那次更新有了结果再送，不挤别的，也不打断重发。
    func hear(_ loud: Double, decibels: Double) {
        pace.hear(loud, decibels, learns: state.phase == .hearing)
        guard state.phase == .hearing, activity != nil, !flying || dirty, let next = pace.next(after: state.loud ?? 0) else { return }
        if !dirty { waving = true }
        var louder = state
        louder.loud = next
        put(louder)
    }
    /// pop：从现在起至少 stay 秒要开着，还开着、时间也够的只换字，不重弹；false 是收起来，没送成的展开也不补了。
    /// 不给 stay 的是旧脚本，不会来叫收：照系统默认的开几秒。
    func say(asked: String, said: String, pop: Bool? = nil, stay: Double? = nil) {
        var next = state
        (next.asked, next.said) = (VoiceActivity.ContentState.trim(asked, 60), VoiceActivity.ContentState.trim(said, 200))
        let held = stay.map { stays() && until.timeIntervalSinceNow >= $0 } ?? false, opens = pop == true && (wanted > popped || !held)
        if opens {
            if wanted == popped || stay == nil { (wanted, tally.asked, popAt) = (wanted + 1, tally.asked + 1, Date()) }
            self.stay = stay
        } else if pop == false {
            (tally.asked, popped, until) = (tally.asked - wanted + popped, wanted, .distantPast)
        }
        if pop != nil { folding = pop == false && opened }
        put(next, again: opens || folding)
    }

    /// 等手上那次有了结果再记。
    private func sum() {
        let last = work, card = activity?.id
        Task {
            await last?.value
            guard activity == nil || activity?.id == card else { return }        // 已经是下一张卡片的了
            if waves.kept + waves.lost > 0 { onTrouble?("波纹收下\(waves.kept)次没收下\(waves.lost)次最慢\(Int(waves.slow * 1000))毫秒") }
            waves = (0, 0, 0)
            guard tally.asked > 0, wanted == popped else { return }        // 还欠着的，留到下一轮一起记
            onTrouble?("展开\(tally.asked)次收下\(tally.kept)次最慢\(Int(tally.slow * 1000))毫秒，收起\(tally.shut)次")
            tally = (0, 0, 0, 0)
        }
    }

    /// stopped：不是用户自己结束的，锁屏上留几分钟说一声。
    func end(stopped: Bool = false) {
        guard let activity else { return }
        self.activity = nil
        if stopped { past = activity }
        dirty = false
        watch.forEach { $0.cancel() }
        let last = work, grace = GraceTime(), final = content(.init(phase: .over))
        work = Task {
            await last?.value
            await close(activity, stopped ? final : nil, stopped ? .after(Date(timeIntervalSinceNow: 300)) : .immediate)
            grace.end()
        }
    }

    /// 人回来了、或者又要开新的：停了的那张不用再留。
    func tidy() {
        guard let past else { return }
        self.past = nil
        let last = work
        work = Task {
            await last?.value
            await close(past, nil, .immediate)
        }
    }

    /// 光球换了样子：卡片要更新一次才重画。
    func redraw() { put(state, again: true) }

    /// 没开卡片时也记着状态，要开的那一刻才写得对。
    private func put(_ next: VoiceActivity.ContentState, again: Bool = false) {
        guard again || next != state else { return }
        state = next
        if activity != nil { push() }
    }

    private func push() {
        guard !dirty else { return }
        dirty = true
        let last = work
        // 状态和文字常常一前一后到：排在一起只更新一次，也不会后发先至
        work = Task {
            await last?.value
            await wait(Self.settle + 1) { self.opensBy <= Date() || !self.dirty }
            let wave = waving, start = Date(), id = activity?.id
            (waving, flying) = (false, true)
            await deliver()
            flying = false
            guard wave else { return }
            let took = Date().timeIntervalSince(start)
            // 没收下的多半等不到最后就被新的顶掉，所以到了该重发的时候还没回执就算
            if landed == stamp { waves = (waves.kept + 1, waves.lost, max(waves.slow, took)) } else if took >= Self.patience[0], activity?.id == id { waves.lost += 1 }
        }
    }

    /// 在后台只放声音的 App，系统会悄悄拒收它的更新；手上有一段后台时间才收，而这段时间晚一拍才生效。
    /// 所以先要时间再发，没收下就再发，展开的提醒也跟着再发；等的时候有了新的，让新的先走。
    private func deliver() async {
        guard dirty, let activity else { return }
        dirty = false
        stamp += 1
        var now = state
        (now.stamp, now.folds) = (stamp, folding ? true : nil)
        let goal = wanted, folds = folding, grace = GraceTime()
        defer { grace.end() }
        for (turn, limit) in Self.patience.enumerated() {
            let pops = goal > popped
            await send(activity, content(now), pops || folds ? alert(now) : nil)
            let settled = { self.landed == now.stamp || self.activity?.id != activity.id }
            await wait(limit) { settled() || self.dirty }
            if pops || folds { await wait(0.3, for: settled) }        // 收下了、回执还在路上就换新的，会再展开一次
            if landed == now.stamp {
                if goal > popped {
                    tally = (tally.asked, tally.kept + goal - popped, max(tally.slow, Date().timeIntervalSince(popAt)), tally.shut)
                    popped = goal
                }
                if folds { folded() }
                if turn > 0, !resent {
                    resent = true
                    onTrouble?("第\(turn + 1)次才收下")
                }
                return
            }
            guard !dirty, self.activity?.id == activity.id else { return }
        }
        (popped, until) = (max(popped, goal), .distantPast)
        Self.log.error("灵动岛没更新")
        trouble = [.active, .stale].contains(activity.activityState) ? "没更新" : "卡片没了"      // 没了：多半是用户在锁屏上划掉了
    }

    /// 收好了：那次的内容写成了过期的，马上补一次正常的。
    private func folded() {
        (opened, tally.shut) = (false, tally.shut + 1)
        if folding {
            folding = false
            sum()
        }
        push()
    }

    /// 结束也会被拒收：没结束成就再来，不能让卡片一直写着「在听」。
    private func close(_ activity: Activity<VoiceActivity>, _ last: ActivityContent<VoiceActivity.ContentState>?, _ policy: ActivityUIDismissalPolicy) async {
        let gone = { [.ended, .dismissed].contains(activity.activityState) }
        for limit in Self.patience {
            await shut(activity, last, policy)
            await wait(limit, for: gone)
            if gone() { return }
        }
        Self.log.error("灵动岛没撤掉")
        stuck = true
    }

    /// 每次发出去等多久算没收下。
    private static let patience = [0.6, 1.5, 3]

    private func wait(_ limit: Double, for ready: () -> Bool) async {
        let end = Date(timeIntervalSinceNow: limit)
        while !ready(), Date() < end { try? await Task.sleep(for: .milliseconds(50)) }
    }

    /// 活着的时候隔四分钟更新一次；十分钟没动静，就是 App 已经被系统收掉了。
    /// 岛开着时要收，没有现成的办法：送一份带提醒、又已经过期的内容，系统会撤掉手上的提醒，过期的又不弹，岛就收了。
    private func content(_ state: VoiceActivity.ContentState) -> ActivityContent<VoiceActivity.ContentState> {
        .init(state: state, staleDate: Date(timeIntervalSinceNow: state.folds == true ? -1 : 600))
    }

    /// 只借它把灵动岛展开，声音给一段空的，不和念回答抢；顺手记下开到几时。
    /// 多留一截时间，收由脚本来叫；App 万一被系统收掉，岛到点也会自己收。
    private func alert(_ state: VoiceActivity.ContentState) -> AlertConfiguration {
        let usual = AlertConfiguration(title: state.folds == true ? "收起" : "语音助手", body: "\(state.said.isEmpty ? state.asked : state.said)", sound: .named("VoiceSilence.caf"))
        let plain = Self.hold(usual) ?? usual
        guard state.folds != true, stays() else { return plain }
        opensBy = Date(timeIntervalSinceNow: Self.settle)
        guard let seconds = stay.map({ $0 * 2 + 60 }) else { return plain }
        guard let long = Self.hold(plain, seconds) else {
            trouble = "开多久定不了"
            return plain
        }
        (opened, until) = (true, Date(timeIntervalSinceNow: seconds))
        return long
    }

    /// 系统默认只开 6 秒，还转给手表：说几句话手表就震几下，那边一了结这边也跟着收，常常一秒就没了。这两项苹果没写进说明，但存下来就看得到：改好再读回来。
    /// 不管开多久、是开是收、锁没锁屏，都不转手表；没给 seconds 的，开多久照系统默认。哪天系统换了样子、改不成，返回空，照默认的来。
    static func hold(_ plain: AlertConfiguration, _ seconds: Double? = nil) -> AlertConfiguration? {
        guard let saves = (plain as Any) as? any Encodable, let kind = (AlertConfiguration.self as Any) as? any Decodable.Type,
              var parts = (try? JSONSerialization.jsonObject(with: JSONEncoder().encode(saves))) as? [String: Any],
              parts["automaticDismissOption"] != nil, parts["forwardsToRemoteDevices"] != nil else { return nil }
        if let seconds { parts["automaticDismissOption"] = ["after": ["_0": seconds]] }
        parts["forwardsToRemoteDevices"] = false
        return (try? JSONDecoder().decode(kind, from: JSONSerialization.data(withJSONObject: parts))) as? AlertConfiguration
    }
}
