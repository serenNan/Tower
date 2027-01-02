#if os(iOS)
import ActivityKit
import AVFoundation
import WebKit
import XCTest
@testable import TowerMirror

/// 锁屏后接着听和说：网页交接、App 自己跑脚本、回来还给网页。声音用静音样本，服务是假的，不碰真麦克风和网络。
@MainActor
final class VoiceAwayTests: XCTestCase {
    private static let script = """
    let n=0,back={};globalThis.__tnEar=()=>{n++};globalThis.__tnBack=(id,failed,data)=>{back[id]=failed||data};
    globalThis.__tnTick=id=>{back[id]='到点'};globalThis.__tnSay=()=>JSON.stringify({n,back});
    globalThis.__tnPocketEnd=()=>{__tower.http(9,'POST','/voice/told','{}','{"back":true}','');return left()};globalThis.__tnPocketWrap=()=>{wrapped=1};globalThis.__tnPocketStay=()=>{wrapped=0};globalThis.wrapped=0;
    const left=()=>JSON.stringify({passes:{'tower.voice.carry':'接着的','别的':'x'},kept:{'tower.voice.talk':'9'},goTo:''});
    const given=JSON.parse(__tower.given);
    __tower.http(1,'POST','/voice/talk',JSON.stringify({'X-Voice-Page':given.page}),'{"text":"你好"}','');
    __tower.http(2,'GET','https://example.test/x','{}','','');__tower.later(3,50);__tower.post(4,JSON.stringify({op:'open'}));__tower.post(5,JSON.stringify({op:'phase',phase:'thinking',talk:true}));
    """
    private var controller: WebViewController!

    override func setUp() async throws {
        UserDefaults.standard.set("none", forKey: "TOWER_VOICE_SAMPLE")
        URLProtocol.registerClass(FakeTower.self)
        FakeTower.asked = []
        FakeTower.script = Self.script
        let model = AppModel()
        model.settings.candidates = ["http://tower.test:8792"]
        model.locked = false
        controller = WebViewController(model: model)
        controller.loadViewIfNeeded()
        controller.webView.navigationDelegate = nil
        let cookies = controller.webView.configuration.websiteDataStore.httpCookieStore
        for (name, domain) in [("tower", "tower.test"), ("other", "example.test")] {
            await cookies.setCookie(try XCTUnwrap(HTTPCookie(properties: [.name: name, .value: "1", .domain: domain, .path: "/"])))
        }
        controller.webView.loadHTMLString("<p>页面</p>", baseURL: URL(string: "http://tower.test:8792/voice"))
        try await wait { self.controller.webView.url?.host == "tower.test" && !self.controller.webView.isLoading }
        controller.voice.pageChanged()
        _ = try await run("sessionStorage.setItem('tower.voice.carry','旧的');window.n=0;window.unpacked=0;window.__tnEar=()=>window.n++;window.__tnUnpack=()=>window.unpacked++;window.given=JSON.stringify({page:'p1'});window.__tnPocket=async()=>window.given;return ''")
    }

    override func tearDown() async throws {
        StartVoiceIntent.wish = VoiceWish()
        controller.voice.back()
        controller = nil
        URLProtocol.unregisterClass(FakeTower.self)
        UserDefaults.standard.removeObject(forKey: "TOWER_VOICE_SAMPLE")
    }

    private func run(_ script: String) async throws -> String { try await controller.webView.callAsyncJavaScript(script, contentWorld: .page) as? String ?? "" }
    private func openEar() async throws { _ = try await run("await webkit.messageHandlers.towerVoice.postMessage({op:'open'});return ''") }

    /// 换页那几秒声音攒着没送给网页，不能记成「没有声音送来」。
    func testChangingPagesIsNotNotedAsAStall() async throws {
        try? FileManager.default.removeItem(at: VoiceSignals.file)
        try await openEar()
        controller.voice.pageChanged()
        XCTAssertTrue(controller.voice.changing)
        try await Task.sleep(for: .seconds(2.5))
        controller.voice.signals.settle()
        let log = try String(contentsOf: VoiceSignals.file, encoding: .utf8)
        XCTAssertTrue(log.contains("麦克风收音"))
        XCTAssertFalse(log.contains("没有声音送来"), log)
    }

    func testGoesOnInTheAppAndComesBack() async throws {
        let voice = controller.voice
        try await openEar()
        XCTAssertEqual(voice.channel, .capture)
        XCTAssertTrue(voice.goAway())
        try await wait { voice.pocket != nil }
        let before = try await run("return String(window.n)")
        try await Task.sleep(for: .seconds(0.8))
        let after = try await run("return String(window.n)")
        XCTAssertEqual(before, after, "交接后声音不再送网页")
        let said = try XCTUnwrap(voice.pocket?.ask("__tnSay()")), told = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(said.utf8)) as? [String: Any])
        XCTAssertGreaterThan(told["n"] as? Int ?? 0, 4, "声音送到 App 里的脚本")
        let back = try XCTUnwrap(told["back"] as? [String: Any])
        XCTAssertEqual((back["1"] as? [String: Any])?["text"] as? String, "{\"ok\":true}")
        XCTAssertNotNil(back["2"] as? String, "别的网站不能去")
        XCTAssertEqual(back["3"] as? String, "到点")
        XCTAssertNil((back["4"] as? [String: Any])?["error"], "麦克风本来就开着")
        XCTAssertEqual((back["5"] as? [String: Any])?["cutin"] as? Bool, false, "后台不换通道")
        XCTAssertEqual(voice.channel, .capture)
        let talk = try XCTUnwrap(FakeTower.asked.first { $0.url?.path == "/voice/talk" })
        XCTAssertEqual(["X-Voice-Page", "Cookie", "Origin"].map { talk.value(forHTTPHeaderField: $0) }, ["p1", "tower=1", "http://tower.test:8792"])
        XCTAssertFalse(FakeTower.asked.contains { $0.url?.host == "example.test" })
        voice.back()
        XCTAssertEqual(voice.pocket?.ask("String(wrapped)"), "1", "先等手上这句落定")
        XCTAssertEqual(voice.channel, .capture)
        XCTAssertTrue(voice.goAway())
        XCTAssertEqual(voice.pocket?.ask("String(wrapped)"), "0", "又走了就接着听")
        voice.back()
        _ = voice.pocket?.ask("__tower.over('back',left());''")
        try await wait { voice.pocket == nil }
        XCTAssertNil(voice.channel, "网页自己再开麦")
        try await wait { FakeTower.asked.contains { $0.url?.path == "/voice/told" } }          // 收摊时发的也要送到
        let left = try await run("await new Promise(ok=>setTimeout(ok,200));return [sessionStorage.getItem('tower.voice.carry'),sessionStorage.getItem('别的'),localStorage.getItem('tower.voice.talk'),window.unpacked].join()")
        XCTAssertEqual(left, "接着的,,9,1")
    }

    /// 说到一半换页：麦克风不关，中间录的一次补给新页面，之后照常送；没有页面来接就关掉。
    func testTheMicrophoneStaysOnBetweenPages() async throws {
        let voice = controller.voice
        try await openEar()
        voice.pageChanged()
        XCTAssertEqual(voice.channel, .capture)
        XCTAssertFalse(voice.goAway(), "没有网页能交接")
        let before = try await run("return String(window.n)")
        try await Task.sleep(for: .milliseconds(700))
        let during = try await run("return String(window.n)")
        voice.pageChanged()                                    // 没人来接又换了一页：前面攒的还在
        XCTAssertEqual(before, during, "新页面开麦前不往里送")
        let late = try await run("const got=await webkit.messageHandlers.towerVoice.postMessage({op:'open'});return [got.keep,atob(got.late).length].join()")
        let parts = late.split(separator: ",")
        XCTAssertEqual(parts.first, "1")
        XCTAssertGreaterThan(Int(parts.last ?? "") ?? 0, 3 * VoiceChunker.bytes)
        let after = try await run("await new Promise(ok=>setTimeout(ok,500));return String(window.n>\(before))")
        XCTAssertEqual(after, "true")
        let again = try await run("return (await webkit.messageHandlers.towerVoice.postMessage({op:'open'})).late||'没有'")
        XCTAssertEqual(again, "没有", "补过一次就没了")

        voice.bridgeTime = .milliseconds(300)
        voice.pageChanged()
        try await wait { voice.channel == nil }
        voice.bridgeTime = .seconds(6)
        try await openEar()
        voice.pageChanged()
        _ = try await run("await webkit.messageHandlers.towerVoice.postMessage({op:'close'});return ''")
        XCTAssertNil(voice.channel, "旧版网页离开时会说关：照关")
    }

    /// 锁屏按钮、侧边按钮：网页在眼前就叫它听；上着锁等解锁，换了页在新页面上叫；没按过的不叫。
    func testTheButtonAsksThePageToListen() async throws {
        let voice = controller.voice, count = "return String(window.talks||0)+(window.__tnWish||'')"
        _ = try await run("window.__tnTalk=()=>{window.talks=(window.talks||0)+1};return ''")
        voice.talkIfAsked()
        var got = try await run(count)
        XCTAssertEqual(got, "0", "没按过")
        controller.model.showSettings = true
        _ = try await StartVoiceIntent().perform()
        got = try await run(count)
        XCTAssertEqual(got, "1")
        XCTAssertFalse(controller.model.showSettings, "设置页别挡着")

        StartVoiceIntent.wish = VoiceWish()
        controller.model.locked = true
        _ = try await StartVoiceIntent().perform()
        got = try await run(count)
        XCTAssertEqual(got, "1", "上着锁不听")
        controller.model.locked = false
        try await Task.sleep(for: .milliseconds(100))
        got = try await run(count)
        XCTAssertEqual(got, "2", "解锁就听")

        voice.pageChanged()
        got = try await run(count)
        XCTAssertEqual(got, "2", "叫过了，之后换页、回来都不再叫")
    }

    /// 刚从后台回来：要不要上锁、重载还没定，旧页面上不叫；后台里换的页也不算；安顿好才叫，还告诉新页面到什么时候为止。
    func testTheButtonWaitsUntilTheAppHasSettled() async throws {
        let voice = controller.voice, model = controller.model
        let talks = "return String(window.talks||0)"
        _ = try await run("window.__tnTalk=()=>{window.talks=(window.talks||0)+1};return ''")
        model.scenePhaseChanged(.background)
        _ = try await StartVoiceIntent().perform()
        voice.back()
        voice.pageChanged()
        var got = try await run(talks)
        XCTAssertEqual(got, "0", "还没算回来")
        model.state = .connecting                                                // 回来后还在找电脑：一会儿要换一页
        model.scenePhaseChanged(.active)
        try await Task.sleep(for: .milliseconds(100))
        got = try await run(talks)
        XCTAssertEqual(got, "0", "新页面还没出来")
        _ = try await run("delete window.__tnTalk;return ''")                 // 刚换的页，语音脚本还没到：留个记号给它
        voice.pageChanged()
        got = try await run("const left=window.__tnWish-Date.now();return String(left>50000&&left<=60000)")
        XCTAssertEqual(got, "true")

        _ = try await run("window.__tnTalk=()=>{window.talks=(window.talks||0)+1};return ''")
        model.arriving = true
        _ = try await StartVoiceIntent().perform()
        model.arriving = false                                                   // 离开没多久，不用重载
        try await Task.sleep(for: .milliseconds(100))
        got = try await run(talks)
        XCTAssertEqual(got, "1")

        voice.pageLost()                                                         // 网页进程被收掉：等重载出来
        _ = try await StartVoiceIntent().perform()
        got = try await run(talks)
        XCTAssertEqual(got, "1")
        voice.pageChanged()
        got = try await run(talks)
        XCTAssertEqual(got, "2")
    }

    /// 离开超过五分钟、开了面容锁：先按到按钮也得先解锁。
    func testTheButtonNeverSkipsTheLock() async throws {
        let model = controller.model
        model.settings.faceIDEnabled = true
        defer { model.settings.faceIDEnabled = false }
        _ = try await run("window.__tnTalk=()=>{window.talks=(window.talks||0)+1};return ''")
        model.scenePhaseChanged(.background, at: Date().addingTimeInterval(-301))
        _ = try await StartVoiceIntent().perform()
        controller.voice.back()
        model.scenePhaseChanged(.active)
        XCTAssertTrue(model.locked)
        controller.voice.pageChanged()
        XCTAssertNotNil(StartVoiceIntent.wish.take(), "还锁着：没叫网页，等着")
    }

    /// 锁屏后 App 还在接着听时网页重载好了：交接完照样叫得到。
    func testTheButtonWhenThePageReloadsBeforeTheAppHandsBack() async throws {
        let voice = controller.voice, model = controller.model
        try await openEar()
        XCTAssertTrue(voice.goAway())
        try await wait { voice.pocket != nil }
        model.arriving = true
        _ = try await StartVoiceIntent().perform()
        voice.pageChanged()
        XCTAssertFalse(model.arriving)
        _ = try await run("window.__tnTalk=()=>{window.talks=(window.talks||0)+1};return ''")
        voice.back()
        _ = voice.pocket?.ask("__tower.over('back',left());''")
        try await wait { voice.pocket == nil }
        let got = try await run("await new Promise(ok=>setTimeout(ok,200));return String(window.talks||0)")
        XCTAssertEqual(got, "1")
    }

    /// 锁屏后由 App 接着听，这时按按钮进来：交还给网页以后再叫。
    func testTheButtonAfterTheAppHandsBack() async throws {
        let voice = controller.voice
        _ = try await run("window.__tnTalk=()=>{window.talks=window.unpacked};return ''")
        try await openEar()
        XCTAssertTrue(voice.goAway())
        try await wait { voice.pocket != nil }
        _ = try await StartVoiceIntent().perform()
        var got = try await run("return String(window.talks)")
        XCTAssertEqual(got, "undefined")
        voice.back()
        _ = voice.pocket?.ask("__tower.over('back',left());''")
        try await wait { voice.pocket == nil }
        got = try await run("await new Promise(ok=>setTimeout(ok,200));return String(window.talks)")
        XCTAssertEqual(got, "1", "先接上手上的，再叫")
    }

    func testTheWishRunsOut() {
        let now = Date()
        var wish = VoiceWish()
        XCTAssertNil(wish.take(at: now))
        wish.make(at: now)
        XCTAssertNil(wish.take(at: now.addingTimeInterval(61)), "过了很久才好，不突然打开麦克风")
        wish.make(at: now)
        XCTAssertEqual(wish.take(at: now.addingTimeInterval(50)), now.addingTimeInterval(60))
        XCTAssertNil(wish.take(at: now.addingTimeInterval(51)), "只叫一次")
    }

    /// 网页没东西可交、取不到脚本、脚本说不用听了：都放开麦克风；网页交过来的不能丢。
    func testStopsWhenThereIsNothingToGoOnWith() async throws {
        let voice = controller.voice
        XCTAssertFalse(voice.goAway(), "没在听就不留")
        for (given, script) in [("null", Self.script), ("JSON.stringify({page:'p1',passes:{'tower.voice.carry':'交过的'}})", "没法跑的脚本 ("), ("JSON.stringify({page:'p1',passes:{'tower.voice.carry':'交过的'}})", ""),
                                ("JSON.stringify({page:'p1'})", Self.script + ";__tower.over('muted',__tnPocketEnd())")] {
            FakeTower.script = script
            _ = try await run("window.given=\(given);return ''")
            try await openEar()
            voice.resign()
            XCTAssertNotNil(voice.island.activity)
            XCTAssertTrue(voice.goAway())
            try await wait { voice.channel == nil }
            XCTAssertNil(voice.pocket)
            XCTAssertNil(voice.island.activity, "没接着听，灵动岛上不能还写着在听")
            try await wait { Activity<VoiceActivity>.activities.isEmpty }
            voice.back()
            if !script.contains("__tnPocketEnd") {
                let left = try await run("await new Promise(ok=>setTimeout(ok,200));return sessionStorage.getItem('tower.voice.carry')")
                XCTAssertEqual(left, "交过的")
            }
        }
    }

    /// 网页还在等一句话落定，人就回来了：麦克风没停过，网页这期间的开关照着补上。
    func testComingStraightBackKeepsListening() async throws {
        let voice = controller.voice
        for (op, channel) in [("{op:'phase',phase:'hearing'}", VoiceBridge.Channel.capture), ("{op:'phase',phase:'thinking',talk:true}", .talk), ("{op:'close'}", nil)] {
            _ = try await run("window.unpacked=0;window.n=0;let end;window.__tnPocket=()=>new Promise(ok=>{end=()=>ok(null)});window.__tnUnpack=()=>{window.unpacked++;end&&end()};return ''")
            try await openEar()
            XCTAssertTrue(voice.goAway())
            _ = try await run("await webkit.messageHandlers.towerVoice.postMessage(\(op));return ''")
            XCTAssertEqual(voice.channel, .capture, "在后台不换通道")
            voice.back()
            XCTAssertEqual(voice.channel, channel, op)
            let got = try await run("await new Promise(ok=>setTimeout(ok,400));return [window.unpacked,window.n>0].join()")
            XCTAssertEqual(got, "1,true")
            XCTAssertEqual(voice.channel, channel, "网页没东西可交，不能再把麦克风关掉")
            XCTAssertNil(voice.pocket)
            voice.pageChanged()
        }
    }

    /// 等网页交接的时候来电话，麦克风关了：回来要跟网页说，不然它以为还开着。
    func testTellsThePageWhenTheMicrophoneWasClosed() async throws {
        let voice = controller.voice
        _ = try await run("window.log='';window.__tnPocket=()=>new Promise(()=>{});window.__tnUnpack=()=>window.log+='接';window.__tnEarLost=()=>window.log+='断';return ''")
        try await openEar()
        XCTAssertTrue(voice.goAway())
        NotificationCenter.default.post(name: AVAudioSession.interruptionNotification, object: nil, userInfo: [AVAudioSessionInterruptionTypeKey: AVAudioSession.InterruptionType.began.rawValue])
        try await wait { voice.channel == nil }
        voice.back()
        let got = try await run("await new Promise(ok=>setTimeout(ok,200));return window.log")
        XCTAssertEqual(got, "断接")
    }

    /// 灵动岛跟着后台的语音走：走之前开好，状态和问答照着变，两个按钮不用回来就管用。
    func testIslandFollowsTheVoiceAndItsButtonsWork() async throws {
        let voice = controller.voice, island = voice.island
        FakeTower.script = Self.script + """
        ;globalThis.muted=0;globalThis.__tnPocketMute=()=>{muted++};globalThis.__tnPocketOver=()=>{__tower.over('muted',__tnPocketEnd())};
        __tower.post(6,JSON.stringify({op:'words',asked:'谁在等我',said:'论文在等你定标题'}));
        """
        voice.resign()
        XCTAssertNil(island.activity, "没开语音就不出现")
        try await openEar()
        voice.resign()
        XCTAssertNotNil(island.activity)
        voice.back()
        XCTAssertNil(island.activity, "回来就撤")
        voice.resign()
        XCTAssertTrue(voice.goAway())
        try await wait { island.activity?.content.state.said == "论文在等你定标题" }
        XCTAssertEqual(island.activity?.content.state.phase, .thinking)
        XCTAssertEqual(island.activity?.content.state.asked, "谁在等我")
        try await Task.sleep(for: .seconds(5.5))
        XCTAssertNil(island.trouble, "更新到了就不能记成没更新")
        _ = voice.pocket?.ask("__tower.post(7,JSON.stringify({op:'phase',phase:'hearing',talk:false}));''")
        try await wait { island.activity?.content.state.phase == .hearing }
        _ = voice.pocket?.ask("__tower.post(8,JSON.stringify({op:'phase',phase:'listening',talk:false}));''")
        try await Task.sleep(for: .seconds(0.6))
        XCTAssertEqual(island.activity?.content.state.phase, .hearing, "一声咳嗽，别让岛来回更新")
        try await wait { island.activity?.content.state.phase == .listening }
        XCTAssertEqual(island.activity?.content.state.said, "论文在等你定标题")
        for (id, phase) in [(9, "hearing"), (10, "listening"), (11, "thinking")] {
            _ = voice.pocket?.ask("__tower.post(\(id),JSON.stringify({op:'phase',phase:'\(phase)',talk:false}));''")
        }
        try await Task.sleep(for: .seconds(2.2))
        XCTAssertEqual(island.activity?.content.state.phase, .thinking, "晚到的「停住」不能盖掉「在想」")
        _ = try await VoiceIslandIntent(ends: false).perform()
        XCTAssertEqual(voice.pocket?.ask("String(muted)"), "1")
        XCTAssertEqual(voice.channel, .capture, "静音不放麦克风，后台放了就开不回来")
        _ = try await VoiceIslandIntent(ends: true).perform()
        try await wait { voice.channel == nil }
        XCTAssertNil(island.activity)
        XCTAssertFalse(voice.away)
    }

    /// 系统会悄悄拒收后台 App 的更新：手上要有后台时间才收，而且晚一拍。没收下就再发，展开的提醒也跟着再发；一直不收才记一笔。
    func testResendsWhatTheSystemRefused() async throws {
        let island = await freshIsland(), grace = GraceCounter()
        defer { grace.stop() }
        var alerts: [Bool] = [], refuse = 2, notes: [String] = []
        island.onTrouble = { notes.append($0) }
        island.send = { activity, content, alert in
            alerts.append(alert != nil)
            if alerts.count > refuse, grace.held > 0 { await activity.update(content, alertConfiguration: alert) }
        }
        island.start()
        island.say(asked: "谁在等我", said: "", pop: true)
        try await wait { island.activity?.content.state.asked == "谁在等我" }
        XCTAssertEqual(alerts, [true, true, true])
        try await Task.sleep(for: .seconds(0.3))
        XCTAssertNil(island.trouble)
        XCTAssertEqual(notes, ["第3次才收下"])
        XCTAssertEqual(grace.held, 0, "要来的后台时间用完就还")
        try await Task.sleep(for: .seconds(3))
        refuse = .max
        island.say(asked: "谁在等我", said: "论文", pop: true)
        try await Task.sleep(for: .seconds(1))
        island.show(phase: "speaking", muted: false)                                    // 等着重发时又有新的：只发新的，提醒不能丢
        for _ in 0..<140 where island.trouble == nil { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertEqual(island.trouble, "没更新")
        XCTAssertFalse(alerts.contains(false))
        (alerts, refuse) = ([], 0)
        island.show(phase: "listening", muted: false)
        try await wait { island.activity?.content.state.said == "论文" }
        XCTAssertEqual(alerts, [false], "过去好几秒了，不再为旧的展开")
        try await Task.sleep(for: .seconds(0.3))
        let sum = try XCTUnwrap(notes.last?.wholeMatch(of: /展开(\d+)次收下(\d+)次最慢(\d+)毫秒，收起(\d+)次/))
        XCTAssertEqual([sum.1, sum.2, sum.4], ["2", "1", "0"], "一轮完了记一笔，真机上靠它查")
        XCTAssertGreaterThan(Int(sum.3) ?? 0, 2000)
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 叫它开着：头一次弹，还开着就只换字；叫收才收，收完再叫又弹。收的那次带着提醒、内容写成过期的，系统收了旧的、不弹新的；马上补一次正常的。
    func testStaysOpenUntilToldToFold() async throws {
        let island = await freshIsland()
        var sent: [String] = [], notes: [String] = []
        island.onTrouble = { notes.append($0) }
        island.send = { activity, content, alert in
            sent.append(alert == nil ? "字" : try! XCTUnwrap(content.staleDate) < Date() ? "收" : "开")
            await activity.update(content, alertConfiguration: alert)
        }
        XCTAssertTrue(island.stays(), "这台模拟器有灵动岛、没锁屏")
        island.start()
        func say(_ asked: String, _ said: String, pop: Bool? = nil, stay: Double? = nil, _ want: [String], _ why: String = "") async throws {
            sent = []
            island.say(asked: asked, said: said, pop: pop, stay: stay)
            try await wait { sent.count >= want.count && island.activity?.content.state.asked == asked && island.activity?.content.state.said == said }
            try await Task.sleep(for: .seconds(0.4))
            XCTAssertEqual(sent, want, why + asked + said)
        }
        try await say("谁", "", pop: true, stay: 60, ["开"])
        try await say("谁在等我", "", ["字"])
        try await say("谁在等我", "论文", pop: true, stay: 25, ["字"], "还开着，不重弹")
        island.show(phase: "listening", muted: false)
        try await Task.sleep(for: .seconds(0.4))
        XCTAssertEqual(notes, [], "岛还开着，等收了再记")
        try await say("谁在等我", "论文在等你", pop: false, ["收", "字"])
        let card = try XCTUnwrap(island.activity)
        XCTAssertNil(card.content.state.folds)
        XCTAssertGreaterThan(try XCTUnwrap(card.content.staleDate), Date(timeIntervalSinceNow: 300))
        XCTAssertNotNil(notes.last?.wholeMatch(of: /展开1次收下1次最慢\d+毫秒，收起1次/), notes.joined())
        try await say("", "", pop: false, ["字"], "已经收了")
        try await say("再问", "", pop: true, stay: 60, ["开"])
        try await say("再问", "念得很久", pop: true, stay: 400, ["开"], "剩下的时间不够念")
        NotificationCenter.default.post(name: UIApplication.protectedDataWillBecomeUnavailableNotification, object: nil)
        try await Task.sleep(for: .seconds(0.1))
        try await say("再问", "锁过屏", pop: true, stay: 25, ["开"], "锁屏时岛已经收了")
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 只有灵动岛要长开：没有岛、锁着屏的，还有不会来叫收的旧脚本，都照系统默认的来，每次都弹，也不用收。哪一种都不转给手表，收起也是，不然说几句话手表就一直震。
    func testHoldsOnlyWhereThereIsAnIsland() async throws {
        let island = await freshIsland()
        var alerts: [AlertConfiguration?] = [], stays = false
        island.stays = { stays }
        island.send = { activity, content, alert in
            alerts.append(alert)
            await activity.update(content, alertConfiguration: alert)
        }
        func how(_ alert: AlertConfiguration?) throws -> [String] {
            guard let alert else { return ["不弹"] }
            let saves = try XCTUnwrap((alert as Any) as? any Encodable), all = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(saves)) as? [String: Any])
            let after = try XCTUnwrap((all["automaticDismissOption"] as? [String: [String: Any]])?["after"]?["_0"] as? Double)
            return ["\(Int(after)) 秒", all["forwardsToRemoteDevices"] as? Bool == true ? "转手表" : "不转"]
        }
        island.start()
        func say(_ said: String, _ pop: Bool, _ stay: Double?) async throws -> [String] {
            alerts = []
            island.say(asked: "谁在等我", said: said, pop: pop, stay: stay)
            try await wait { island.activity?.content.state.said == said }
            try await Task.sleep(for: .seconds(0.3))
            return try alerts.flatMap(how)
        }
        var got = try await say("没有岛", true, 60)
        XCTAssertEqual(got, ["6 秒", "不转"])
        got = try await say("没有岛，开始念", true, 25)
        XCTAssertEqual(got, ["6 秒", "不转"], "没有长开，出声时还要弹")
        got = try await say("没有岛，念完了", false, nil)
        XCTAssertEqual(got, ["不弹"])
        stays = true
        got = try await say("旧脚本", true, nil)
        XCTAssertEqual(got, ["6 秒", "不转"])
        got = try await say("旧脚本又弹", true, nil)
        XCTAssertEqual(got, ["6 秒", "不转"])
        got = try await say("有岛", true, 60)
        XCTAssertEqual(got, ["180 秒", "不转"])
        try await Task.sleep(for: .seconds(VoiceIsland.settle))
        got = try await say("", false, nil)
        XCTAssertEqual(got.filter { $0 != "不弹" }, ["6 秒", "不转"], "收起")
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 展开的更新刚发出去、回执还没到，就叫收：岛多半已经要开了，照样得收，而且等它开好再收，不然会一直开着。还没发出去的直接作废。
    func testFoldsWhatIsAlreadyOnItsWay() async throws {
        let island = await freshIsland()
        var sent: [(at: Date, what: String)] = [], refuses = false
        island.send = { activity, content, alert in
            sent.append((Date(), alert == nil ? "字" : content.state.folds == true ? "收" : "开"))
            guard !refuses else { return }
            Task {
                try? await Task.sleep(for: .milliseconds(150))
                await activity.update(content, alertConfiguration: alert)
            }
        }
        island.start()
        island.say(asked: "……", said: "", pop: true, stay: 60)
        try await Task.sleep(for: .milliseconds(70))
        island.say(asked: "", said: "", pop: false)
        try await wait { sent.count > 2 }
        XCTAssertEqual(sent.map(\.what), ["开", "收", "字"])
        XCTAssertGreaterThanOrEqual(sent[1].at.timeIntervalSince(sent[0].at), 1.4)
        try await Task.sleep(for: .seconds(0.4))
        sent = []
        island.say(asked: "……", said: "", pop: true, stay: 60)
        island.say(asked: "", said: "", pop: false)
        try await Task.sleep(for: .seconds(0.5))
        XCTAssertFalse(sent.contains { $0.what != "字" }, "还没发出去的，不弹也不用收")
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 收下了、回执慢一拍，这时又有新的：不能展开两次。
    func testDoesNotExpandTwiceWhileTheReceiptIsOnItsWay() async throws {
        let island = await freshIsland()
        var alerts: [Bool] = []
        island.send = { activity, content, alert in
            alerts.append(alert != nil)
            Task {
                try? await Task.sleep(for: .milliseconds(150))
                await activity.update(content, alertConfiguration: alert)
            }
        }
        island.start()
        island.say(asked: "谁在等我", said: "论文", pop: true, stay: 60)
        try await Task.sleep(for: .milliseconds(70))
        island.show(phase: "speaking", muted: false)
        island.say(asked: "谁在等我", said: "论文在等你", pop: true, stay: 25)
        try await wait { island.activity?.content.state.said == "论文在等你" }
        XCTAssertEqual(alerts, [true, false])
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// iOS 27 要等那一帧画好才真的展开，画好之前又来一次更新，这次展开就作废：展开后停一下，才送攒下的最新一份。没有岛的不用停，人回来了不用等。
    func testLetsTheIslandOpenBeforeTheNextUpdate() async throws {
        let island = await freshIsland()
        var sent: [(at: Date, pops: Bool, asked: String)] = [], stays = true
        island.stays = { stays }
        island.send = { activity, content, alert in
            sent.append((Date(), alert != nil, content.state.asked))
            await activity.update(content, alertConfiguration: alert)
        }
        island.show(phase: "hearing", muted: false)
        island.start()
        island.say(asked: "谁", said: "", pop: true, stay: 60)
        try await wait { island.activity?.content.state.asked == "谁" }
        for n in 0..<12 {                                         // 说着话：字和大小一直在变
            island.hear(0.9, decibels: n % 2 == 0 ? -15 : -45)
            island.say(asked: "谁在等我\(n)", said: "")
            try await Task.sleep(for: .seconds(0.1))
        }
        try await wait { sent.count > 1 }
        XCTAssertEqual(sent.map(\.pops).prefix(2), [true, false])
        XCTAssertTrue((1.4..<2.4).contains(sent[1].at.timeIntervalSince(sent[0].at)))
        XCTAssertEqual(sent[1].asked, "谁在等我11", "攒着的只送最新一份")
        island.say(asked: "", said: "", pop: false)
        try await wait { island.activity?.content.state.asked == "" && island.activity?.content.state.folds == nil }
        island.say(asked: "还问", said: "", pop: true, stay: 60)
        try await wait { island.activity?.content.state.asked == "还问" }
        island.say(asked: "还问一句", said: "")
        var back = Date()
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
        XCTAssertLessThan(Date().timeIntervalSince(back), 0.8, "回来了马上撤")
        (stays, sent) = (false, [])
        island.start()
        back = Date()
        island.say(asked: "锁着屏问", said: "", pop: true, stay: 60)
        try await wait { island.activity?.content.state.asked == "锁着屏问" }
        island.say(asked: "锁着屏问呀", said: "")
        try await wait { island.activity?.content.state.asked == "锁着屏问呀" }
        XCTAssertLessThan(Date().timeIntervalSince(back), 1.4, "没有展开可顶，不用停；上一张没等完的也不带过来")
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 光球跟着声音换大小：越响越高，停了归零；平均半秒最多一次，开口和停下不用等。
    func testPaceFollowsTheVoiceWithinItsBudget() {
        var pace = VoicePace(), now = 0, sent = 0, learns = true, highs: [Double: Int] = [:]
        func hear(_ decibels: Double, _ parts: Int) {
            for _ in 0..<parts {
                pace.hear(decibels > -90 ? 1 : 0, decibels, learns: learns)
                if let next = pace.next(after: now) { (now, sent) = (next, sent + 1) }
            }
        }
        hear(-32, 100)
        for decibels in [-42.0, -32, -22] {
            hear(decibels, 30)
            highs[decibels] = now
            hear(-99, 2)
            XCTAssertGreaterThan(now, 0, "字和字之间的空当不算停")
            hear(-99, 2)
            XCTAssertEqual(now, 0, "停下 0.4 秒内就矮下来")
            hear(-99, 20)
            hear(decibels, 1)
            XCTAssertGreaterThan(now, 0, "一开口就起来")
            hear(-99, 20)
        }
        XCTAssertGreaterThanOrEqual(highs[-42]!, 48)
        XCTAssertGreaterThan(highs[-32]!, highs[-42]! + 7)
        XCTAssertGreaterThan(highs[-22]!, highs[-32]! + 7)
        sent = 0
        for turn in 0..<20 { hear(turn % 2 == 0 ? -45 : -20, 5) }                         // 十秒里忽大忽小
        XCTAssertLessThanOrEqual(sent, 22)
        XCTAssertGreaterThan(sent, 12)
        (pace, now, learns) = (VoicePace(), 0, true)
        hear(-28, 60)
        let before = now
        learns = false
        hear(-45, 300)
        hear(-99, 10)
        learns = true
        hear(-28, 10)
        XCTAssertEqual(Double(now), Double(before), accuracy: 3, "旁人小声说了半分钟，不能把用户的平时音量带偏")
    }

    /// 说话时高低一直在变：只在「听到开口」时更新，不挤掉还没送成的展开，一轮完了记下收下几次。
    func testLoudnessReachesTheIslandWithoutCrowdingOthersOut() async throws {
        let island = await freshIsland()
        var sent: [(loud: Int?, alert: Bool)] = [], refuse = 0, notes: [String] = []
        island.onTrouble = { notes.append($0) }
        island.send = { activity, content, alert in
            sent.append((content.state.loud, alert != nil))
            if sent.count > refuse { await activity.update(content, alertConfiguration: alert) }
        }
        func talk(_ seconds: Double) async throws {
            for part in 0..<Int(seconds * 10) {
                island.hear(1, decibels: part / 6 % 2 == 0 ? -42 : -22)
                try await Task.sleep(for: .milliseconds(100))
            }
        }
        island.start()
        try await talk(1)
        XCTAssertTrue(sent.isEmpty, "吵，但没人开口")
        refuse = 2
        island.show(phase: "hearing", muted: false)
        island.say(asked: "谁在等我", said: "", pop: true)
        try await talk(7)
        XCTAssertEqual(sent.prefix(3).map(\.alert), [true, true, true], "高低在变，没收下的展开照样按原来的间隔重发")
        XCTAssertEqual(Set(sent.prefix(3).map(\.loud)).count, 1)
        XCTAssertGreaterThan(sent.count, 4, "收下以后接着跟")
        XCTAssertGreaterThan(Set(sent.compactMap(\.loud)).count, 1)
        XCTAssertFalse(sent.dropFirst(3).contains { $0.alert })
        island.show(phase: "thinking", muted: false)
        try await wait { island.activity?.content.state.phase == .thinking }
        let before = sent.count
        try await talk(1)
        XCTAssertEqual(sent.count, before, "在想的时候球不跟声音，不更新")
        island.show(phase: "listening", muted: false)
        try await wait { notes.contains { $0.hasPrefix("波纹收下") } }
        let sum = try XCTUnwrap(notes.compactMap { $0.wholeMatch(of: /波纹收下(\d+)次没收下(\d+)次最慢(\d+)毫秒/) }.first)
        XCTAssertGreaterThan(Int(sum.1) ?? 0, 1)
        XCTAssertEqual(sum.2, "0")
        XCTAssertNil(island.trouble)
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 高低没收下、正等着重发，这时进了「在想」：马上让路，不等它。
    func testLoudnessGivesWayToTheNextState() async throws {
        let island = await freshIsland()
        var refuses = false, sent = 0
        island.send = { activity, content, alert in
            sent += 1
            if !refuses { await activity.update(content, alertConfiguration: alert) }
        }
        island.start()
        island.show(phase: "hearing", muted: false)
        try await wait { island.activity?.content.state.phase == .hearing }
        try await Task.sleep(for: .seconds(0.3))
        (refuses, sent) = (true, 0)
        for decibels in [-40.0, -15] {
            island.hear(1, decibels: decibels)
            try await Task.sleep(for: .milliseconds(100))
        }
        island.show(phase: "hearing", muted: false)
        try await Task.sleep(for: .milliseconds(50))
        XCTAssertEqual(sent, 1, "又报一次开口不算新的，不打断手上那次")
        refuses = false
        let start = Date()
        island.show(phase: "thinking", muted: false)
        try await wait { island.activity?.content.state.phase == .thinking }
        XCTAssertLessThan(Date().timeIntervalSince(start), 0.5)
        XCTAssertNil(island.activity?.content.state.loud)
        XCTAssertEqual(sent, 2, "没等到重发就让了")
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 没收下的高低多半等不到最后就被「在想」顶掉，也要记上，不然真机上看不出系统拒收。
    func testCountsRefusedLoudness() async throws {
        let island = await freshIsland()
        var refuses = false, notes: [String] = []
        island.onTrouble = { notes.append($0) }
        island.send = { activity, content, alert in if !refuses { await activity.update(content, alertConfiguration: alert) } }
        island.start()
        island.show(phase: "hearing", muted: false)
        try await wait { island.activity?.content.state.phase == .hearing }
        try await Task.sleep(for: .seconds(0.3))
        refuses = true
        island.hear(1, decibels: -30)
        try await Task.sleep(for: .seconds(0.9))
        refuses = false
        island.show(phase: "thinking", muted: false)
        try await wait { island.activity?.content.state.phase == .thinking }
        island.show(phase: "listening", muted: false)
        try await wait { notes.contains { $0.hasPrefix("波纹收下0次没收下1次") } }
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 撤卡片也会被拒收：再撤，不能让它一直写着「在听」。
    func testClosesAgainWhenRefused() async throws {
        let island = await freshIsland(), grace = GraceCounter()
        defer { grace.stop() }
        var tries = 0
        island.shut = { activity, last, policy in
            tries += 1
            if tries > 2, grace.held > 0 { await activity.end(last, dismissalPolicy: policy) }
        }
        island.start()
        island.end()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
        XCTAssertEqual(tries, 3)
        try await wait { grace.held == 0 }
        island.shut = { _, _, _ in }
        island.start()
        let left = island.activity
        island.end()
        try await Task.sleep(for: .seconds(5.5))
        island.start()
        XCTAssertEqual(island.trouble, "上一张没撤掉")
        await left?.end(nil, dismissalPolicy: .immediate)
        await island.activity?.end(nil, dismissalPolicy: .immediate)
    }

    /// 网页还没交过来就点了静音：接手后照着静音。
    func testMutingBeforeTheHandover() async throws {
        let voice = controller.voice
        FakeTower.script = Self.script + ";globalThis.muted=0;globalThis.__tnPocketMute=()=>{muted++};"
        try await openEar()
        voice.resign()
        XCTAssertTrue(voice.goAway())
        XCTAssertTrue(voice.pressed(ends: false))
        _ = await voice.answer(["op": "phase", "phase": "thinking", "muted": false])
        XCTAssertEqual(voice.island.state.phase, .muted, "网页还不知道按过静音，不能把卡片改回去")
        XCTAssertTrue(voice.island.state.muted)
        try await wait { voice.pocket != nil }
        XCTAssertEqual(voice.pocket?.ask("String(muted)"), "1")
        XCTAssertNil(voice.press)
    }

    /// 网页还没交过来就点了，人又回来了：由网页照办，不能又听起来。
    func testPressingBeforeTheHandoverStillCountsAfterComingBack() async throws {
        let voice = controller.voice
        for (ends, want) in [(false, "false,true"), (true, "true,true")] {
            _ = try await run("window.pressed=[];window.__tnPress=(...how)=>window.pressed.push(how.join());let end;window.__tnPocket=()=>new Promise(ok=>{end=()=>ok(null)});window.__tnUnpack=()=>end&&end();return ''")
            try await openEar()
            voice.resign()
            XCTAssertTrue(voice.goAway())
            XCTAssertTrue(voice.pressed(ends: ends))
            if ends { XCTAssertNil(voice.channel, "结束就放开麦克风") }
            voice.back()
            let got = try await run("await new Promise(ok=>setTimeout(ok,300));return window.pressed.join('|')")
            XCTAssertEqual(got, want)
            voice.pageChanged()
        }
    }

    /// 只是拉下通知中心，网页还醒着：按钮由网页照办，卡片跟着变，不能只是卡片没了。
    func testPressingWhileThePageIsStillAwake() async throws {
        let voice = controller.voice
        _ = try await run("window.pressed=[];window.__tnPress=(...how)=>{window.pressed.push(how.join());webkit.messageHandlers.towerVoice.postMessage({op:'phase',phase:'muted',muted:true})};return ''")
        try await openEar()
        voice.resign()
        _ = try await VoiceIslandIntent(ends: false).perform()
        try await wait { voice.island.state.muted }
        XCTAssertNotNil(voice.island.activity)
        XCTAssertFalse(voice.away)
        voice.back()
        voice.resign()
        XCTAssertNil(voice.island.activity, "已经静音了，离开时什么都不出现")
        let got = try await run("return window.pressed.join('|')")
        XCTAssertEqual(got, "false")
    }

    /// App 被系统收掉后剩下的卡片：一按就撤，不会按了没反应。
    func testLeftoverCardGoesAwayWhenPressed() async throws {
        _ = try Activity.request(attributes: VoiceActivity(), content: .init(state: .init(), staleDate: nil), pushType: nil)
        try await wait { !Activity<VoiceActivity>.activities.isEmpty }
        _ = try await VoiceIslandIntent(ends: false).perform()
        try await wait { Activity<VoiceActivity>.activities.isEmpty }
    }

    /// 光球的图和动法整份随语音脚本带来，换了就让岛更新一次；有一样不对就整份不要，用原来的。
    func testBallLookComesWithTheScript() async throws {
        let real = VoiceBallLook.file, file = URL.temporaryDirectory.appending(path: UUID().uuidString)
        VoiceBallLook.file = file
        defer { VoiceBallLook.file = real; try? FileManager.default.removeItem(at: file) }
        func image(_ cells: Int, _ color: UIColor, tall: Int = 84) -> String {
            let size = CGSize(width: 84 * cells, height: tall), format = UIGraphicsImageRendererFormat()
            format.scale = 1
            return UIGraphicsImageRenderer(size: size, format: format).pngData { color.setFill(); $0.fill(CGRect(origin: .zero, size: size)) }.base64EncodedString()
        }
        func look(_ image: String, _ change: [String: [String: Any]?] = [:]) -> [String: Any] {
            var play = Dictionary(uniqueKeysWithValues: VoiceActivity.Phase.allCases.map { ($0.rawValue, ["cell": 0, "motion": "still"] as [String: Any]) })
            for (state, one) in change { play[state] = one }
            return ["op": "look", "image": image, "play": play]
        }
        let good = look(image(3, .red), ["hearing": ["cell": 1, "motion": "follow", "reach": 0.25], "speaking": ["cell": 2, "light": 1, "motion": "turn", "seconds": 1.4], "thinking": ["cell": 0, "motion": "以后才有的"]])
        let island = controller.voice.island
        var sent = 0
        island.send = { _, _, _ in sent += 1 }
        island.start()
        defer { island.end() }
        let got = await controller.voice.answer(good)
        XCTAssertNotNil(got)
        try await wait { sent > 0 }
        let kept = try XCTUnwrap(VoiceBallLook.load()), stored = try Data(contentsOf: file)
        XCTAssertEqual(kept.play["hearing"]?.moves, .follow)
        XCTAssertEqual(kept.play["speaking"].map { [$0.cell, $0.light] }, [2, 1])
        XCTAssertEqual(kept.play["speaking"]?.seconds, 1.4)
        XCTAssertEqual(kept.play["thinking"]?.moves, .still, "不认识的动法当不动")
        XCTAssertEqual(kept.rest, 0.8, accuracy: 0.001, "胀到最大正好不裁")
        XCTAssertEqual(kept.picture(2)?.width, 84)
        XCTAssertFalse(VoiceBallLook.save(good), "没换样子就不用重画")
        for (why, bad) in ["少一种状态": look(image(3, .green), ["over": nil]), "格子不在图里": look(image(3, .green), ["lost": ["cell": 3, "motion": "still"]]), "盖的格子不在图里": look(image(3, .green), ["lost": ["cell": 0, "light": 3, "motion": "still"]]),
                           "图是坏的": look("坏的"), "图不是一排格子": look(image(3, .green, tall: 85)), "幅度离谱": look(image(3, .green), ["hearing": ["cell": 1, "motion": "follow", "reach": 9]]), "没有图": ["op": "look", "play": [:]], "没有说明": ["op": "look", "image": image(3, .green)]] {
            XCTAssertFalse(VoiceBallLook.save(bad), why)
        }
        XCTAssertEqual(try Data(contentsOf: file), stored)
        XCTAssertTrue(VoiceBallLook.save(look(image(3, .red), ["hearing": ["cell": 1, "motion": "breathe", "seconds": 1.1, "reach": 0.25]])), "只换动法也算换了")
        try Data("写坏了".utf8).write(to: file)
        XCTAssertNil(VoiceBallLook.load()?.play["hearing"].flatMap { $0.cell == 1 ? $0 : nil }, "存着的坏了就不用它")
    }

    func testIslandWording() throws {
        let old = try JSONDecoder().decode(VoiceActivity.ContentState.self, from: Data(#"{"phase":"hearing","muted":false,"asked":"","said":""}"#.utf8))
        XCTAssertEqual(old.height, 1, "旧版留下的卡片没有响度，读得出，当说满")
        let states = ["opening", "listening", "hearing", "standby", "recognizing", "thinking", "speaking", "muted", "lost"].map { VoiceActivity.ContentState(phase: .init(web: $0)) }
        XCTAssertEqual(states.map(\.label), ["在听", "在听", "在听", "叫小克", "在想", "在想", "在说", "已静音", "连不上"], "读屏时念的")
        XCTAssertEqual(states.map(\.note), [nil, nil, nil, "叫小克", nil, nil, nil, "已静音", "连不上"], "在听、在想、在说只看球，不写字")
        XCTAssertEqual(VoiceActivity.ContentState(phase: .over).note, "没在听了")
        XCTAssertNotEqual(VoiceActivity.Phase(web: "hearing"), VoiceActivity.Phase(web: "listening"), "开口和停下要分得出来，球才知道什么时候胀")
        XCTAssertEqual([(.hearing, 60), (.hearing, 0), (.thinking, 60)].map { VoiceActivity.ContentState(phase: $0, loud: $1).height }, [0.6, 0, 0])
        XCTAssertEqual(VoiceActivity.ContentState.trim(String(repeating: "长", count: 300), 200).count, 200)
        XCTAssertEqual(VoiceActivity.ContentState.trim("短的", 200), "短的")
    }

    func testCookiesOnlyForThisServer() throws {
        func cookie(_ domain: String, _ more: [HTTPCookiePropertyKey: Any] = [:]) throws -> HTTPCookie {
            try XCTUnwrap(HTTPCookie(properties: [.name: "a", .value: "1", .domain: domain, .path: "/"].merging(more) { $1 }))
        }
        let url = try XCTUnwrap(URL(string: "http://a.tower.test:8792/"))
        let fit = VoicePocket.fit([try cookie("a.tower.test"), try cookie(".tower.test"), try cookie("tower.test"), try cookie("a.tower.test", [.secure: "TRUE"]), try cookie("a.tower.test", [.path: "/s"])], url)
        XCTAssertEqual(fit.map(\.domain), ["a.tower.test", ".tower.test"])
    }

    /// 刚建好时会清掉上次剩下的卡片，等它清完再开。
    private func freshIsland() async -> VoiceIsland {
        let island = VoiceIsland()
        try? await Task.sleep(for: .seconds(0.5))
        return island
    }

    private func wait(_ ready: () -> Bool) async throws {
        for _ in 0..<100 where !ready() { try await Task.sleep(for: .milliseconds(50)) }
        XCTAssertTrue(ready())
    }
}

private final class FakeTower: URLProtocol {
    nonisolated(unsafe) static var asked: [URLRequest] = [], script = ""
    override class func canInit(with request: URLRequest) -> Bool { ["tower.test", "example.test"].contains(request.url?.host) }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        Self.asked.append(request)
        let isScript = request.url?.path == "/voice/pocket.js", body = isScript ? Self.script : "{\"ok\":true}"
        let reply = HTTPURLResponse(url: request.url!, statusCode: isScript && body.isEmpty ? 503 : 200, httpVersion: nil, headerFields: ["Content-Type": isScript ? "text/javascript" : "application/json"])!
        client?.urlProtocol(self, didReceive: reply, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() {}
}

/// 数着 App 手上有几段后台时间；只认开始数以后借的，上一条测试这时才还的不算。
@MainActor
private final class GraceCounter {
    fileprivate static var ids: Set<UIBackgroundTaskIdentifier> = []
    var held: Int { Self.ids.count }

    init() {
        Self.ids = []
        Self.swap()
    }

    func stop() { Self.swap() }

    private static func swap() {
        for (real, counting) in [(#selector(UIApplication.beginBackgroundTask(expirationHandler:)), #selector(UIApplication.countedBegin(_:))), (#selector(UIApplication.endBackgroundTask(_:)), #selector(UIApplication.countedEnd(_:)))] {
            method_exchangeImplementations(class_getInstanceMethod(UIApplication.self, real)!, class_getInstanceMethod(UIApplication.self, counting)!)
        }
    }
}

private extension UIApplication {
    @objc dynamic func countedBegin(_ late: (() -> Void)?) -> UIBackgroundTaskIdentifier {
        let id = countedBegin(late)
        MainActor.assumeIsolated { _ = GraceCounter.ids.insert(id) }
        return id
    }

    @objc dynamic func countedEnd(_ id: UIBackgroundTaskIdentifier) {
        MainActor.assumeIsolated { _ = GraceCounter.ids.remove(id) }
        countedEnd(id)
    }
}
#endif
