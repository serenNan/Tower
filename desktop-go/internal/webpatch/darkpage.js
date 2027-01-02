// 白底网页由内核画成深色（开关见 chromium/TowerChromium.mm 的 Darken）；内核只看单个颜色，这段把压着深字的有色块、深色图标标出来，免得看不清。
(function tone(view) {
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

})(window)
