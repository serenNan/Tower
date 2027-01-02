import Foundation

/// 听出来的字靠不靠得住、怎么收拾；和电脑上那套规则一样。
enum EarText {
    static func bare(_ text: String) -> String { text.lowercased().filter { $0.isLetter || $0.isNumber } }

    /// 没听到话时千问会把提示词照着背出来：连着三个都对上就是在背。
    static func recited(_ text: String, _ names: [String]) -> Bool {
        guard names.count > 2 else { return false }
        let said = bare(text)
        return (0...names.count - 3).contains { at in
            let three = bare(names[at..<at + 3].joined())
            return !three.isEmpty && said.contains(three)
        }
    }

    /// 一段话来回念三遍以上：多半跑飞了；用户也可能真这么说，所以只重听，不直接扔。
    static func looping(_ text: String) -> Bool { bare(text).range(of: #"(.{4,40}?)\1{2}"#, options: .regularExpression) != nil }

    /// 字多得这么短的时间里说不完：肯定不是用户说的。
    static func crammed(_ text: String, _ seconds: Double) -> Bool {
        let words = try? NSRegularExpression(pattern: #"[\u4e00-\u9fff]|[a-z0-9]+"#, options: .caseInsensitive)
        return Double(words?.numberOfMatches(in: text, range: NSRange(text.startIndex..., in: text)) ?? 0) > 10 * seconds + 10
    }

    /// 偶尔会冒出繁体；中文标点后面不留空格。
    static func tidy(_ text: String) -> String {
        let simple = text.applyingTransform(StringTransform("Hant-Hans"), reverse: false) ?? text
        return simple.replacingOccurrences(of: #"([，。？！、；：]) +"#, with: "$1", options: .regularExpression).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// 给轻量模型的词表：一行一个，用斜杠隔开；汉字要一个个分开写才对得上它的字表。
    static func hotwords(_ names: [String]) -> String {
        names.map { name in
            name.map { one in
                if one.unicodeScalars.allSatisfy({ (0x4E00...0x9FFF).contains($0.value) }) { return " \(one) " }
                return one.isLetter || one.isNumber ? String(one) : " "
            }.joined().split(separator: " ").joined(separator: " ")
        }.filter { !$0.isEmpty }.joined(separator: "/")
    }
}
