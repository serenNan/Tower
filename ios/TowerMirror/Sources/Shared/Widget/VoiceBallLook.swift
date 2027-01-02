#if os(iOS)
import UIKit

/// 光球长什么样、怎么动：服务端按总表（mirror_voice_look.py）做好，每次锁屏由语音脚本整份带来，存到和小组件共用的地方；没带来过的用自带那份。
/// 这里只会几种通用动法，哪种状态用哪格、怎么动都看带来的说明：改样子、改动法不用重装。
struct VoiceBallLook {
    enum Motion: String { case still, follow, breathe, turn }

    struct Play: Decodable {
        /// 底用第几格；light 是盖在上面、不跟着动的那格。
        let cell: Int
        let light: Int?
        /// 不认识的当不动。
        var moves: Motion { Motion(rawValue: motion) ?? .still }
        /// 一轮几秒；比平时最多大几成。
        let seconds, reach: Double?
        private let motion: String
    }

    let play: [String: Play]
    private let sheet: CGImage

    /// 平时占多大：各种状态一样大，胀到最大正好不裁。
    var rest: Double { 1 / (1 + (play.values.compactMap(\.reach).max() ?? 0)) }

    func picture(_ cell: Int) -> CGImage? { sheet.cropping(to: CGRect(x: cell * Self.side, y: 0, width: Self.side, height: Self.side)) }

    /// 一格 28 点、三倍清晰度。
    static let side = 84
    static var file = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: "group.com.serennan.towermirror")?.appending(path: "voice-ball-look.json")

    /// 图和说明存成一个文件，不会一新一旧。返回是不是换了新样子。
    static func save(_ body: [String: Any]) -> Bool {
        let whole = body.filter { ["image", "play"].contains($0.key) }
        guard let file, JSONSerialization.isValidJSONObject(whole), let data = try? JSONSerialization.data(withJSONObject: whole, options: .sortedKeys),
              Self(data) != nil, (try? Data(contentsOf: file)) != data else { return false }
        return (try? data.write(to: file, options: .atomic)) != nil
    }

    static func load() -> Self? {
        file.flatMap { try? Data(contentsOf: $0) }.flatMap(Self.init) ?? Bundle.main.url(forResource: "VoiceBallLook", withExtension: "json").flatMap { try? Data(contentsOf: $0) }.flatMap(Self.init)
    }

    /// 图读不出、少一种状态、用到的格子不在图里、幅度离谱，就整份不要：宁可用原来的，也不能岛上没有球。
    init?(_ data: Data) {
        struct Whole: Decodable { let image: Data, play: [String: Play] }
        guard let whole = try? JSONDecoder().decode(Whole.self, from: data), let sheet = UIImage(data: whole.image)?.cgImage, sheet.height == Self.side,
              VoiceActivity.Phase.allCases.allSatisfy({ whole.play[$0.rawValue] != nil }) else { return nil }
        let cells = 0..<sheet.width / Self.side
        guard whole.play.values.allSatisfy({ cells.contains($0.cell) && cells.contains($0.light ?? 0) && (0...1).contains($0.reach ?? 0) }) else { return nil }
        (play, self.sheet) = (whole.play, sheet)
    }
}
#endif
