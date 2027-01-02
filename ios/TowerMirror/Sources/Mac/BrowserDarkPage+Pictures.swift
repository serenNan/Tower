#if TOWER_CHROMIUM
/// 网页里的图。内核不动照片，长宽都在 64 以内的矢量图、灰黑小图标它会换成浅的，别的图一律原样，
/// 原来画在白底上的深色标志、图表、深蓝图标，压在深底上就看不见。这里逐张看，该反的反，该垫白底的垫。
extension BrowserDarkPage {
    static let pictures = #"""
      // 铺满的图片才算底；只占一角的小图标、小照片不算。
      function photo(node, css) {
        return css.backgroundImage.includes('url(') && node.offsetWidth > 60 && node.offsetHeight > 20
          && (css.backgroundRepeat !== 'no-repeat' || /cover|100%/.test(css.backgroundSize));
      }

      // 把图缩到 32×32 看：多少是透明的、多少是深色的。只读得到同一网站的、直接写在网页里的，读不到的返回 null。
      const sampled = new Map(), loaded = new Map();
      let pad;
      const dots = paint => {
        pad = pad || Object.assign(document.createElement('canvas'), {width: 32, height: 32}).getContext('2d', {willReadFrequently: true});
        pad.clearRect(0, 0, 32, 32);
        try { paint(); return pad.getImageData(0, 0, 32, 32).data; } catch { return pad = null; }
      };
      function sample(node, css) {
        const img = node.localName === 'img', url = img ? node.currentSrc : (css.backgroundImage.match(/^url\("(.+)"\)$/) || [])[1];
        const {offsetWidth: wide, offsetHeight: tall} = node, key = [url, css.backgroundPosition, css.backgroundSize, wide, tall].join();
        if (!url || !/^(data|blob):/.test(url) && !url.startsWith(view.origin + '/')) return null;
        if (sampled.has(key)) return sampled.get(key);
        if (sampled.size > 999) { sampled.clear(); loaded.clear(); }
        const image = img ? node : loaded.get(url) || new Image();
        if (!img && !loaded.has(url)) { loaded.set(url, image); image.src = url; }
        if (!image.complete) { image.addEventListener('load', () => later(node), {once: true}); return null; }
        const seen = dots(() => {
          pad.imageSmoothingQuality = 'low';
          if (img || css.backgroundSize !== 'auto') return pad.drawImage(image, 0, 0, 32, 32);
          // 很多图标拼在一张大图里，只看露出来的那一格。
          const [x, y] = css.backgroundPosition.split(' ').map((at, down) => at.endsWith('%')
            ? (down ? tall - image.naturalHeight : wide - image.naturalWidth) * parseFloat(at) / 100 : parseFloat(at));
          pad.drawImage(image, -x, -y, wide, tall, 0, 0, 32, 32);
        });
        let clear = 0, ink = 0;
        for (let i = 0; seen && i < seen.length; i += 4) if (seen[i + 3] < 90) clear++; else if (shine(seen.subarray(i, i + 3)) < 80) ink++;
        sampled.set(key, seen && [clear, ink]);
        return sampled.get(key);
      }
      // 整张都是深色线条、别处透明的，反过来就能看清。
      const inky = (node, css) => { const [clear, ink] = sample(node, css) || [0, 0]; return clear > 150 && ink > 20 && ink > (1024 - clear) * .75; };
      // 图是不是不透明的；读不到、又不是照片格式的，说不准（undefined）。
      const solid = (node, css) => { const seen = sample(node, css); return seen ? seen[0] < 150 : /\.jpe?g\b|data:image.jpe?g/i.test(node.currentSrc || css.backgroundImage) || undefined; };
      // 内嵌的矢量图里有没有深色的笔画：只有浅色的（彩色页头上的白标志）不能反。描了边的看描边，它的填色多半是没写的默认黑。
      const penned = svg => Array.from(svg.querySelectorAll('path,rect,circle,ellipse,line,polyline,polygon,text,use')).slice(0, 200).some(part => {
        const {fill, stroke} = getComputedStyle(part), paint = stroke === 'none' ? fill : stroke;
        return !part.closest('defs,symbol,clipPath,mask,pattern') && /^(rgb|okl|lab|lch|color)/.test(paint) && dim(rgba(paint));
      });

      // 照片、当垫层的色块、垫了白底的图：都保持原样，压在上面的深色字、图标、横条也得保持原样。
      // captions 记着压在上面的是谁、垫在下面的是谁；bearing 记着说不准透不透明的图能不能垫白底，weighed 是这一轮量过的。
      const grounds = new Set(), arrived = new Set(), captions = new Map(), bearing = new WeakMap(), weighed = new Set();
      let measured = null, guessed = false;
      // 位置一轮量一次。
      const areas = () => {
        if (!measured) {
          for (const node of grounds) if (!node.isConnected) grounds.delete(node);
          measured = Array.from(grounds, node => [node, node.getBoundingClientRect()]);
        }
        return measured;
      };
      const inside = (area, x, y) => x > area.left && x < area.right && y > area.top && y < area.bottom;
      // 这一点是不是被外面的盒子裁掉了（固定高度的卡片、轮播）。绝对定位的只听有定位的那几层。
      const clipped = (node, x, y) => {
        let {position} = getComputedStyle(node);
        for (let at = outer(node); at && at !== document.body && position !== 'fixed'; at = outer(at)) {
          const css = getComputedStyle(at);
          if (position === 'absolute' && css.position === 'static') continue;
          if (css.overflow !== 'visible' && !inside(at.getBoundingClientRect(), x, y)) return true;
          position = css.position;
        }
        return false;
      };
      const meets = (node, other) => {
        const box = node.getBoundingClientRect(), area = other.getBoundingClientRect();
        return box.left < area.right && box.right > area.left && box.top < area.bottom && box.bottom > area.top;
      };
      // 它是不是压在这几样上面，鼠标点不到的也算。
      const atop = (node, kinds, fits = () => true) => Array.from(node.getRootNode().querySelectorAll(kinds))
        .some(one => one !== node && fits(one) && meets(one, node) && !veiled(one) && over(node, one));
      // 垫白底不能挡住别的内容：正下方只能是包着它的那几层。压在有底的块上（盖着照片的半透明页头），再往下是什么都不要紧。
      // 画布常常几张叠着，还有鼠标点不到的，不在名单里：按层次找它在哪一层，只有最底下那张能垫。
      const alone = (node, area) => {
        const holders = new Set(), root = node.getRootNode(), canvas = node.localName === 'canvas', known = new Map();
        for (let at = outer(node); at; at = outer(at)) holders.add(at);
        if (atop(node, canvas ? 'canvas,video' : 'video')) return false;
        const under = one => { if (!known.has(one)) known.set(one, over(node, one)); return known.get(one); };
        for (let spot = 0; spot < 25; spot++) {
          const stack = root.elementsFromPoint(area.x + area.width * (spot % 5 + .5) / 5, area.y + area.height * (Math.floor(spot / 5) + .5) / 5), at = stack.indexOf(node);
          const from = at < 0 && canvas ? stack.findIndex(under) : at + 1, floor = stack.findIndex((one, down) => down >= from && rgba(getComputedStyle(one).backgroundColor)[3] > .5);
          if (from < (at < 0 && canvas ? 0 : 1) || !stack.slice(from, floor < 0 ? stack.length : floor + 1).every(one => holders.has(one))) return false;
        }
        return true;
      };
      // 露在画面里的那一块。
      const shown = node => {
        const {left, top, right, bottom} = node.getBoundingClientRect(), {innerWidth, innerHeight} = node.ownerDocument.defaultView, x = Math.max(left, 0), y = Math.max(top, 0);
        return {x, y, width: Math.min(right, innerWidth) - x, height: Math.min(bottom, innerHeight) - y};
      };
      // 小框里的画布、铺满小框的一层：弹幕、特效、弹窗常这样透着盖在视频和网页上。body 的底铺的是整个小框，多高都算。
      const cover = node => {
        const {body, defaultView: own} = node.ownerDocument, box = node.getBoundingClientRect();
        return own !== own.parent && (node === body || node.localName === 'canvas' || box.width > own.innerWidth * .8 && box.height > own.innerHeight * .8);
      };
      // 这样的一层垫了白底，会不会把外面的挡住。同站的到外面去看小框底下是不是空的，视频可能晚点才放上来，过会儿再看几次；
      // 别站的看不到，当它盖着东西。
      const rounds = new WeakMap();
      const bare = node => {
        if (!cover(node)) return true;
        const host = node.ownerDocument.defaultView.frameElement, round = rounds.get(node) || 0;
        if (host && round < 5) {
          rounds.set(node, round + 1);
          setTimeout(() => node.localName === 'canvas' ? look(node) : later(node), 1000 << round);
        }
        return !!host && alone(host, shown(host)) && backdrop(host, true);
      };
      // 说不准透不透明的图，本来画在白底上、上面又压着字：垫上白底，字保持深色，透不透明都看得清。
      // 一轮量一次；滚出画面的量不到，沿用上次的。
      const padded = image => {
        if (!weighed.has(image)) {
          weighed.add(image);
          const area = shown(image);
          if (area.width > 0 && area.height > 0) bearing.set(image, backdrop(image) && alone(image, area));
        }
        if (bearing.get(image)) put(image, 'plate');
        return !!bearing.get(image);
      };
      // 是不是藏起来了，哪怕只是全透明。和压在上面的字同在一层、一起淡入淡出的不算：看得见字的时候它也看得见。
      const veiled = (node, above) => {
        if (node.checkVisibility({opacityProperty: true, visibilityProperty: true})) return false;
        for (let at = node; at && !(above && at.contains(above)); at = outer(at)) {
          const css = getComputedStyle(at);
          if (css.display === 'none' || css.opacity === '0' || css.visibility !== 'visible' && !(above && getComputedStyle(above).visibility !== 'visible')) return true;
        }
        return false;
      };
      // 这一样能不能当底：photo 照片，tinted 有色的，white 白的，空的是透明；说不准透不透明的图是问号，
      // 自己还有底色的不用猜：透明的地方露的就是它，整块都是网站原样。
      const bed = (node, above) => {
        if (veiled(node, above)) return '';
        if (node.localName === 'video' || applied(node) === 'plate' || node.localName === 'canvas' && applied(node) === 'keep') return 'photo';
        // body 的底铺在最底下的，不算在 body 这一层：中间还能垫照片。
        const base = (node === document.body || node === document.documentElement) && lent();
        if (base && node === document.body) return '';
        const css = getComputedStyle(base ? document.body : node), full = (node.naturalWidth || photo(node, css)) && solid(node, css), own = paper(css);
        return full || full === undefined && own ? 'photo' : full === undefined ? '?' : own;
      };
      // 两样叠在一处，前一个是不是在上面：从分岔的地方往里看各在哪一层，一样的后写的在上面。
      const over = (node, other) => {
        const path = at => at ? [...path(outer(at)), at] : [], [mine, its] = [path(node), path(other)];
        // 自成一层的，里面写得再高也只算它这一层；只是定了位的，高过没定位的。
        const height = way => way.reduceRight((high, at) => {
          const {position, zIndex, transform, opacity, filter} = getComputedStyle(at), placed = position !== 'static';
          if (zIndex !== 'auto' && (placed || outer(at) && /flex|grid/.test(getComputedStyle(outer(at)).display))) return +zIndex;
          if (/fixed|sticky/.test(position) || transform !== 'none' || opacity < 1 || filter !== 'none') return 0;
          return placed && high === -.5 ? 0 : high;
        }, -.5);
        let fork = 0;
        while (mine[fork] && mine[fork] === its[fork]) fork++;
        const lead = height(mine.slice(fork)) - height(its.slice(fork));
        return !!mine[fork] && (lead > 0 || !lead && (!its[fork] || !!(its[fork].compareDocumentPosition(mine[fork]) & 4)));
      };
      // 画布里画了什么：full 它自己铺满了，ink 叠着的几张里有深色的笔画（放了别站的图读不到，也算），空的是没画或者只有浅色的点线。
      // 第三样是它自己是不是一张线稿：别处透明，画上去的差不多全是深色；照片、读不到的不算。
      // 立体的（WebGL）只在它刚画完的那一帧读得到，所以排在它后面读。可能还没画上去，过会儿再看几次；鼠标进出的时候也再看（scan）。
      const contents = new WeakMap();
      const read = canvas => {
        const [, tries, was] = contents.get(canvas), tally = (all, fits, unread = 99) => {
          const seen = dots(() => {
            pad.imageSmoothingQuality = 'medium';
            for (const one of all) if (one.localName === 'canvas' && one.width && one.height) pad.drawImage(one, 0, 0, 32, 32);
          });
          return seen ? Array.from({length: 1024}, (_, n) => seen.subarray(n * 4, n * 4 + 4)).filter(fits).length : unread;
        };
        const firm = dot => dot[3] > 200, painted = dot => dot[3] > 9, dark = dot => painted(dot) && shine(dot) < 100;
        const solid = tally([canvas], firm), full = solid > 1000, ink = full || tally(canvas.parentNode?.children || [], dark) > 3, strokes = tally([canvas], dark, 0);
        // 已经反过来的，鼠标经过时多画一条亮的也还算；占了大半才是换成照片了。
        const lines = strokes > 3 && solid < (was ? 600 : 300) && (was || strokes > tally([canvas], painted) * .75);
        contents.set(canvas, [full ? 'full' : ink ? 'ink' : '', tries + 1, lines]);
        if (ink || was) look(canvas);
        // 小框里的多看几次：反过来的线稿可能换成照片。
        if (tries < 5 && (!ink || view !== view.parent && !full)) setTimeout(() => requestAnimationFrame(() => read(canvas)), 1000 << tries);
      };
      const drawn = canvas => {
        if (canvas.localName !== 'canvas') return '';
        if (!contents.has(canvas)) { contents.set(canvas, ['', 0]); requestAnimationFrame(() => read(canvas)); }
        return contents.get(canvas)[0];
      };
      const beside = node => Array.from(node.parentNode?.childNodes || []).filter(kid => kid !== node && /^[13]$/.test(kid.nodeType) && kid.textContent.trim());
      // 铺满一屏、自己没有字的一层，是不是整页的背景（动画、水印）：网页别处有字，它又不是画着表格、脑图的画布。垫了白底整页都会变白。
      const scenery = (layer, node) => {
        const area = layer.getBoundingClientRect();
        if (area.width < view.innerWidth * .8 || area.height < view.innerHeight * .8 || layer.localName !== 'canvas' && layer.textContent.trim()) return false;
        const what = drawn(node);
        if (what === 'full' || what && !(getComputedStyle(layer).zIndex < 0)) return false;
        for (let at = layer; at; at = outer(at)) if (beside(at).some(kid => kid.nodeType === 3 || kid.getBoundingClientRect().width)) return true;
        return false;
      };
      // 浮着的一层垫上白底，会不会挡住旁边的字：叠在一处、又不在它上面的。
      const hides = (layer, node) => node.localName !== 'iframe' && scenery(layer, node) || beside(layer).some(kid => kid.nodeType === 3 || meets(kid, layer) && !over(kid, layer));
      // 往外看，看得见的几层底下都是空的，再外面是别的网站，看不到了。
      const far = node => {
        const host = node.ownerDocument.defaultView.frameElement;
        return cover(node) && (!host || alone(host, shown(host)) && backdrop(host) && far(host));
      };
      // 别站小框里的线稿（图表、写的字）：小框底下有没有东西看不到，不垫白底，反成浅的，看得清也不挡。
      // 同一个小框里就压在视频、照片上的不反。立体的多半是特效，不动；还没画过的不碰：getContext 会抢先把它定成平面的，网站就用不了了。
      const chart = canvas => {
        if (canvas.localName !== 'canvas' || !contents.get(canvas)?.[2] || !far(canvas) || !onWhite(canvas)) return false;
        if (atop(canvas, 'video,img,canvas', one => one.localName !== 'canvas' || drawn(one) === 'full')) return false;
        try { return !!canvas.getContext('2d'); } catch { return false; }
      };
      // 它中心正下方垫着谁：照片、有色的块。底下是白的返回 null，不在画面里量不到的返回 undefined。
      // from 是 1 的不看它自己：横条的底色就是它的颜色，不是垫在下面的底。
      function beneath(node, from = 0) {
        const box = node.getBoundingClientRect(), x = box.x + box.width / 2, y = box.y + box.height / 2;
        if (x < 0 || y < 0 || x >= view.innerWidth || y >= view.innerHeight) return undefined;
        const stack = node.getRootNode().elementsFromPoint(x, y), at = stack.indexOf(node);
        let floor = null;
        for (const under of at < 0 ? [] : stack.slice(at + from)) {
          const kind = bed(under, node);
          if (kind === 'white') { floor = under === document.documentElement ? null : under; break; }
          if (kind && (kind !== '?' || padded(under))) return under;
        }
        // 鼠标点不到的（pointer-events:none）、组件里面的，不在这份名单里：按位置和层次找。
        for (const [ground, area] of areas()) {
          if (!inside(area, x, y) || stack.includes(ground) || floor && !over(ground, floor) || !over(node, ground)) continue;
          if (/photo|tinted/.test(bed(ground, node)) && !clipped(ground, x, y)) return ground;
        }
        return at < 0 ? undefined : null;
      }
      // 是不是画在白底上。露在画面里的按实际叠放看；看不到的先按网页结构猜，记下来等它露出来再看。
      const footing = node => {
        const under = beneath(node, 1);
        if (under === undefined) guessed = true;
        return under === undefined ? backdrop(node) : !under;
      };
      const onWhite = node => !kept(node) && footing(node);

      // 大的才找上面压着谁。露过一次、找过一遍就够了，后来放进来的在 judge 里比位置。还没淡入的先记着，看得见了再找（scan）。
      const faint = new Set();
      const gaze = new IntersectionObserver(seen => {
        for (const {target, isIntersecting, boundingClientRect: box} of seen) {
          if (!isIntersecting || box.width < 160 || box.height < 80) continue;
          gaze.unobserve(target);
          grounds.add(target);
          (veiled(target) ? faint : arrived).add(target);
        }
        if (arrived.size) soon();
      });
      const seek = node => { gaze.unobserve(node); gaze.observe(node); };
      // 位置落在照片里的深色字、矢量图、先前反过来的横条：记下来，等它自己露出来再细看，中间可能还隔着白卡片。
      function caption(node, near) {
        const box = node.getBoundingClientRect(), x = box.x + box.width / 2, y = box.y + box.height / 2, mark = applied(node);
        if (!box.width || !near.some(([ground, area]) => ground !== node && inside(area, x, y))) return;
        // 底下刚放上视频、照片：垫过白底的、盖在上面的小框重新看，别把它挡住。
        if (mark === 'plate' || node.localName === 'iframe') return look(node);
        if (!captions.has(node)) {
          if (mark && !/glyph|before|after/.test(mark) || kept(node)) return;
          if (!mark && node.localName !== 'svg' && (shine(rgba(getComputedStyle(node).color)) >= 150 || !Array.from(node.childNodes).some(kid => kid.nodeType === 3 && kid.data.trim()))) return;
          captions.set(node, null);
        }
        look(node);
      }
      function* sweep(news) {
        const near = () => areas().filter(([ground]) => news.has(ground)), roots = [document];
        let count = 0, among = near();
        for (const root of roots) for (const node of root.querySelectorAll('*')) {
          if (++count % 200 === 0) { yield; among = near(); }
          if (node.shadowRoot) roots.push(node.shadowRoot);
          if (!node.ownerSVGElement) caption(node, among);
        }
      }

      // 当背景放的标志、图标：看不到字，不大。
      const pasted = (node, css) => {
        const {offsetWidth: wide, offsetHeight: tall} = node;
        return css.backgroundImage.includes('url(') && !photo(node, css) && wide > 7 && wide < 600 && tall > 7 && tall < 200
          && (!node.textContent.trim() || parseFloat(css.textIndent) < -99 || css.fontSize === '0px');
      };
      // 露出来时才看：网页上可能有几百张图。刚露个边先按看得见的定，露出一半再定一次就不再看了。
      const peek = new IntersectionObserver(seen => {
        measured = null;
        weighed.clear();
        for (const {target, isIntersecting, intersectionRatio: share, intersectionRect: area, boundingClientRect: box} of seen) {
          if (!isIntersecting) continue;
          if (share >= .5) peek.unobserve(target);
          const name = target.localName, css = getComputedStyle(target);
          if (!/^(canvas|img|svg)$/.test(name) && !pasted(target, css)) { judge(target, true); continue; }
          if (box.height < 8) continue;
          const small = Math.max(box.width, box.height) <= 64, drawing = name === 'svg' && !target.querySelector('image,foreignObject');
          const was = applied(target), own = was === 'plate' ? [0, 0, 0, 0] : rgba(css.backgroundColor);
          let tone = '';
          if (drawing) tone = (!small || target.querySelector('text')) && penned(target) && onWhite(target) ? 'glyph' : '';
          else if (name !== 'canvas' && name !== 'svg' && inky(target, css)) tone = onWhite(target) ? 'glyph' : '';
          // 自己有底色的，透明的地方露的是它，不用垫。铺满了的画布也不垫：它以后可能擦成透明的，垫了就把下面整页盖住。
          else if (!small && own[3] > .5) tone = bright(own) && !(name === 'canvas' && scenery(target, target)) ? 'keep' : '';
          else if (!small) tone = bearing.has(target) && padded(target) || alone(target, area) && backdrop(target, true) ? 'plate' : name === 'canvas' && drawn(target) === 'full' ? 'keep' : chart(target) ? 'glyph' : '';
          // 刚垫上白底的、自己有白底的画布，压在它上面的字也要保持原样。
          if (tone !== was && (tone === 'plate' || tone && name === 'canvas')) seek(target);
          decide(target, css, tone);
        }
        settle();
      }, {threshold: [0, .1, .25, .5, .75, 1]});
      const look = node => { peek.unobserve(node); peek.observe(node); };

"""#
}
#endif
