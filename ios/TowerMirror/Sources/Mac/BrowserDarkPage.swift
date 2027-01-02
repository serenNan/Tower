#if TOWER_CHROMIUM
/// 白底网页由内核画成深色（开关在 TowerChromium.mm 的 Darken）：网页组件、内嵌框架、图标、悬停都一致，
/// 一出来就是深的，网页自己读到的颜色不变，网站自己支持深色的不动。
/// 内核只看单个颜色，不看字底下是什么：深字一律提亮，底色只有很亮的才压暗。黄按钮、灰表头、铺满的图片
/// 这些底不变，上面的深字却变浅，就看不清。这段脚本进每一份网页，把这些块标出来，连底带字保持网站原样。
enum BrowserDarkPage {
    static let script = "(function tone(view) {\n" + marking + pictures + watching + "})(window)"

    private static let marking = #"""
      // view 是要看的那一份网页，多数时候就是自己；网页拿脚本写出来的空白框架里没有这段，由外面的进去看（enter）。
      // 计时用自己的：禁了脚本的框架里，它的计时不响。
      const {document, CSSStyleSheet, IntersectionObserver, MutationObserver, HTMLElement, Image, customElements} = view;
      const getComputedStyle = (...what) => view.getComputedStyle(...what);
      // 同一份网页只跑一遍：退回上一页时内核可能把原来那份直接拿回来。
      const once = Symbol.for('tower-tone');
      if (document[once]) return;
      document[once] = true;

      // 内核把亮度 205 以上的底压暗；字提亮以后，120 以上的底就衬不住了。
      const MARK = 'data-tower-tone', PAPER = 205, INK = 120, sheet = new CSSStyleSheet();
      // keep、night 是网站自己的有色块、深色块，保持原样；plate 再垫一张白底；dark 是原样块里的白卡片，重新交给内核。
      // bare 是没写底色也没边框的输入框，不要内核配的灰底。ink 是用渐变填色的深字，直接换成浅的。
      // glyph、before、after 是内核不管的深色图形：横条、图标、矢量图，整个反过来，白底正好变成网页的深底。
      // 用反色不改底色：网站自己的颜色还读得到，变了能跟上，也不会带着网站的过渡动画来回跳。
      sheet.replaceSync(`@media screen {
        [${MARK}]{color-scheme:only light!important}
        [${MARK}=night]{color-scheme:dark!important}
        [${MARK}=dark],[${MARK}=bare]{color-scheme:normal!important}
        :where([${MARK}=bare]){background-color:transparent}
        [${MARK}=plate]{background-color:#fff!important}
        [${MARK}=ink]{-webkit-text-fill-color:#e3e3e3!important}
        [${MARK}~=glyph],[${MARK}~=before]::before,[${MARK}~=after]::after{filter:invert(.93) hue-rotate(180deg)!important}}`);

      // 网站没写字色的，内核拿白色当默认字色，黄块里就成了白字：换回网页本来的黑色，画的时候内核自己会提亮。
      // 老式网页（没有 doctype）的表格不跟着外面的字色走，也要写。
      const plain = new CSSStyleSheet();
      const defaults = own => {
        const old = document.compatMode === 'BackCompat' && !document.body?.hasAttribute('text'), sheets = document.adoptedStyleSheets, there = sheets.includes(plain);
        if (own && there) document.adoptedStyleSheets = sheets.filter(one => one !== plain);
        if (own || there && old === plain.old) return;
        plain.old = old;
        plain.replaceSync(`@media screen{:where(:root${old ? ',table' : ''}){color:#000}}`);
        if (!there) document.adoptedStyleSheets = [plain, ...sheets];
      };

      // oklch、color() 这类写法要画一个点再读，才知道是什么颜色；同一种只画一次。
      const known = new Map();
      let dot;
      const rgba = text => {
        const plain = text.match(/^rgba?\(([\d., ]+)\)$/);
        if (plain) { const [r, g, b, a = 1] = plain[1].split(',').map(Number); return [r, g, b, a]; }
        if (known.size > 999) known.clear();
        if (!known.has(text)) {
          dot = dot || document.createElement('canvas').getContext('2d', {willReadFrequently: true});
          dot.clearRect(0, 0, 1, 1);
          dot.fillStyle = '#0000';
          dot.fillStyle = text;
          dot.fillRect(0, 0, 1, 1);
          const [r, g, b, a] = dot.getImageData(0, 0, 1, 1).data;
          known.set(text, [r, g, b, a / 255]);
        }
        return known.get(text);
      };
      const shine = c => .299 * c[0] + .587 * c[1] + .114 * c[2];
      const bright = c => c[3] > .5 && shine(c) > PAPER;
      const dim = c => c[3] > .5 && shine(c) < INK;
      // 半透明的底叠在深色网页上会更暗，按叠完的亮度算。
      const middle = c => shine(c) <= PAPER && shine(c) * c[3] + 18 * (1 - c[3]) >= INK;
      // 网站没写底色的弹窗、输入框、按钮，内核自己配这几种灰，不是网站的深色块。别的元素上一样的灰是网站写的。
      const form = /^(input|textarea|select|button)$/;
      const native = (node, c) => c[0] === c[1] && c[1] === c[2]
        && (form.test(node.localName) ? c[0] === 59 || c[0] === 107 : c[0] === 18 && node.matches('dialog,[popover]'));
      // 渐变里用到的颜色。
      const blend = css => (css.backgroundImage.includes('gradient(') && css.backgroundImage.match(/\b(?:rgba?|oklch|oklab|lch|lab|color)\([^()]*\)/g) || []).map(rgba);
      // 这一层的底是白的还是有色的，空的是透明。渐变盖在底色上面，透明的那头不算。
      const paper = css => {
        const own = rgba(css.backgroundColor), firm = blend(css).filter(c => c[3] > .5), base = firm.length ? firm : own[3] > .5 ? [own] : [];
        return !base.length ? '' : base.every(bright) ? 'white' : 'tinted';
      };

      // 正在编辑的正文里不加标记，会跟着正文一起提交出去：照它自己和外面几层的写法（标签、style、class 一字不差）写样式去套。
      const LOOKS = {keep: 'color-scheme:only light', plate: 'color-scheme:only light;background-color:#fff', glyph: 'filter:invert(.93) hue-rotate(180deg)'};
      const drafts = new CSSStyleSheet(), drafted = new WeakMap(), written = new Set(), EDITOR = '[contenteditable]:not([contenteditable=false])';
      const typing = node => !!node.parentElement && (document.designMode === 'on' || !!node.parentElement.closest(EDITOR));
      const spelled = node => node.localName + ['style', 'class', 'bgcolor', 'src'].map(name => {
        if (!node.hasAttribute(name)) return `:not([${name}])`;
        const text = node.getAttribute(name), head = text.slice(0, 300).replace(/["\\\n\r\f]/g, sign => `\\${sign.charCodeAt().toString(16)} `);
        return `[${name}${text.length > 300 ? '^' : ''}="${head}"]`;
      }).join('');
      const draft = (node, tone) => {
        if (!LOOKS[tone]) return drafted.delete(node);
        let way = spelled(node);
        // 编辑区那一层自己会随着打字改高度，不算在内。
        for (let at = node.parentElement; at && typing(at); at = at.parentElement) way = `${spelled(at)}>${way}`;
        // 底色一起写进去：写法一样、只有这一行才上了色的表格，别的行也套得上，那就连底带字都一样，照样看得清。
        const own = rgba(getComputedStyle(node).backgroundColor), look = LOOKS[tone] + (tone === 'keep' && own[3] > .5 ? `;background-color:rgb(${own.slice(0, 3)})` : '');
        const rule = `${document.designMode === 'on' ? '' : EDITOR + '>'}${way}{${look.replaceAll(';', '!important;')}!important}`, home = node.getRootNode();
        drafted.set(node, tone);
        if (!written.has(rule) && written.size < 500) { written.add(rule); drafts.insertRule(`@media screen{${rule}}`); }
        if (!home.adoptedStyleSheets.includes(drafts)) home.adoptedStyleSheets = [...home.adoptedStyleSheets, drafts];
      };

      // 顺着实际画出来的层次往外找；先全部看完再改网页，边看边改会让它反复排版。
      const outer = node => node.assignedSlot || node.parentElement || node.getRootNode().host;
      const fresh = new Map(), applied = node => drafted.get(node) ?? node.getAttribute(MARK) ?? '';
      const put = (node, tone) => typing(node) ? draft(node, tone) : fresh.set(node, tone);
      // 外面有没有已经保持原样的块，是哪一种。
      const kept = node => {
        for (let at = outer(node); at; at = outer(at)) {
          const tone = fresh.get(at) ?? applied(at);
          if (tone) return /^(keep|night|plate)$/.test(tone) ? tone : '';
        }
        return '';
      };
      // 往外找到第一个有底的，看原来是不是压在白底上。
      // lay 是要给它垫白底：会挡住字的（盖在字上的印章、水印）、满屏的动画不能垫。
      const backdrop = (node, lay) => {
        for (let at = node, css = getComputedStyle(node); ;) {
          if (lay && /absolute|fixed/.test(css.position) && at.parentNode && hides(at, node)) return false;
          at = outer(at);
          if (!at) return !lay || bare(node);
          css = getComputedStyle(at);
          if (photo(at, css)) return false;
          if (paper(css)) return paper(css) === 'white';
        }
      };
      // html 没设底的，整页铺的是 body 的底，画在所有内容最底下。
      const lent = () => {
        const css = getComputedStyle(document.documentElement);
        return !!document.body && css.backgroundImage === 'none' && !rgba(css.backgroundColor)[3];
      };
      const ours = node => {
        for (let at = node; at; at = outer(at)) if (at.hasAttribute(MARK)) return at.getAttribute(MARK) === 'night';
        return false;
      };
      const decide = (node, css, tone) => {
        // 网站自己就是深色的，内核不插手，也用不着标。
        const own = css.colorScheme.includes('dark') && !ours(node);
        if (!tone && !own && captions.has(node) && !typing(node)) {
          // 滚出画面的量不到，先前怎么标就怎么留。
          const under = beneath(node, node.localName === 'img' ? 1 : 0);
          if (under !== undefined) captions.set(node, under);
          if (under === undefined ? applied(node) === 'keep' : under) tone = 'keep';
        }
        if (tone && !own || applied(node)) put(node, own ? '' : tone);
      };
      // 样式只放进真有标记的那几层，多数网页什么都不留。
      const settle = () => {
        for (const [node, tone] of fresh) {
          if (!tone) { node.removeAttribute(MARK); continue; }
          const home = node.getRootNode();
          if (!home.adoptedStyleSheets.includes(sheet)) home.adoptedStyleSheets = [...home.adoptedStyleSheets, sheet];
          if (node.getAttribute(MARK) !== tone) node.setAttribute(MARK, tone);
        }
        fresh.clear();
      };

      // 菜单按钮的横条、分隔线、轮播的圆点，还有拿底色当颜料的图标：没有字，又细又小。
      // 深的画在白底上，内核不管，反成浅的；白的画在彩色底上，内核会变成黑的，保持原样。
      const strokes = (node, css) => {
        const {offsetWidth: wide, offsetHeight: tall} = node, line = Math.min(wide, tall) <= 4, own = rgba(css.backgroundColor);
        if (!wide || !tall || !line && Math.max(wide, tall) > 64 || node.textContent.trim()) return '';
        const parts = node.firstElementChild ? [] : ['before', 'after'].map(part => [part, getComputedStyle(node, '::' + part)])
          .filter(([, side]) => side.content !== 'none').map(([part, side]) => [part, side, rgba(side.backgroundColor)]);
        const masked = side => side.maskImage.includes('url(');
        // 按钮自己有底的，横条画在它自己的底上；它本身就是一根横条的，另外几根画在它旁边。
        const onPaper = () => !line && own[3] > .5 ? bright(own) : footing(node);
        if (bright(own) ? !footing(node) : parts.some(([, , ink]) => bright(ink)) && !onPaper()) return 'keep';
        // 反它自己就把伪元素一起反了，不能再反一次。
        if (dim(own) && (line || masked(css))) return onWhite(node) ? 'glyph' : '';
        const inked = parts.filter(([, side, ink]) => dim(ink) && (Math.min(parseFloat(side.width), parseFloat(side.height)) <= 4 || masked(side)));
        return inked.length && !kept(node) && onPaper() ? inked.map(([part]) => part).join(' ') : '';
      };
      let dusk = false;
      // passing 是鼠标经过、滚到了才顺带看的：不再去找上面压着谁，否则会没完没了。
      function judge(node, passing) {
        const root = node === document.documentElement, mark = applied(node);
        guessed = false;
        let css = getComputedStyle(node);
        if (root) {
          const theirs = css.colorScheme.includes('dark') && !ours(node);
          defaults(theirs);
          // 网站后来自己切到深色：标过的块读到的深浅是标记给的，看不出来，先全撤掉再往里看。
          if (theirs && !dusk) {
            for (const one of document.querySelectorAll(`[${MARK}]`)) one.removeAttribute(MARK);
            drafts.replaceSync('');
            written.clear();
          }
          dusk = theirs;
        }
        if (root && lent()) css = getComputedStyle(document.body);
        // 白底是我们垫的，当它没有底。
        const own = mark === 'plate' ? [0, 0, 0, 0] : rgba(css.backgroundColor), given = native(node, own), thin = strokes(node, css);
        const stops = blend(css), full = stops.length && stops.every(c => c[3] > .5), paved = photo(node, css), ground = full ? stops : [own];
        let tone = '';
        if (css.backgroundClip === 'text') tone = stops.some(bright) ? 'keep' : full && stops.every(dim) && !kept(node) ? 'ink' : '';
        else if (thin) tone = thin;
        else if (!parseFloat(css.borderTopWidth) && (given && own[0] === 59 || mark === 'bare' && !own[3]) && !kept(node)) tone = 'bare';
        // 有色的块、深色的块整块保持原样：里面的深字、白箭头、白边框都是照这个底配的。
        else if (ground.some(middle) || ground.some(dim) && ground.some(bright)) tone = 'keep';
        else if (ground.every(dim) && !given) tone = 'night';
        else if (paved || stops.some(middle)) {
          // 图片和渐变可能是透的，原来透出来的是白底：里面有字才补上。没有字的是盖在网页上面的水印，补了会挡住内容。
          const sheer = !root && own[3] <= .5 && backdrop(node);
          tone = !sheer ? 'keep' : node.textContent.trim() && backdrop(node, true) ? 'plate' : paved ? 'keep' : '';
        }
        // 有色块里的输入框本来就是白的，分不清是不是网站写的，跟着块保持原样；深色块里没写底色的配的是深灰，字也得交回去提亮。
        else if (given ? kept(node) === 'night' : ground.every(bright) && !(form.test(node.localName) && css.colorScheme.includes('light')) && kept(node)) tone = 'dark';
        // 小框和里面的网页一个算浅一个算深，内核就在中间垫一张不透明的底，盖着的视频、照片全看不见。
        // 里面的多数算深的：最外层透着的不标原样，由里面的去标；外面保持原样的，盖着东西的小框自己改算深的。
        if (root && tone === 'keep' && view !== view.parent && own[3] < 1 && !stops.some(c => c[3] > .5)) tone = '';
        if (!tone && node.localName === 'iframe' && /keep|plate/.test(kept(node))) {
          if (!passing) look(node);
          if (passing ? !alone(node, shown(node)) : mark === 'dark') tone = 'dark';
        }
        if (bearing.has(node) && padded(node)) tone = 'plate';
        if (!passing) {
          // 照片，还有没有字、只当垫层的色块：别的内容可能压在它上面。
          if (paved || !thin && /^(keep|night)$/.test(tone) && !node.textContent.trim()) seek(node);
          if (guessed) look(node);
          else if (!tone && grounds.size) caption(node, areas());
        }
        if (!tone && pasted(node, css)) return look(node);
        decide(node, css, tone);
      }

"""#
}
#endif
