import XCTest
#if os(macOS)
@testable import TowerMac
#else
@testable import TowerMirror
#endif

final class SettingsTests: XCTestCase {
    func testDefaultCandidatesPreferLocalServerOnlyOnMac() {
        #if os(macOS) || targetEnvironment(macCatalyst)
        XCTAssertEqual(Settings.parse(Settings.defaultCandidates[0])?.host, "127.0.0.1")
        #else
        XCTAssertFalse(Settings.defaultCandidates.contains { Settings.parse($0)?.host == "127.0.0.1" })
        #endif
        XCTAssertTrue(Settings.defaultCandidates.allSatisfy { Settings.parse($0) != nil })
    }

    func testConfiguredServersEmptyOrUnexpandedMeansNone() {
        for raw: Any? in [nil, 42, "", "   ", "$(TOWER_DEFAULT_SERVERS)"] {
            XCTAssertEqual(Settings.configuredServers(raw), [], "\(String(describing: raw))")
        }
        #if os(macOS) || targetEnvironment(macCatalyst)
        XCTAssertEqual(Settings.defaults(plistValue: ""), ["http://127.0.0.1:8792"])
        XCTAssertEqual(Settings.defaults(plistValue: "$(TOWER_DEFAULT_SERVERS)"), ["http://127.0.0.1:8792"])
        XCTAssertEqual(Settings.defaults(plistValue: "mac.local:8792"), ["http://127.0.0.1:8792", "http://mac.local:8792"])
        #else
        XCTAssertEqual(Settings.defaults(plistValue: ""), [])
        XCTAssertEqual(Settings.defaults(plistValue: "mac.local:8792"), ["http://mac.local:8792"])
        #endif
    }

    func testConfiguredServersParsesSpaceAndCommaSeparatedList() {
        let raw = "mac.local:8792 100.64.0.1:8792,https://my-mac.example.ts.net:8792\n$(BAD) "
        XCTAssertEqual(Settings.configuredServers(raw), [
            "http://mac.local:8792", "http://100.64.0.1:8792", "https://my-mac.example.ts.net:8792",
        ])
    }

    func testSavedAddressesSurviveAndLegacyListMigrates() {
        let defaults = ["http://mac.local:8792"], legacy = ["http://192.0.2.5:8792", "http://100.64.0.9:8792"]
        // 没存过 → 注入的默认值
        XCTAssertEqual(Settings.initialCandidates(saved: nil, defaults: defaults, legacy: legacy), defaults)
        // 存过别的 → 原样保留
        XCTAssertEqual(Settings.initialCandidates(saved: ["http://x:1"], defaults: defaults, legacy: legacy), ["http://x:1"])
        // 存的恰好是旧版默认 → 换成新默认
        XCTAssertEqual(Settings.initialCandidates(saved: legacy, defaults: defaults, legacy: legacy), defaults)
        // 没配旧版默认：什么都不迁移，哪怕存的是空数组
        XCTAssertEqual(Settings.initialCandidates(saved: [], defaults: defaults, legacy: []), [])
        XCTAssertEqual(Settings.initialCandidates(saved: legacy, defaults: defaults, legacy: []), legacy)
    }

    // MARK: 打开 App 落点

    /// 关掉重开一定落会话列表：偏好里就算存着上次那个会话，也不再拿它当启动页。
    func testDiskPathIsIgnoredOnLaunch() {
        let d = UserDefaults.standard
        let saved = d.object(forKey: "lastPath")
        defer {
            if let saved { d.set(saved, forKey: "lastPath") } else { d.removeObject(forKey: "lastPath") }
        }
        d.set("/s/w2M:pCQ", forKey: "lastPath")
        let settings = Settings()
        XCTAssertEqual(settings.lastPath, Settings.runtimePath ?? "/s")  // 盘里那个会话不参与启动落点
        XCTAssertEqual(settings.lastPath, "/s")  // 没有深链/运行参数时就是列表页
    }
    // MARK: 启动参数播种

    func testSeedServerInsertsFirstWithHttpsForTunnel() {
        XCTAssertEqual(Settings.seedCandidates(current: ["http://mac.local:8792"], seedServer: "abc-def.trycloudflare.com"),
                       ["https://abc-def.trycloudflare.com", "http://mac.local:8792"])
    }

    func testSeedServerLanAddressGetsHttp() {
        XCTAssertEqual(Settings.seedCandidates(current: ["http://a:1"], seedServer: "192.168.1.5:8792"),
                       ["http://192.168.1.5:8792", "http://a:1"])
    }

    func testSeedServerExistingMovesToFront() {
        XCTAssertEqual(Settings.seedCandidates(current: ["http://a:1", "https://x.trycloudflare.com", "http://b:2"],
                                               seedServer: "x.trycloudflare.com"),
                       ["https://x.trycloudflare.com", "http://a:1", "http://b:2"])
    }

    func testSeedServerEmptyOrInvalidKeepsCurrent() {
        let cur = ["http://a:1", "http://b:2"]
        for raw: String? in [nil, "", "   ", "http://", "$(X)"] {
            XCTAssertEqual(Settings.seedCandidates(current: cur, seedServer: raw), cur, "\(String(describing: raw))")
        }
    }

    func testSeedTokenTrimsAndIgnoresEmpty() {
        XCTAssertEqual(Settings.seedToken("  tok123\n"), "tok123")
        for raw: String? in [nil, "", "  \n"] { XCTAssertNil(Settings.seedToken(raw)) }
    }

    private func scratchDefaults() -> (UserDefaults, () -> Void) {
        let suite = "settings-menubar-" + UUID().uuidString
        let d = UserDefaults(suiteName: suite)!
        return (d, { d.removePersistentDomain(forName: suite) })
    }

    func testMenuBarEnabledDefaultsToTrueWhenNeverWritten() {
        let (d, cleanup) = scratchDefaults()
        defer { cleanup() }
        XCTAssertEqual(Settings.menuBarEnabledKey, "menuBarEnabled")
        XCTAssertTrue(Settings.menuBarEnabled(in: d))
    }

    func testMenuBarEnabledPersistsBothWays() {
        let (d, cleanup) = scratchDefaults()
        defer { cleanup() }
        Settings.setMenuBarEnabled(false, in: d, isolated: false)
        XCTAssertFalse(Settings.menuBarEnabled(in: d))
        XCTAssertEqual(d.object(forKey: Settings.menuBarEnabledKey) as? Bool, false)
        Settings.setMenuBarEnabled(true, in: d, isolated: false)
        XCTAssertTrue(Settings.menuBarEnabled(in: d))
    }

    func testMenuBarEnabledIsNotWrittenInIsolatedPreview() {
        let (d, cleanup) = scratchDefaults()
        defer { cleanup() }
        Settings.setMenuBarEnabled(false, in: d, isolated: true)
        XCTAssertNil(d.object(forKey: Settings.menuBarEnabledKey))
        XCTAssertTrue(Settings.menuBarEnabled(in: d))
    }
}
