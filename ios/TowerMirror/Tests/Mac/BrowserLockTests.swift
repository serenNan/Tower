#if os(macOS)
import SQLite3
import XCTest
@testable import TowerMac

final class BrowserLockTests: XCTestCase {
    private let old = BrowserCipher(password: Data("mock_password".utf8)), key = Data("own-key".utf8)
    private lazy var own = BrowserCipher(password: key)
    private var family: URL!

    override func setUpWithError() throws {
        family = FileManager.default.temporaryDirectory.appendingPathComponent("lock-\(UUID())")
        try FileManager.default.createDirectory(at: family, withIntermediateDirectories: true)
    }

    override func tearDown() { try? FileManager.default.removeItem(at: family) }

    /// 建一个登录库；每行是（网站, 值, 用哪把钥匙）。
    @discardableResult
    private func store(_ path: String, _ rows: [(String, String, BrowserCipher)]) throws -> URL {
        let file = family.appendingPathComponent(path).appendingPathComponent("Cookies")
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: file.path, contents: nil)
        let base = try XCTUnwrap(CookieFile(file, writing: true))
        XCTAssertEqual(base.run("CREATE TABLE cookies(host_key TEXT NOT NULL, encrypted_value BLOB NOT NULL)"), SQLITE_OK)
        base.run("PRAGMA secure_delete = OFF")  // 删掉的内容先留在文件空闲处，看换锁时清不清
        for (host, value, cipher) in rows + [("gone.com", "删掉的", old)] {
            base.run("INSERT INTO cookies(host_key, encrypted_value) VALUES ('\(host)', x'\(try XCTUnwrap(cipher.seal(Data(value.utf8), host: host)).map { String(format: "%02x", $0) }.joined())')")
        }
        base.run("DELETE FROM cookies WHERE host_key = 'gone.com'")
        return file
    }

    private func values(_ file: URL, _ cipher: BrowserCipher) throws -> [String?] {
        try XCTUnwrap(try XCTUnwrap(CookieFile(file)).rows("SELECT host_key, encrypted_value FROM cookies ORDER BY rowid") { row in
            cipher.open(row.data(1), host: row.text(0)).map { String(decoding: $0, as: UTF8.self) }
        })
    }

    private func spare(_ file: URL) -> Bool { FileManager.default.fileExists(atPath: file.path + ".before-lock") }

    /// 对照密文由别的工具（Python 算钥匙、openssl 加密）按 Chromium 的格式做出来。
    func testSameFormatAsChromium() {
        let hex = Array("76313034319d8c4a58fbacb3405a777baa6ab29f0abc2d1c4282baceedb854b2d5d042752b749c099fa3e1731a7487707a2d18")
        let sealed = Data(stride(from: 0, to: hex.count, by: 2).map { UInt8(String(hex[$0...$0 + 1]), radix: 16)! })
        XCTAssertEqual(old.open(sealed, host: ".example.com"), Data("héllo-1".utf8))
        XCTAssertEqual(old.seal(Data("héllo-1".utf8), host: ".example.com"), sealed)
        XCTAssertNil(old.open(sealed, host: "example.com"), "换了网站名不能认")
        XCTAssertNil(own.open(sealed, host: ".example.com"))
    }

    func testEveryStoreChangesLockAndSpareGoesNextTime() throws {
        let files = [try store("156.0.34+a/space", [("a.com", "1", old), (".b.com", "二", old)]),
                     try store("156.0.35+b/space", [("a.com", "3", old)]), try store("Default", [("c.com", "4", old)])]
        XCTAssertTrue(BrowserLock.engage(family) { self.key })
        XCTAssertEqual(try files.flatMap { try values($0, own) }, ["1", "二", "3", "4"])
        XCTAssertEqual(try files.flatMap { try values($0, old) }, [nil, nil, nil, nil], "老口令不能再解开")
        for (host, value) in [("a.com", "1"), ("gone.com", "删掉的")] {
            let sealed = try XCTUnwrap(old.seal(Data(value.utf8), host: host))
            XCTAssertNotNil(try Data(contentsOf: files[0].appendingPathExtension("before-lock")).range(of: sealed))
            XCTAssertNil(try Data(contentsOf: files[0]).range(of: sealed), "文件的空闲处也不能留着老口令锁的")
        }
        XCTAssertEqual(files.map(spare), [true, true, true], "换之前要留底")
        XCTAssertTrue(BrowserLock.engage(family) { self.key })
        XCTAssertEqual(try files.flatMap { try values($0, own) }, ["1", "二", "3", "4"])
        XCTAssertEqual(files.map(spare), [false, false, false], "留的底下次启动要删掉")
    }

    func testFinishesWhatWasLeftHalfway() throws {
        let file = try store("v/space", [("a.com", "1", own), ("b.com", "2", old)])
        XCTAssertTrue(BrowserLock.engage(family) { self.key })
        XCTAssertEqual(try values(file, own), ["1", "2"])
    }

    func testNothingMovesWhileAnotherTowerHoldsOneStore() throws {
        let free = try store("v/a", [("a.com", "1", old)]), held = try store("v/b", [("b.com", "2", old)])
        let other = try XCTUnwrap(CookieFile(held, writing: true))
        XCTAssertEqual(other.run("BEGIN EXCLUSIVE"), SQLITE_OK)
        XCTAssertFalse(BrowserLock.engage(family) { self.key })
        XCTAssertEqual(other.run("COMMIT"), SQLITE_OK)
        XCTAssertEqual(try values(free, old) + values(held, old), ["1", "2"])
        XCTAssertFalse(spare(free))
    }

    func testWithoutKeyOldLoginsStayReadable() throws {
        XCTAssertFalse(BrowserLock.engage(family) { nil }, "还没有登录时也一样：存不下比没锁更糟")
        let file = try store("v/space", [("a.com", "1", old)])
        XCTAssertFalse(BrowserLock.engage(family) { nil }, "钥匙拿不到就照旧打开，不能让登录作废")
        XCTAssertEqual(try values(file, old), ["1"])
        try FileManager.default.removeItem(at: file)
        try store("v/space", [("a.com", "1", own)])
        XCTAssertTrue(BrowserLock.engage(family) { nil }, "已经换过的不能退回老口令")
    }

    /// 只要有换过的，就不能退回老口令：换过的会一条都读不出。没换的留着原样，下次接着换。
    func testOnceChangedNeverGoesBack() throws {
        let changed = try store("v/a", [("a.com", "1", own)]), left = try store("v/b", [("b.com", "2", old)])
        XCTAssertTrue(BrowserLock.engage(family) { nil }, "取不到钥匙")
        for held in [changed, left] {
            let other = try XCTUnwrap(CookieFile(held, writing: true))
            XCTAssertEqual(other.run("BEGIN EXCLUSIVE"), SQLITE_OK)
            XCTAssertEqual(BrowserLock.engage(family) { self.key }, held == left, "被占着的那个看不了，只能凭看得到的定")
            XCTAssertEqual(other.run("COMMIT"), SQLITE_OK)
        }
        XCTAssertEqual(try values(changed, own) + values(left, old), ["1", "2"])
        XCTAssertTrue(BrowserLock.engage(family) { self.key })
        XCTAssertEqual(try values(left, own), ["2"])
    }

    /// 提交不成（多半是磁盘满）：已经换好的也要退回去，一条都不能读不出。
    func testFailedCommitPutsEverythingBack() throws {
        let files = try ["a", "b", "c"].map { try store("v/\($0)", [("\($0).com", $0, old)]) }
        XCTAssertFalse(BrowserLock.engage(family, commit: failing(at: 2)) { self.key })
        XCTAssertEqual(try files.flatMap { try values($0, old) }, ["a", "b", "c"])
        XCTAssertTrue(BrowserLock.engage(family) { self.key })
        XCTAssertEqual(try files.flatMap { try values($0, own) }, ["a", "b", "c"])
    }

    func testFailedCommitAfterAnEarlierChangeGoesOnNextTime() throws {
        let before = try store("v/a", [("a.com", "1", own)]), rest = try ["b", "c"].map { try store("v/\($0)", [("\($0).com", $0, old)]) }
        XCTAssertTrue(BrowserLock.engage(family, commit: failing(at: 2)) { self.key })
        XCTAssertEqual(try values(before, own), ["1"])
        XCTAssertEqual(try rest.flatMap { try values($0, own) }.compactMap { $0 }.count, 1, "已经换好的不用退")
        XCTAssertEqual(try rest.map { try values($0, own)[0] ?? values($0, old)[0] }, ["b", "c"])
        XCTAssertTrue(BrowserLock.engage(family) { self.key })
        XCTAssertEqual(try rest.flatMap { try values($0, own) }, ["b", "c"])
    }

    /// 第几次提交装作磁盘满了。
    private func failing(at bad: Int) -> (CookieFile) -> Int32 {
        var count = 0
        return { base in
            count += 1
            return count == bad ? SQLITE_FULL : base.run("COMMIT")
        }
    }

    func testUnreadableRowsAndBrokenFilesAreLeftAlone() throws {
        let file = try store("v/space", [("a.com", "1", old), ("b.com", "2", BrowserCipher(password: Data("别人的".utf8)))])
        let broken = family.appendingPathComponent("v/broken/Cookies")
        try FileManager.default.createDirectory(at: broken.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("不是数据库".utf8).write(to: broken)
        let blank = family.appendingPathComponent("v/blank/Cookies")
        try FileManager.default.createDirectory(at: blank.deletingLastPathComponent(), withIntermediateDirectories: true)
        for file in [broken, blank] { try Data("留的底".utf8).write(to: file.appendingPathExtension("before-lock")) }
        FileManager.default.createFile(atPath: blank.path, contents: nil)
        XCTAssertTrue(BrowserLock.engage(family) { self.key })
        XCTAssertEqual([broken, blank].map(spare), [true, true], "读不出来的，底不能删")
        XCTAssertEqual(try values(file, own), ["1", nil])
        XCTAssertEqual(try Data(contentsOf: broken), Data("不是数据库".utf8))
    }

    /// 没经过构建脚本的包（单测、调试壳）内核里还是老名字，绝不能换锁。
    func testPlainBuildNeverEngages() throws {
        let file = try store("v/space", [("a.com", "1", old)])
        XCTAssertFalse(BrowserLock.engage(family))
        XCTAssertEqual(try values(file, old), ["1"])
    }
}
#endif
