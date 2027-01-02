import Foundation

/// 代填过的密码，以及怎么在文字和网址里认出它们：原样、换大小写、转义几层、首尾空格没了、连续空格被合并，都算。
/// 纯数字、纯字母和三位的容易撞上单号、普通单词，单独出现才算；再短的不管。
struct BrowserAgentMask: Equatable {
    let words: Set<String>
    private let regex: NSRegularExpression?
    /// 给页面脚本用同一套认法，不分大小写。
    var pattern: String { regex?.pattern ?? "" }

    init(_ words: Set<String> = []) {
        self.words = words.filter { $0.filter { !$0.isWhitespace }.count > 2 }
        let patterns = self.words.sorted { $0.count > $1.count }.map(Self.pattern)
        regex = patterns.isEmpty ? nil : try? NSRegularExpression(pattern: patterns.joined(separator: "|"), options: .caseInsensitive)
    }

    func adding(_ word: String) -> Self { Self(words.union([word])) }

    /// 一个字的几种写法：原样、网址里的 %22、JSON 里的 \" 和 \u0022、HTML 里的 &quot; 和 &#34;。
    private static func forms(_ scalar: Unicode.Scalar) -> String {
        let text = String(scalar), plain = NSRegularExpression.escapedPattern(for: text)
        let named = ["&": "amp", "<": "lt", ">": "gt", "\"": "quot", "'": "apos"][text].map { "|" + $0 } ?? ""
        return [(CharacterSet.alphanumerics.contains(scalar) ? "" : #"\\{0,3}"#) + plain,
                text.utf8.map { "%(?:25)*" + String(format: "%02X", $0) }.joined(),
                text.utf16.map { #"\\{1,3}u"# + String(format: "%04X", $0) }.joined(),
                "&(?:amp;)*(?:#0*\(scalar.value)|#x0*\(String(scalar.value, radix: 16))\(named));"].joined(separator: "|")
    }

    private static func pattern(_ word: String) -> String {
        let word = word.trimmingCharacters(in: .whitespacesAndNewlines)
        var body = "", spaced = false
        for scalar in word.unicodeScalars {
            let space = scalar.properties.isWhitespace
            defer { spaced = space }
            if space {
                if !spaced { body += #"(?:\s|\+|%(?:25)*20)+"# }
                continue
            }
            body += "(?:\(forms(scalar)))"
        }
        let plain = word.count == 3 || word.allSatisfy { $0.isASCII && $0.isNumber } || word.allSatisfy { $0.isASCII && $0.isLetter }
        // 前面紧挨着的是转义符号（%20、\n）也算单独出现。
        return plain ? #"(?:(?<![0-9A-Za-z])|(?<=%[0-9A-F]{2}|\\[bfnrt]|\\u[0-9A-F]{4}))\#(body)(?![0-9A-Za-z])"# : body
    }

    /// 这段字是不是密码删掉几个字剩下的：网页会截短，或者去掉符号。
    static func remains(_ text: String, of word: String) -> Bool {
        var rest = word.lowercased()[...]
        return text.lowercased().allSatisfy { letter in
            guard let at = rest.firstIndex(of: letter) else { return false }
            rest = rest[rest.index(after: at)...]
            return true
        }
    }

    func hide(_ text: String) -> String {
        guard !words.isEmpty else { return text }
        // 式子没编出来就整段不给，不能悄悄放过去。
        return regex?.stringByReplacingMatches(in: text, range: NSRange(text.startIndex..., in: text), withTemplate: "…") ?? "…"
    }

    /// 编号、文件位置、公司名不是网页给的，会话 AI 要原样用。
    private static let ours: Set<String> = ["ref", "path", "downloaded", "company", "companies"]

    /// 整份返回内容，哪一层的文字都遮。
    func hide(_ reply: [String: Any]) -> [String: Any] {
        func scrub(_ value: Any) -> Any {
            (value as? String).map { hide($0) } ?? (value as? [String: Any]).map { hide($0) } ?? (value as? [Any])?.map(scrub) ?? value
        }
        guard !words.isEmpty else { return reply }
        return Dictionary(uniqueKeysWithValues: reply.map { ($0, Self.ours.contains($0) ? $1 : scrub($1)) })
    }

    /// 网址里网站名不动，后面放在哪都遮。
    func hide(address: String) -> String {
        guard let start = address.range(of: "^[a-z]+://[^/?#]*", options: .regularExpression)?.upperBound else { return hide(address) }
        return address[..<start] + hide(String(address[start...]))
    }

    /// 存盘用的网址：带着密码就去掉参数，路径里也有就只留网站。不能换成「…」，下次打开会拿错的密码去登录。
    func bare(_ url: URL) -> URL {
        func clear(_ text: String) -> Bool { hide(address: text) == text }
        guard !clear(url.absoluteString), var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return url }
        (parts.query, parts.fragment) = (nil, nil)
        if let text = parts.string, !clear(text) { parts.path = "/" }
        return parts.url ?? url
    }
}
