import AppKit
import SwiftUI
import WebKit

/// 用内容约束限制外框尺寸（Auto Layout 会忽略 NSWindow.minSize），并配置无黑框沉浸式标题栏。
struct MacWindow: NSViewRepresentable {
    static let minimumContentWidth: CGFloat = 400
    static let minimumWindowHeight: CGFloat = 600
    /// 交通灯占用宽/高（供左栏留白、折起左栏顶栏与全屏浏览器避让使用）。
    static let trafficLightLeadingInset: CGFloat = 72
    static let trafficLightBarHeight: CGFloat = 34

    func makeNSView(context: Context) -> WindowView { WindowView() }
    func updateNSView(_ view: WindowView, context: Context) {}

    /// 统一配置主窗口透明沉浸式标题栏：内容顶到 0px，保留原生红黄绿交通灯，不启用整窗背景拖拽以免干扰网页选字。
    @MainActor
    static func configureTitleBar(for window: NSWindow) {
        if !window.styleMask.contains(.fullSizeContentView) {
            window.styleMask.insert(.fullSizeContentView)
        }
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = false
        if #available(macOS 11.0, *) {
            window.toolbarStyle = .unifiedCompact
        }
    }

    /// 遵循系统「双击窗口标题栏」偏好（最小化或缩放）。
    @MainActor
    static func performDoubleClickAction(on window: NSWindow) {
        let action = UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") ?? "Maximize"
        switch action {
        case "Minimize":
            window.miniaturize(nil)
        case "None":
            break
        default:
            window.zoom(nil)
        }
    }

    final class WindowView: NSView {
        private var minimumConstraints: [NSLayoutConstraint] = []

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            NSLayoutConstraint.deactivate(minimumConstraints)
            minimumConstraints = []
            guard let window, let content = window.contentView else { return }
            MacWindow.configureTitleBar(for: window)
            let titleBar = window.styleMask.contains(.fullSizeContentView)
                ? 0
                : window.frame.height - window.contentRect(forFrameRect: window.frame).height
            minimumConstraints = [
                content.widthAnchor.constraint(greaterThanOrEqualToConstant: MacWindow.minimumContentWidth),
                content.heightAnchor.constraint(greaterThanOrEqualToConstant: MacWindow.minimumWindowHeight - titleBar),
            ]
            NSLayoutConstraint.activate(minimumConstraints)
        }
    }
}

/// 注入主窗口网页的沉浸式标题栏适配：左栏顶部交通灯粘性留白、折起/窄窗顶栏左侧避让、空白区拖拽与双击缩放。
enum MacWindowTitleBar {
    static let styleID = "tower-mac-immersive-titlebar"

    static var script: WKUserScript {
        WKUserScript(source: """
        (function(){
          var root=document.documentElement;
          root.classList.add('mac-titlebar');
          if(!document.getElementById('\(styleID)')){
            var style=document.createElement('style');
            style.id='\(styleID)';
            style.textContent=[
              '@media (min-width:900px) and (orientation:landscape){html.mac-titlebar:not(.mac-fullscreen):not(.mac-session-float) .tn{padding-top:38px!important}}',
              '@media (max-width:899px){html.mac-titlebar:not(.mac-fullscreen):not(.mac-session-float) .bar{padding-left:82px!important}}',
              'html.mac-titlebar:not(.mac-fullscreen):not(.mac-session-float) body:not(:has(.tn)) .bar{padding-left:82px!important}'
            ].join('\\n');
            (document.head||document.documentElement).appendChild(style);
          }
          if(window.__towerMacTitleBarDrag)return;
          window.__towerMacTitleBarDrag=true;
          var interactive='a,button,input,textarea,select,option,summary,label,[role="button"],[role="tab"],[contenteditable],.pill,.foldbtn,.mi,.sw,.acts,.menu';
          document.addEventListener('mousedown',function(e){
            if(e.button!==0||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;
            if(root.classList.contains('mac-session-float'))return;
            var el=e.target&&e.target.nodeType===1?e.target:e.target&&e.target.parentElement;
            if(!el||el.closest(interactive))return;
            var inTopStrip=e.clientY<=34;
            var inHeader=!!el.closest('.head,.bar');
            if(!inTopStrip&&!inHeader)return;
            var bridge=window.webkit&&window.webkit.messageHandlers&&window.webkit.messageHandlers.tower;
            if(!bridge)return;
            e.preventDefault();
            bridge.postMessage({type:e.detail===2?'windowZoom':'windowDrag'});
          });
        })();
        """, injectionTime: .atDocumentEnd, forMainFrameOnly: true)
    }
}
