#if TOWER_CHROMIUM
/// 什么时候看：一出来先看一遍，后来放进来的、换了颜色的、鼠标经过的再看；看多少、歇多久也在这里管。
extension BrowserDarkPage {
    static let watching = #"""
      // 换网址的框架，内核会放一份脚本进去；没换过网址、网页直接往里写的，从外面进去看。别的网站的进不去。
      const enter = frame => { try { if (frame.contentDocument && !frame.contentDocument[once]) tone(frame.contentWindow); } catch {} };
      // 看一个，里面的排在后面：先外后里，里面的要知道外面标了什么。
      const awaited = new Set(), todo = [];
      function visit(node) {
        const name = node.localName;
        if (!node.isConnected) return;
        if (name === 'svg' && grounds.size) caption(node, areas());
        if (name === 'canvas' || name === 'svg') return look(node);
        if (name === 'img' || name === 'video') seek(node);
        // 没下载完的先不看，免得闪一块白；照片格式不会透明，不用管。
        if (name === 'img') { if (node.complete && node.naturalWidth && !/\.jpe?g\b|^data:image.jpe?g/i.test(node.currentSrc)) look(node); return; }
        if (name === 'head' || name === 'script' || name === 'style') return;
        if (name === 'iframe') enter(node);
        judge(node);
        if (name === 'html') watch(document);
        if (name.includes('-') && !awaited.has(name) && !node.matches(':defined')) {
          awaited.add(name);
          customElements.whenDefined(name).then(all, () => {});
        }
        if (node.shadowRoot) watch(node.shadowRoot);
        for (const home of [node, node.shadowRoot]) for (let kid = home && home.lastElementChild; kid; kid = kid.previousElementSibling) todo.push(kid);
      }

      // 变了的一帧看一次；鼠标经过的只看它自己和外面几层，它变了才把里面的也看一遍。
      // 一次最多看 30 毫秒，没看完的歇一下接着看；都看完了至少歇四倍的时间：网页再大、变得再勤也不卡，只占一小部分。
      const pending = new Set(), brushed = new Set();
      let frame = 0, timer = 0, free = 0, sweeping = null;
      const soon = () => {
        const rest = free - performance.now();
        frame = frame || (rest > 0 ? setTimeout(scan, rest) : requestAnimationFrame(scan));
      };
      function later(node) {
        while (node.ownerSVGElement) node = node.ownerSVGElement;
        pending.add(node);
        soon();
      }
      // 样式表晚到、窗口宽窄变了，哪儿都可能变，等它静下来整页重看。
      function all() {
        clearTimeout(timer);
        timer = setTimeout(() => document.documentElement && later(document.documentElement), 300);
      }
      function scan() {
        const started = performance.now(), early = () => performance.now() - started < 30;
        frame = 0;
        // 网页自己写的框架换成别的网站了：剩下的旧内容不看了，再读会在网页里报错。
        if (!document.defaultView) return;
        measured = null;
        weighed.clear();
        // 垫在下面的撤掉、藏起来了，原来压在它上面的重新看；淡入的看得见了，去找上面压着谁。
        for (const [node, under] of captions) {
          if (!node.isConnected) captions.delete(node);
          else if (under && (!under.isConnected || veiled(under, node))) { captions.set(node, null); look(node); }
        }
        for (const node of faint) if (!node.isConnected || !veiled(node)) { faint.delete(node); if (node.isConnected) arrived.add(node); }
        try {
          for (const node of brushed) {
            if (contents.has(node) && (!drawn(node) || view !== view.parent && drawn(node) !== 'full')) requestAnimationFrame(() => read(node));
            if (!node.isConnected || !(node instanceof HTMLElement) || /^(canvas|img)$/.test(node.localName) || typing(node)) continue;
            judge(node, true);
            if (fresh.has(node) && fresh.get(node) !== applied(node)) todo.push(node);
          }
          if (!todo.length) {
            for (const node of pending) {
              let at = outer(node);
              while (at && !pending.has(at)) at = outer(at);
              if (!at) todo.push(node);
            }
            pending.clear();
          }
          while (todo.length && early()) visit(todo.pop());
          if (!todo.length && !sweeping && arrived.size) { sweeping = sweep(new Set(arrived)); arrived.clear(); }
          while (sweeping && !todo.length && early()) if (sweeping.next().done) sweeping = null;
        } finally {
          brushed.clear();
          settle();
          const now = performance.now(), more = todo.length || sweeping;
          free = now + (now - started) * (more ? 1 : 4);
          if (more || pending.size || arrived.size) soon();
        }
      }
      const colored = text => (text || '').split(';').filter(part => /background|color|display|^\s*--[^:]*:\s*[#a-z]/i.test(part)).join();
      const changes = new MutationObserver(records => {
        for (const {type, target, addedNodes, removedNodes, attributeName, oldValue} of records) {
          if (removedNodes.length && captions.size || faint.size) soon();
          // 动画一秒改几十次位置和透明度，和颜色无关，不看。正文里的例外：样式是照它的写法套的，改了一个字就要重写。
          if (type === 'attributes') { if (attributeName !== 'style' || colored(oldValue) !== colored(target.getAttribute('style')) || typing(target)) later(target); }
          else for (const node of addedNodes) if (node.nodeType === 1) node.localName === 'style' ? all() : later(node);
        }
      });
      const brush = event => {
        for (const node of event.composedPath().slice(0, 6)) if (node.nodeType === 1) brushed.add(node);
        soon();
      };
      const faded = ({propertyName, target}) => { if (/background|color/.test(propertyName)) later(target); else if (/opacity|visibility/.test(propertyName || 'opacity') && captions.size + faint.size) soon(); };
      const landed = ({target}) => { if (/^i(mg|frame)$/.test(target.localName)) later(target); else if (target.rel === 'stylesheet') all(); };
      // 重复挂同一个不会多出来；网页把整份重写（document.open）会清掉监听，再看到时补上。
      function watch(root) {
        changes.observe(root, {subtree: true, childList: true, attributes: true, attributeOldValue: true, attributeFilter: ['style', 'class', 'hidden', 'open', 'bgcolor', 'theme', 'data-theme', 'data-bs-theme', 'data-mode', 'data-color-mode', 'data-color-scheme']});
        for (const kind of ['mouseover', 'mouseout']) root.addEventListener(kind, brush, {capture: true, passive: true});
        for (const kind of ['transitionend', 'animationend']) root.addEventListener(kind, faded, {capture: true, passive: true});
        root.addEventListener('load', landed, true);
      }
      watch(document);
      if (document.documentElement) later(document.documentElement);
      view.addEventListener('load', all);
      view.addEventListener('resize', all);

"""#
}
#endif
