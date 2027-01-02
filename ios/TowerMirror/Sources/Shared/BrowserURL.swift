import Foundation

/// 地址栏可补协议/搜索；桥接与导航必须使用严格的 http(s) 白名单。
enum BrowserURL {
    static func webURL(_ text: String) -> URL? {
        guard let url = URL(string: text), let scheme = url.scheme?.lowercased(),
              ["http", "https"].contains(scheme), let host = url.host, !host.isEmpty else { return nil }
        return url
    }

    static func allows(_ url: URL) -> Bool {
        url.absoluteString == "about:blank" || webURL(url.absoluteString) != nil
    }

    static func resolve(_ input: String) -> URL? {
        let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        if text.hasPrefix("//") { return webURL("https:" + text) }
        if text.range(of: "^[a-zA-Z][a-zA-Z0-9+.-]*:", options: .regularExpression) != nil {
            // localhost:8792 与 example.com:443 是无协议地址，不是自定义 scheme。
            let hostPort = text.range(of: "^[^/:]+:[0-9]+([/?#]|$)", options: .regularExpression) != nil
            let host = webURL("https://" + text)?.host ?? ""
            if !hostPort || !(host.contains(".") || host == "localhost") { return webURL(text) }
        }
        if text.rangeOfCharacter(from: .whitespacesAndNewlines) == nil,
           let url = webURL("https://" + text), let host = url.host,
           host.contains(".") || host == "localhost" || host.contains(":") {
            return url
        }
        var search = URLComponents(string: "https://www.google.com/search")!
        search.queryItems = [URLQueryItem(name: "q", value: text)]
        return search.url
    }

    static func pane(_ url: URL?) -> String? {
        guard let url else { return nil }
        let parts = url.path.split(separator: "/", omittingEmptySubsequences: false)
        guard parts.count == 3, parts[1] == "s", !parts[2].isEmpty,
              let pane = String(parts[2]).removingPercentEncoding, !pane.contains("/") else { return nil }
        return pane
    }
}
