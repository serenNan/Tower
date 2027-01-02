import Foundation
import CoreFoundation

struct MacDropAccessContext {
    struct Match { let id: String; let url: URL }
    /// 只读快照：给导入侧做目录校验与读文件，不触碰一次性令牌。
    struct Snapshot { let document: URL?; let urls: [URL]; let capturedAt: TimeInterval }
    private(set) var document: URL?
    private(set) var pendingID: String?
    private var urls: [URL] = []
    private var capturedAt: TimeInterval = 0
    private var used = false
    private var pickerURL: URL?
    var sourceCount: Int { urls.count }

    /// 只读访问：不改 `used` / `pendingID` / `urls`，授权恢复仍可照常用一次。
    func snapshot() -> Snapshot { Snapshot(document: document, urls: urls, capturedAt: capturedAt) }

    mutating func capture(_ urls: [URL], document: URL?, now: TimeInterval) {
        self = Self()
        self.document = document
        self.urls = urls.count <= 128 && urls.allSatisfy(\.isFileURL) ? urls : []
        capturedAt = now
    }

    /// 导入用的只读绑定校验：条件与 `request` 同源，但**不**消费 `used`、不设 `pendingID`、不清空 `urls`。
    /// 因此导入失败后 `request` 仍能正常打开原文件选择回退。
    func verify(_ body: [String: Any], current: URL?, now: TimeInterval, trusted: Bool) -> Match? {
        guard trusted, let document, current == document,
              now >= capturedAt, now - capturedAt <= 30,
              Set(body.keys) == ["op", "id", "index", "name", "count"],
              body["op"] as? String == "recover", let id = Self.validID(body["id"]),
              let index = Self.integer(body["index"]), let count = Self.integer(body["count"]),
              count == urls.count, index < count,
              let name = body["name"] as? String, name.utf8.count <= 1024,
              urls[index].lastPathComponent == name else { return nil }
        return Match(id: id, url: urls[index])
    }

    mutating func request(_ body: [String: Any], current: URL?, now: TimeInterval,
                          trusted: Bool, pickerAvailable: Bool = true) -> Match? {
        guard trusted, pickerAvailable, !used, let document, current == document,
              now >= capturedAt, now - capturedAt <= 30,
              Set(body.keys) == ["op", "id", "index", "name", "count"],
              body["op"] as? String == "recover", let id = Self.validID(body["id"]),
              let index = Self.integer(body["index"]), let count = Self.integer(body["count"]),
              count == urls.count, index < count,
              let name = body["name"] as? String, name.utf8.count <= 1024,
              urls[index].lastPathComponent == name else { return nil }
        let match = Match(id: id, url: urls[index])
        urls.removeAll()
        used = true
        pendingID = id
        pickerURL = match.url
        return match
    }

    mutating func takePickerURL(current: URL?, available: Bool) -> URL? {
        guard available, pendingID != nil, current == document, let pickerURL else { return nil }
        self.pickerURL = nil
        return pickerURL
    }

    mutating func finish(_ id: String) -> Bool {
        guard pendingID == id else { return false }
        invalidate()
        return true
    }

    @discardableResult mutating func invalidate() -> String? {
        let old = pendingID
        self = Self()
        return old
    }

    static func validID(_ value: Any?) -> String? {
        guard let id = value as? String, (16...64).contains(id.utf8.count),
              id.utf8.allSatisfy({ (48...57).contains($0) || (65...90).contains($0)
                  || (97...122).contains($0) || $0 == 45 || $0 == 95 }) else { return nil }
        return id
    }

    private static func integer(_ value: Any?) -> Int? {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
              number.doubleValue.isFinite, (0...128).contains(number.doubleValue),
              number.doubleValue.rounded() == number.doubleValue else { return nil }
        return number.intValue
    }

    static func script(open: Bool, id: String) -> String? {
        guard validID(id) != nil,
              let data = try? JSONSerialization.data(withJSONObject: id, options: .fragmentsAllowed),
              let json = String(data: data, encoding: .utf8) else { return nil }
        let name = open ? "towerDropAccessOpen" : "towerDropAccessCancel"
        return "typeof window.\(name)==='function' && window.\(name)(\(json))"
    }
}

struct MacDropPickerState {
    private var ordinary: Set<UUID> = []
    var ordinaryPanelPresent: Bool { !ordinary.isEmpty }
    mutating func begin(_ id: UUID) { ordinary.insert(id) }
    mutating func finish(_ id: UUID) -> Bool { ordinary.remove(id) != nil }
    func canRecover(attachedSheet: Bool) -> Bool { ordinary.isEmpty && !attachedSheet }
}
