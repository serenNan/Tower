import Foundation

struct MacFileDropResult: Equatable {
    enum Status: String { case complete, prefix, timeout, error }
    let status: Status
    let bytes: Int
    var domain = "none"
    var code = 0

    static func failure(_ error: Error, bytes: Int = 0) -> Self {
        let error = error as NSError
        let allowed = [NSCocoaErrorDomain, NSPOSIXErrorDomain, NSOSStatusErrorDomain]
        return Self(status: .error, bytes: bytes,
                    domain: allowed.contains(error.domain) ? error.domain : "other", code: error.code)
    }
}

/// 只描述拖拽板声明了哪些通道，不读取任何内容，也不代表 payload 可读。
/// types/itemN 是声明类型（按原顺序）；img_declared 仅表示这些图片类型被声明可提供，非 payload 可读验证。
enum MacDropTypeSummary {
    static let maximumTypes = 12
    static let maximumItems = 4
    static let maximumTypesPerItem = 4
    static let maximumIdentifierLength = 128

    /// 只探测这些固定的图片类型标识，不给外部传入标识留余地。
    static let imageIdentifiers = ["public.png", "public.tiff", "public.jpeg", "public.heic",
                                   "com.compuserve.gif", "com.microsoft.bmp"]

    /// 合法短 ASCII 类型标识原样输出（便于辨认声明通道）；否则只给 invalid/long 标记，不输出原串。
    static func label(_ identifier: String) -> String {
        let scalars = identifier.unicodeScalars
        let length = scalars.count
        let plain = length > 0 && length <= maximumIdentifierLength && scalars.allSatisfy {
            $0.isASCII && (CharacterSet.alphanumerics.contains($0) || $0 == "." || $0 == "-" || $0 == "_")
        }
        return plain ? identifier : (length > maximumIdentifierLength ? "long\(length)" : "invalid\(length)")
    }

    /// board/types 保持声明原顺序；itemCount 是声明的 item 总数（可大于实际展开的条数）。
    static func line(boardTypes: [String], itemTypes: [[String]], itemCount: Int, availableImages: [String]) -> String {
        let types = boardTypes.prefix(maximumTypes).map { label($0) }.joined(separator: "|")
        let items = itemTypes.prefix(maximumItems).enumerated().map { index, list in
            let shown = list.prefix(maximumTypesPerItem).map { label($0) }.joined(separator: "|")
            let rest = list.count - min(list.count, maximumTypesPerItem)
            return "item\(index)=\(list.isEmpty ? "none" : shown + (rest > 0 ? "+\(rest)" : ""))"
        }
        let images = availableImages.prefix(imageIdentifiers.count).map { label($0) }.joined(separator: ",")
        let restTypes = boardTypes.count - min(boardTypes.count, maximumTypes)
        return "board=\(boardTypes.count) types=\(types.isEmpty ? "none" : types)"
            + " items=\(min(max(0, itemCount), 99)) \(items.isEmpty ? "item=none" : items.joined(separator: " "))"
            + " img_declared=\(images.isEmpty ? "none" : images)"
            + (restTypes > 0 ? " more=\(restTypes)" : "")
    }
}

enum MacFileDropReader {
    static let maximumBytes = 8 * 1024 * 1024

    static func read(limit: Int = maximumBytes, deadline: TimeInterval,
                     now: () -> TimeInterval = { ProcessInfo.processInfo.systemUptime },
                     chunk: (Int) throws -> Data, cleanup: () -> Void) -> MacFileDropResult {
        defer { cleanup() }
        let limit = min(max(0, limit), maximumBytes)
        var bytes = 0
        do {
            while true {
                if now() >= deadline { return MacFileDropResult(status: .timeout, bytes: bytes) }
                let data = try chunk(min(64 * 1024, limit + 1 - bytes))
                if data.isEmpty { return MacFileDropResult(status: .complete, bytes: bytes) }
                bytes += data.count
                if bytes > limit { return MacFileDropResult(status: .prefix, bytes: bytes) }
            }
        } catch { return .failure(error, bytes: bytes) }
    }
}
