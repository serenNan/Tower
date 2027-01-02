import Foundation

/// 悬浮小球放在屏幕哪里：球心离左边、上边占这块屏幕的几成（0 到 1），和网页里那颗的记法一样；另记是哪块屏幕。
struct VoiceBallPlace: Codable, Equatable {
    var x, y: Double
    var screen: String
}

/// 小窗的几何，都是屏幕坐标（原点在左下）。网页大小不变，摆在小球周围、不出屏幕；窗口只露出球，或球加上展开的框。
struct VoiceBallSpot: Equatable {
    static let page = CGSize(width: 920, height: 640)
    static let usual: CGFloat = 44, largest: CGFloat = 96
    /// 框外面留给影子的。
    static let shade: CGFloat = 40

    let center: CGPoint
    let page: CGRect
    /// 球有多大，网页量了报来。说话与悬浮动效会胀到约 1.22 倍并微微上浮，外加一圈光晕；大球小窗和顶边都要留够余白不裁切光晕。
    let ball: CGFloat
    private static func topPad(_ ball: CGFloat) -> CGFloat { max(8, ((ball - usual) * 0.42).rounded(.up) + 8) }
    private static func reach(_ ball: CGFloat) -> CGFloat { (ball * 0.61 + topPad(ball)).rounded(.up) }

    init(center: CGPoint, in screen: CGRect, ball: CGFloat = usual) {
        self.ball = ball
        // 网页会把球拦在离左右 17、上下 topPad 以内，这里先拦住，两边才对得上，大球上浮放大也不被顶边截断
        let room = screen.insetBy(dx: ball / 2 + 17, dy: ball / 2 + Self.topPad(ball))
        let at = CGPoint(x: min(max(center.x, room.minX), room.maxX).rounded(),
                         y: min(max(center.y, room.minY), room.maxY).rounded())
        let size = CGSize(width: min(Self.page.width, screen.width), height: min(Self.page.height, screen.height))
        let left = min(max(at.x - size.width / 2, screen.minX), screen.maxX - size.width)
        let bottom = min(max(at.y - size.height / 2, screen.minY), screen.maxY - size.height)
        self.center = at
        page = CGRect(origin: CGPoint(x: left.rounded(), y: bottom.rounded()), size: size)
    }

    init(place: VoiceBallPlace?, in screen: CGRect, ball: CGFloat = usual) {
        // 没拖过：屏幕上方正中，紧挨菜单栏下面，框往下展开
        let (x, y) = place.map { ($0.x, $0.y) } ?? (0.5, 0.035)
        self.init(center: CGPoint(x: screen.minX + screen.width * x, y: screen.maxY - screen.height * y), in: screen, ball: ball)
    }

    func place(in screen: CGRect, named name: String) -> VoiceBallPlace {
        VoiceBallPlace(x: (center.x - screen.minX) / screen.width, y: (screen.maxY - center.y) / screen.height, screen: name)
    }

    /// 告诉网页球心在它里面的几成处。
    var inPage: [Double] { [(center.x - page.minX) / page.width, (page.maxY - center.y) / page.height] }

    /// box：框在网页里的左、上、宽、高；没展开是 nil。resizing：右键菜单开着，球随时会被拖大，先按最大的留够，免得小窗一跳一跳。
    /// musicPadding：开启音乐律动时额外留出的透明余白，供周围小音符舒展飘散（全透明像素自动点击穿透）。
    func window(box: CGRect?, resizing: Bool = false, musicPadding: CGFloat = 0) -> CGRect {
        let reach = Self.reach(resizing ? max(ball, Self.largest) : ball) + max(0, musicPadding)
        // AppKit 会把超过菜单栏的整扇窗推低。先挪透明余量，网页按最终窗口反算偏移，球心才不会动。
        let side = min(reach * 2, page.width, page.height)
        let left = min(max(center.x - side / 2, page.minX), page.maxX - side)
        let bottom = min(max(center.y - side / 2, page.minY), page.maxY - side)
        let round = CGRect(x: left, y: bottom, width: side, height: side)
        guard let box else { return round }
        let shown = CGRect(x: page.minX + box.minX, y: page.maxY - box.maxY, width: box.width, height: box.height)
        return round.union(shown.insetBy(dx: -Self.shade, dy: -Self.shade)).intersection(page.union(round)).integral
    }
}

/// 小窗里现在是什么样：框的左、上、宽、高（没展开是 nil），球多大，有没有字等着改，右键菜单开没开。
struct VoiceBallShape: Equatable {
    var box: CGRect?
    var ball = VoiceBallSpot.usual
    var typing = false
    var menu = false
}

/// 网页发来的话：成了什么样、要打开哪一页、右键菜单里点了什么。别的一概不认。
enum VoiceBallMessage: Equatable {
    case ready(CGFloat), shape(VoiceBallShape), open(String), reset, hide

    static func parse(_ body: Any) -> VoiceBallMessage? {
        guard let body = body as? [String: Any], let op = body["op"] as? String else { return nil }
        switch op {
        case "ready": return ball(body).map { .ready($0) }
        case "reset": return .reset
        case "hide": return .hide
        case "open":
            guard let path = body["path"] as? String, path.count <= 300, path.hasPrefix("/"), !path.hasPrefix("//"),
                  !path.contains("\\"), !path.contains("..") else { return nil }
            return .open(path)
        case "box":
            guard let ball = ball(body) else { return nil }
            var shape = VoiceBallShape(ball: ball, typing: body["typing"] as? Bool == true, menu: body["menu"] as? Bool == true)
            guard let raw = body["box"] else { return .shape(shape) }
            guard let sides = (raw as? [NSNumber])?.map(\.doubleValue), sides.count == 4,
                  sides.allSatisfy({ $0.isFinite && abs($0) < 5000 }), sides[2] > 0, sides[3] > 0 else { return nil }
            shape.box = CGRect(x: sides[0], y: sides[1], width: sides[2], height: sides[3])
            return .shape(shape)
        default: return nil
        }
    }

    private static func ball(_ body: [String: Any]) -> CGFloat? {
        (body["ball"] as? NSNumber).map { CGFloat($0.doubleValue) }.flatMap { (16...160).contains($0) ? $0 : nil }
    }
}
