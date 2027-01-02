import AppKit
import WebKit

extension MacBrowserPanel {
    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        guard let (_, runtime) = context(for: webView) else { return }
        webView.isHidden = false
        if navigation == nil || runtime.loginNavigation !== navigation { beginLoginNavigation(in: runtime) }
        runtime.currentNavigation = navigation
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let sourceRuntime = context(for: webView)?.1
        let leavesDocument = action.targetFrame?.isMainFrame == true && sourceRuntime?.navigationFinished == true
        if leavesDocument { sourceRuntime?.revokeLoginIntent() }
        guard let url = action.request.url, BrowserURL.allows(url) else {
            decisionHandler(.cancel)
            if leavesDocument { refreshLoginDetection() }
            return
        }
        // target=_blank 交 WebKit 使用 supplied configuration 创建，普通命令/中键链接由我们加载后台页。
        if action.targetFrame != nil, action.navigationType == .linkActivated,
           action.modifierFlags.contains(.command) || action.buttonNumber == 2,
           let (group, _) = context(for: webView) {
            newTab(in: group, url: url, select: false)
            decisionHandler(.cancel)
            if leavesDocument { refreshLoginDetection() }
        } else {
            if leavesDocument, let sourceRuntime { beginLoginNavigation(in: sourceRuntime) }
            decisionHandler(.allow)
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(response.response.url.map(BrowserURL.allows) == true ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard let url = action.request.url, BrowserURL.allows(url), let (group, _) = context(for: webView) else { return nil }
        return newTab(in: group, url: BrowserURL.webURL(url.absoluteString), select: false, configuration: configuration)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let (group, runtime) = context(for: webView) else { return }
        // 收尾逻辑与 Chromium 的加载态归零共用一份，两个内核才不会各自漂。
        // 只有当前绑定的那次导航才算收尾，旧导航迟到的回调不能提前解除意图。
        finishNavigation(of: runtime, in: group, ifBoundTo: navigation)
        guard runtime.currentNavigation === navigation else { return }
        webView.evaluateJavaScript(Self.darkPageFallback, in: nil, in: .defaultClient, completionHandler: nil)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        guard let (group, runtime) = context(for: webView) else { return }
        if runtime.currentNavigation === navigation { runtime.revokeLoginIntent() }
        guard (error as NSError).code != NSURLErrorCancelled,
              isCurrent(group),
              runtime.id == currentTabID else { return }
        showHint("网页加载失败：\(error.localizedDescription)")
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        guard let (_, runtime) = context(for: webView), runtime.currentNavigation === navigation else { return }
        runtime.revokeLoginIntent()
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        guard let (group, runtime) = context(for: webView) else { return }
        runtime.revokeLoginIntent()
        runtime.needsReload = true
        if BrowserTabLifecycle.shouldReload(isCurrentCompany: isCurrent(group),
                                            isSelected: group.state.selectedID == runtime.id, isVisible: isPanelVisible) {
            resumeSelectedTab()
        }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        MacFilePicker.open(parameters, for: webView, completion: completionHandler)
    }
}

extension MacBrowserPanel {
    // 已经响应 prefers-color-scheme 的网站保持原配色。白底页面只改变屏幕显示，
    // 使用独立脚本环境，不向外站注册 Tower 消息接口。只给 WebKit 用；Chromium 由内核自己画（见 BrowserDarkPage）。
    static let darkPageFallback = """
    (() => {
      const root = document.documentElement, body = document.body;
      if (!body || document.contentType !== 'text/html') return;
      const rgb = color => {
        const m = color.match(/^rgba?\\(([^)]+)\\)$/);
        if (!m) return null;
        const [r,g,b,a=1] = m[1].split(',').map(Number);
        return a === 0 ? null : [r,g,b,a];
      };
      function lightNeutral(c) { return c && Math.min(...c.slice(0,3)) > 190 && Math.max(...c.slice(0,3))-Math.min(...c.slice(0,3)) < 35 }
      const sheet = new CSSStyleSheet();
      sheet.replaceSync('@media screen {' +
        '[data-tower-dark-surface]{background-color:#1e1f22!important}' +
        '[data-tower-original-ink]{color:var(--tower-original-ink)!important}' +
        '[data-tower-dark-ink]{color:#e1e2e5!important}' +
        '[data-tower-dark-link]{color:#91baff!important}}');
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];

      const backdrops = new WeakMap();
      function paint(node, parent) {
        if (!(node instanceof HTMLElement) || node.matches('script,style,video,img,canvas,iframe,object,embed')) return;
        const css = getComputedStyle(node);
        const bg = rgb(css.backgroundColor), ink = rgb(css.color);
        const plain = css.backgroundImage === 'none';
        const surface = plain && ((lightNeutral(bg) && bg[3] >= .55) || (node === root && !bg && ink && Math.max(...ink) < 155));
        // 半透明色按它在深色父底上的合成亮度判断，避免在亮底上提亮文字。
        let backdrop;
        if (surface) backdrop = 31;
        else if (plain && parent !== undefined && (!bg || bg[3] < 1))
          backdrop = bg ? (.2126*bg[0]+.7152*bg[1]+.0722*bg[2])*bg[3] + parent*(1-bg[3]) : parent;
        const darkened = backdrop !== undefined && backdrop < 110;
        // 未换底的子块可能继承父级的新浅色；在边界恢复网站原有文字颜色。
        const preserveInk = parent !== undefined && !darkened;
        if (preserveInk && node.style.getPropertyValue('--tower-original-ink') !== css.color)
          node.style.setProperty('--tower-original-ink', css.color);
        node.toggleAttribute('data-tower-original-ink', Boolean(preserveInk));
        backdrops.set(node, backdrop);
        node.toggleAttribute('data-tower-dark-surface', Boolean(surface));
        const dim = darkened && ink && (.2126*ink[0]+.7152*ink[1]+.0722*ink[2]) < 155;
        node.toggleAttribute('data-tower-dark-ink', Boolean(dim && !node.closest('a')));
        node.toggleAttribute('data-tower-dark-link', Boolean(dim && node.closest('a')));
        for (const child of node.children) paint(child, backdrop);
      }
      const pending = new Set();
      let frame = 0;
      function repaint() {
        frame = 0;
        sheet.disabled = true;
        try {
          for (const node of pending) {
            if (!node.isConnected) continue;
            let ancestor = node.parentElement;
            while (ancestor && !pending.has(ancestor)) ancestor = ancestor.parentElement;
            if (!ancestor) paint(node, backdrops.get(node.parentElement));
          }
        } finally {
          pending.clear();
          sheet.disabled = false;
        }
      }
      pending.add(root);
      repaint();
      const observer = new MutationObserver(records => {
        for (const record of records) {
          if (record.type === 'attributes') pending.add(record.target);
          else for (const node of record.addedNodes) if (node.nodeType === 1) pending.add(node);
        }
        if (pending.size && !frame) frame = requestAnimationFrame(repaint);
      });
      observer.observe(root, {subtree:true, childList:true, attributes:true,
                             attributeFilter:['style','class','data-theme']});
    })()
    """
}
