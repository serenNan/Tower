import AppKit
import WebKit

/// 进出语音页时，大球和悬浮小球是同一颗：照着眼前那颗拍一张，盖在原处，连着缩放滑到另一头，再换成真的。
/// 单独一块透明小窗，只在这半秒里有，平时不占东西；拍不到、换页没成，就照没有它时那样直接换。
@MainActor
final class VoiceBallFlight {
    static let seconds = 0.45, fading = 0.15
    private var window: FloatingPanel?
    private let ball = CALayer()
    private var limit: Task<Void, Never>?
    /// 正盖着、正飞着：这期间真的那两颗先别露面。
    var busy: Bool { window != nil }
    private(set) var flying = false

    static var allowed: Bool { !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    /// 球在两头各多大、在哪（屏幕坐标），换成画面里的位置和大小。
    static func place(_ rect: CGRect, in screen: CGRect) -> CGRect { rect.offsetBy(dx: -screen.minX, dy: -screen.minY) }

    /// 盖住眼前那颗。盖不上返回 false。多久没飞要撤，由叫它的管。
    func cover(_ picture: NSImage, at rect: CGRect, round: Bool) -> Bool {
        end()
        guard let screen = Self.screen(of: rect)?.frame else { return false }
        let panel = FloatingPanel(size: screen.size)
        panel.animationBehavior = .none      // 外壳只承载球，避免系统开窗动画把起点往下推。
        panel.ignoresMouseEvents = true
        let holder = NSView(frame: CGRect(origin: .zero, size: screen.size))
        holder.wantsLayer = true
        Self.still {
            ball.removeAllAnimations()
            ball.opacity = 1
            ball.contents = picture
            ball.contentsGravity = .resizeAspectFill
            ball.anchorPoint = CGPoint(x: 0.5, y: 0.5)
            ball.bounds = CGRect(origin: .zero, size: rect.size)
            ball.position = Self.middle(Self.place(rect, in: screen))
            ball.transform = CATransform3DIdentity
            ball.cornerRadius = round ? rect.width / 2 : 0      // 语音页那颗是连底色一起拍的，裁成圆的
            ball.masksToBounds = round
            holder.layer?.addSublayer(ball)
        }
        panel.contentView = holder
        panel.setFrame(screen, display: true)
        panel.orderFrontRegardless()
        window = panel
        return true
    }

    /// 飞过去。两头不在一块屏幕上就不飞，直接到。
    func fly(to rect: CGRect, destinationFadesIn: Bool = false, landed: @escaping () -> Void, ended: @escaping () -> Void) {
        guard !flying else { return }
        guard let window, let screen = window.screen?.frame ?? Self.screen(of: rect)?.frame, screen.intersects(rect), ball.bounds.width > 0 else {
            landed()
            end()
            return ended()
        }
        limit?.cancel()
        flying = true
        let from = ball.position, to = Self.middle(Self.place(rect, in: window.frame)), scale = rect.width / ball.bounds.width
        let slide = CABasicAnimation(keyPath: "position"), size = CABasicAnimation(keyPath: "transform.scale"), both = CAAnimationGroup()
        (slide.fromValue, slide.toValue) = (NSValue(point: from), NSValue(point: to))
        (size.fromValue, size.toValue) = (1, scale)
        both.animations = [slide, size]
        both.duration = Self.seconds
        both.timingFunction = CAMediaTimingFunction(controlPoints: 0.4, 0, 0.2, 1)      // 和网页里的一样：慢慢起步，别一上来就冲过去大半
        Self.still {
            ball.position = to
            ball.transform = CATransform3DMakeScale(scale, scale, 1)
            // 终点和补间同一次提交，不能先把终点画一帧再退回起点。
            ball.add(both, forKey: "fly")
        }
        limit = Task { [weak self] in
            try? await Task.sleep(for: .seconds(Self.seconds))
            guard !Task.isCancelled else { return }
            landed()
            try? await Task.sleep(for: .milliseconds(30))      // 真的那颗先画出来，这张再淡掉：两张差一点点也看不出换
            guard !Task.isCancelled, let self else { return }
            // 返程的桌面窗在快照上方淡入；底下这张保持不透明，避免两层同时变淡露出背景。
            if !destinationFadesIn { self.fadeOut() }
            try? await Task.sleep(for: .seconds(Self.fading))
            guard !Task.isCancelled else { return }
            self.end()
            ended()
        }
    }

    private func fadeOut() {
        let fade = CABasicAnimation(keyPath: "opacity")
        (fade.fromValue, fade.toValue, fade.duration) = (1, 0, Self.fading)
        Self.still {
            ball.opacity = 0
            ball.add(fade, forKey: "fade")
        }
    }

    func end() {
        limit?.cancel()
        limit = nil
        flying = false
        window?.orderOut(nil)
        window = nil
        ball.removeFromSuperlayer()
    }

    private static func middle(_ rect: CGRect) -> CGPoint { CGPoint(x: rect.midX, y: rect.midY) }

    private static func screen(of rect: CGRect) -> NSScreen? { NSScreen.screens.first { $0.frame.contains(middle(rect)) } }

    private static func still(_ change: () -> Void) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        change()
        CATransaction.commit()
    }
}

/// 一趟换页：从点了链接到新页面真的换上来。地址一开始加载就变，比换页早几十毫秒，所以只认换上来那一刻。
struct VoiceBallTrip: Equatable {
    static let voice = "/voice"
    let id: Int
    let entering: Bool
    private(set) var arrived = false

    /// 进出语音页才算一趟；同一页里点来点去、别的页之间换都不算。
    init?(id: Int, from: String, to: String) {
        guard (from == Self.voice) != (to == Self.voice) else { return nil }
        (self.id, entering) = (id, to == Self.voice)
    }

    /// 新页面换上来了。半路改去了别处：这趟作废。
    mutating func arrive(at path: String) -> Bool {
        arrived = entering == (path == Self.voice)
        return arrived
    }
}

/// 语音页中间那颗大球：在哪、多大；先藏一下、再露出来。页面是网页那一份，旧版没有这几句就当没有球。
enum VoicePageBall {
    /// 等球摆好（刚换过来时页面还在搭），量它在页面里的左、上、宽。name：球的外框 orb，或画出来的那颗 ball（正胀着就照胀着的量）。
    /// 刚换过来的页面里球正从小放大着出来：wait 时大小照摆好的算，不照眼下的。
    static let measure = """
    for(let i=0;i<65;i++){const one=location.pathname==='/voice'&&document.getElementById(name),r=one&&one.getBoundingClientRect();
    if(r&&r.width&&(!wait||window.__tnBall?.veiled&&__tnBall.layoutReady)){
      if(wait){await new Promise(done=>requestAnimationFrame(done));if(!one.isConnected||!__tnBall.veiled)return null}
      const at=one.getBoundingClientRect(),full=wait?one.offsetWidth:at.width;
      const m=wait?new DOMMatrix(getComputedStyle(one).transform):new DOMMatrix();
      return [at.left+(at.width-full)/2-m.e,at.top+(at.height-full)/2-m.f,full]}
    if(!wait)return null;await new Promise(done=>setTimeout(done,16))}return null
    """

    static func veil(_ on: Bool) -> String { "window.__tnBall&&__tnBall.veil&&__tnBall.veil(\(on))" }

    /// 换页前告诉下一页：球正飞过去，先别露面。
    static let expect = "try{sessionStorage.setItem('tower.voice.fly',String(Date.now()))}catch(e){}"

    static let cancel = "try{sessionStorage.removeItem('tower.voice.fly')}catch(e){};" + veil(false)

    static func rect(_ value: Any?) -> CGRect? {
        guard let sides = (value as? [NSNumber])?.map(\.doubleValue), sides.count == 3,
              sides.allSatisfy({ $0.isFinite && abs($0) < 10000 }), sides[2] > 0 else { return nil }
        return CGRect(x: sides[0], y: sides[1], width: sides[2], height: sides[2])
    }
}
