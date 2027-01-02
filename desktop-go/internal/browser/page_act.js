// 在网页里动手：点击、填写、选下拉、按键、滚动。每一步先复核控件还是读到的那个，再动手，动完回读。
(() => {
const A = globalThis.towerAgent;
if (A.act) return;
const {shade, element, squash, up, layers, editable, read, print, shell, checked, layer, covert, sensitive, barred, toggles, collect, clip, CHOICE, visible, learn, inner} = A.lib;

class Refused extends Error {}
const refuse = (text, done) => { const error = new Refused(text); error.done = done; throw error; };
const SECRET = '密码、验证码类字段只能由用户自己填写；登录密码可以用 login 填用户存好的';
// 每等一次都看看是不是被叫停了，或者已经换成下一个动作
const sleep = ms => { const mine = A.turn; return new Promise(done => setTimeout(done, ms)).then(() => { if (A.halt || A.turn !== mine) refuse('已停下', true); }); };

const entry = text => {
  const [stamp, number] = text.split(':');
  return A.stamp && stamp === A.stamp && A.refs[number - 1] || refuse('引用失效，请重新读取页面');
};
const check = ref => {
  if (!ref.node.isConnected) refuse('控件已不在页面上，请重新读取');
  if (ref.print && print(ref.node) !== ref.print) refuse('控件已变化，请重新读取页面');
  if (ref.kind === 'text' && !squash(ref.node.textContent).includes(ref.name.slice(0, 100))) refuse('这段文字已变化，请重新读取页面');
  if (ref.node.matches(':disabled') || ref.node.closest('[aria-disabled=true],[inert]')) refuse('控件已禁用');
};

// 鼠标在内嵌框架里的坐标以框架自己为准
const deepest = (doc, x, y) => { let at = doc.elementFromPoint(x, y); while (at && shade(at)) { const next = shade(at).elementFromPoint(x, y); if (!next || next === at) break; at = next; } return at; };
// 控件在内嵌框架里时，外面每一层都要露着；被盖住就返回盖着它的东西
const veil = (view, x, y) => {
  for (let at = view; at !== window && at.frameElement; at = at.parent) {
    const frame = at.frameElement, box = frame.getBoundingClientRect();
    x += box.left + frame.clientLeft; y += box.top + frame.clientTop;
    const hit = deepest(frame.ownerDocument, x, y);
    if (hit !== frame) return hit || frame;
  }
  return null;
};
// 找一个真能点到的位置：控件自己、它的外壳、它的标签；都被挡住就说被什么挡住
const aim = (ref, field) => {
  const main = field || ref.node, view = main.ownerDocument.defaultView, cover = shell(main);
  const seen = (at, x, y) => layers(at).every(([root, layered]) => { const hit = root.elementFromPoint(x, y); return hit && (hit === layered || layered.contains(hit) || at === main && cover.contains(hit)); });
  const places = [main, ...(main.matches('input,textarea,[role=combobox]') ? [cover] : []), ...(main.labels || [])];
  const {top: above, bottom: below} = cover.getBoundingClientRect(), edge = above < 80 || below > view.innerHeight - 80;
  for (const block of edge && !layer(main) ? ['center', 'nearest'] : ['nearest', 'center']) for (const at of places) {
    at.scrollIntoView({block, inline: 'nearest', behavior: 'instant'});
    let boxes = [...at.getClientRects()];
    if (!boxes.length) { const range = at.ownerDocument.createRange(); range.selectNodeContents(at); boxes = [...range.getClientRects()]; }
    for (const box of boxes.slice(0, 20)) {
      const left = Math.max(0, box.left), top = Math.max(0, box.top), width = Math.min(view.innerWidth, box.right) - left, height = Math.min(view.innerHeight, box.bottom) - top;
      if (width < 1 || height < 1) continue;
      for (const [a, b] of [[.5, .5], [.2, .5], [.8, .5], [.5, .2], [.5, .8]]) {
        const x = left + width * a, y = top + height * b;
        if (seen(at, x, y) && !veil(view, x, y)) return {x, y, node: deepest(main.ownerDocument, x, y)};
      }
    }
  }
  const box = main.getBoundingClientRect(), midX = box.left + box.width / 2, midY = box.top + box.height / 2;
  const over = veil(view, midX, midY) || deepest(main.ownerDocument, midX, midY);
  const popup = over && (over.closest('dialog,[role=dialog],[role=alertdialog],[aria-modal=true]') || layer(over)), blocker = popup || over;
  const text = blocker && clip(blocker.getAttribute('aria-label') || (blocker.isContentEditable || blocker.querySelector('[contenteditable]') ? '' : blocker.innerText), 40);
  if (text) refuse(`控件被「${text}」挡住，${popup && !popup.contains(main) && !popup.matches('[aria-modal=true],dialog:modal') ? '它是浮层，不用的话按 Escape 或点空白处收起' : '先处理它'}`);
  refuse('控件被遮挡或不在画面内');
};

const fire = (node, type, Kind, more) => node.dispatchEvent(new Kind(type, {bubbles: !/enter$|leave$/.test(type), cancelable: true, composed: true, view: window, ...more}));
const pointer = {pointerId: 1, pointerType: 'mouse', isPrimary: true, width: 1, height: 1};
let last = null;  // 鼠标上次停在哪个控件上
const move = ({node, x, y}) => {
  const at = {clientX: x, clientY: y, screenX: x, screenY: y};
  if (last !== node) {
    if (last?.isConnected) { fire(last, 'pointerout', PointerEvent, {...pointer, ...at, relatedTarget: node}); fire(last, 'mouseout', MouseEvent, {...at, relatedTarget: node}); }
    for (let old = last; old?.isConnected && !old.contains(node); old = up(old)) { fire(old, 'pointerleave', PointerEvent, {...pointer, ...at}); fire(old, 'mouseleave', MouseEvent, at); }
    fire(node, 'pointerover', PointerEvent, {...pointer, ...at}); fire(node, 'mouseover', MouseEvent, at);
    const into = [];
    for (let now = node; now && !(last?.isConnected && now.contains(last)); now = up(now)) into.unshift(now);
    for (const now of into) { fire(now, 'pointerenter', PointerEvent, {...pointer, ...at}); fire(now, 'mouseenter', MouseEvent, at); }
    last = node;
  }
  fire(node, 'pointermove', PointerEvent, {...pointer, ...at}); fire(node, 'mousemove', MouseEvent, at);
};
const active = node => { let at = node.ownerDocument.activeElement; while (at && shade(at)?.activeElement) at = shade(at).activeElement; return at; };
// 窗口不在前台时换焦点网页收不到通知，自己补上
const focus = node => {
  const old = active(node);
  if (old === node) return;
  let told = false;
  const hear = () => { told = true; };
  node?.addEventListener('focus', hear, {once: true});
  if (node) node.focus({preventScroll: true}); else old?.blur();
  node?.removeEventListener('focus', hear);
  if (told || node && active(node) !== node || !document.hasFocus() === false) return;
  const plain = {bubbles: false, composed: true}, bubbling = {bubbles: true, composed: true};
  if (old && old !== old.ownerDocument.body) { old.dispatchEvent(new FocusEvent('blur', {...plain, relatedTarget: node})); old.dispatchEvent(new FocusEvent('focusout', {...bubbling, relatedTarget: node})); }
  if (node) { node.dispatchEvent(new FocusEvent('focus', {...plain, relatedTarget: old})); node.dispatchEvent(new FocusEvent('focusin', {...bubbling, relatedTarget: old})); }
};
const focusable = 'input:not(:disabled),textarea:not(:disabled),select:not(:disabled),button:not(:disabled),a[href],summary,iframe,[tabindex],[contenteditable=""],[contenteditable=true],[contenteditable=plaintext-only]';
// 返回目标有没有收到完整的一次点击
const press = spot => {
  move(spot);
  const {node, x, y} = spot, at = {clientX: x, clientY: y, screenX: x, screenY: y, button: 0, detail: 1};
  fire(node, 'pointerdown', PointerEvent, {...pointer, ...at, buttons: 1});
  if (fire(node, 'mousedown', MouseEvent, {...at, buttons: 1})) {
    let to = node;
    while (to && !to.matches(focusable)) to = up(to);
    const labelled = node.closest('label')?.control;
    if (to || !labelled) focus(to || null) ;
  }
  if (!node.isConnected) return false;
  fire(node, 'pointerup', PointerEvent, {...pointer, ...at}); fire(node, 'mouseup', MouseEvent, at);
  if (!node.isConnected) return false;
  fire(node, 'click', PointerEvent, {...pointer, ...at});
  return true;
};
const HALF = '按下后控件就被页面换掉或停用了，没有收到完整的点击，请读取核对';

// 交给内核真点：给出整页的坐标，记着该谁收到；点完由 A.pressed 收尾
let pending = null;
const aimed = (spot, hover, done) => {
  let {x, y, node} = spot;
  const view = node.ownerDocument.defaultView, hosts = [node], saw = {came: false, click: false};
  for (let at = view; at !== window && at.frameElement; at = at.parent) { const frame = at.frameElement, box = frame.getBoundingClientRect(); x += box.left + frame.clientLeft; y += box.top + frame.clientTop; }
  for (let root = node.getRootNode(); root.host; root = root.host.getRootNode()) hosts.push(root.host);
  const hear = event => { if (!event.isTrusted) return; saw.came = true; if (event.type === 'click' && event.composedPath().some(at => hosts.includes(at))) saw.click = true; };
  const kinds = hover ? ['pointermove'] : ['pointerdown', 'click'], views = new Set([view, window]);
  for (const kind of kinds) for (const at of views) at.addEventListener(kind, hear, true);
  pending?.stop();
  pending = {spot, hover, saw, done, stop: () => { for (const kind of kinds) for (const at of views) at.removeEventListener(kind, hear, true); }};
  return {ok: true, aimed: [x, y]};
};
// sent：内核已经点下去了。这时网页没收到也不再补点，说不定点了两次
A.pressed = ({sent}) => {
  const now = pending;
  pending = null;
  if (!now) return {ok: true};
  now.stop();
  if (now.hover) { if (!now.saw.came) move(now.spot); return {ok: true}; }
  if (sent && !now.saw.came) return {ok: true, note: '点下去了，但没看到网页收到这一下，请读取核对，不要直接再点'};
  return now.done(sent ? now.saw.click : press(now.spot));
};

const click = (ref, {hover, real} = {}) => {
  check(ref);
  if (!hover && ref.node.matches('select')) refuse('这是下拉框，请用 select 选择');
  if (!hover && ref.node.type === 'file') refuse('这是选文件的控件，传文件用 upload');
  const spot = aim(ref);
  const done = whole => {
    const out = whole ? {ok: true} : {ok: true, note: HALF};
    if (whole && ['checkbox', 'radio', 'switch'].includes(ref.role) && ref.node.isConnected) out.checked = checked(ref.node);
    return out;
  };
  if (real) return aimed(spot, hover, done);
  if (hover) { move(spot); return {ok: true}; }
  return done(press(spot));
};
const point = ({x, y, hover, real}) => {
  if (x >= innerWidth || y >= innerHeight) refuse('坐标不在网页画面内，请按最新截图取点');
  let doc = document, node = deepest(doc, x, y);
  for (let frame; (frame = node?.matches('iframe,frame') && inner(node)); ) { const box = node.getBoundingClientRect(); x -= box.left + node.clientLeft; y -= box.top + node.clientTop; doc = frame; node = deepest(doc, x, y); }
  if (!node) refuse('这个位置没有东西');
  if (node.matches('iframe,frame,object,embed')) refuse('这里是别的网站的内嵌框架，点不了，请用户自己点');
  if (!hover) {
    const what = node.closest('label')?.control || node;
    if (what.closest('select')) refuse('这是下拉框，请读取页面后用 select 选择');
    if (what.closest('input[type=file]')) refuse('这是选文件的控件，读取页面后用 upload 传文件');
  }
  const done = whole => whole ? {ok: true} : {ok: true, note: HALF};
  if (real) return aimed({node, x, y}, hover, done);
  if (hover) { move({node, x, y}); return {ok: true}; }
  return done(press({node, x, y}));
};

const SEGMENTED = 'input[type=date],input[type=time],input[type=month],input[type=week],input[type=datetime-local],input[type=color],input[type=range]';
const setter = node => Object.getOwnPropertyDescriptor((node.matches('textarea') ? HTMLTextAreaElement : HTMLInputElement).prototype, 'value').set;
const tell = (node, ...types) => types.forEach(type => node.dispatchEvent(type === 'input' ? new InputEvent(type, {bubbles: true, composed: true, inputType: 'insertText'}) : new Event(type, {bubbles: true, composed: true})));
const own = node => 'value' in node;
const all = node => { if (node.select) node.select(); else node.ownerDocument.getSelection().selectAllChildren(node); };
const NUMBERS = {Enter: 13, Tab: 9, Escape: 27, Backspace: 8, Delete: 46, ' ': 32, ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39, Home: 36, End: 35, PageUp: 33, PageDown: 34};
const keyEvent = (type, key, more = {}) => {
  const number = NUMBERS[key] || key.toUpperCase().charCodeAt(0), code = key === ' ' ? 'Space' : /^[a-z]$/i.test(key) ? 'Key' + key.toUpperCase() : /^\d$/.test(key) ? 'Digit' + key : NUMBERS[key] ? key : '';
  return new KeyboardEvent(type, {key, code, keyCode: number, which: number, charCode: type === 'keypress' ? key.charCodeAt(0) : 0, bubbles: true, cancelable: true, composed: true, view: window, ...more});
};

// 焦点已在目标上：全选、输入、回读
const replace = async (ref, field, text, granted) => {
  if (barred(field, ref.name, granted)) refuse(granted ? '它像是验证码、卡号框，或者密码框切成了明文，没有填；切回圆点再重新读取' : SECRET);
  focus(field);
  if (active(field) !== field) refuse('焦点没有落在目标输入框，没有输入');
  const before = read(field), doc = field.ownerDocument;
  text = text.replaceAll('\r\n', '\n');
  all(field);
  const key = text.slice(-1) || 'Backspace';
  field.dispatchEvent(keyEvent('keydown', key));
  if (text) doc.execCommand('insertText', false, text); else if (before) doc.execCommand('delete');
  // 有的框不认这种输入，直接写值再通知网页
  if (field.isConnected && own(field) && field.value !== text && field.value === before && before !== text) { setter(field).call(field, text); tell(field, 'input'); }
  field.dispatchEvent(keyEvent('keyup', key));
  await sleep(30);
  if (!field.isConnected) refuse('输入框被页面换掉了，读不到当前值', true);
  if (own(field)) tell(field, 'change');
  await sleep(0);
  if (!granted && sensitive(field, ref.name)) refuse('输入途中它变成了密码、验证码类字段，已停止，请用户自己填写', true);
  const value = read(field), settled = own(field) ? value : value.replace(/\n+$/, '');
  if (settled === text) return {ok: true, value};
  if (value === before) return {ok: false, value, error: '页面没有接受输入，值还是原来的'};
  return {ok: true, value, matched: false, note: '页面把内容改成了 value 里的样子，请核对'};
};
const target = ref => {
  check(ref);
  const field = editable(ref.node) || refuse('不是可输入的控件');
  if (field.readOnly || field.getAttribute('aria-readonly') === 'true') refuse('控件只读');
  return field;
};
const fill = async (ref, text, granted) => {
  const field = target(ref);
  if (barred(field, ref.name, granted)) refuse(granted ? '它像是验证码、卡号框，或者密码框切成了明文，没有填；切回圆点再重新读取' : SECRET);
  const spot = aim(ref, field);
  if (field.matches(SEGMENTED)) {
    setter(field).call(field, text); tell(field, 'input', 'change');
    const value = read(field);
    return value === text ? {ok: true, value} : refuse(`页面不接受这个写法，现在是「${value}」；日期写 2026-01-31，时间写 09:30`, true);
  }
  press(spot);
  return replace(ref, field, text, granted);
};

const match = (wanted, names) => {
  const key = squash(wanted, 200).toLowerCase(), pool = names.map(name => squash(name, 200).toLowerCase());
  for (const test of [name => name === key, name => name.startsWith(key), name => name.includes(key)]) {
    const hits = pool.flatMap((name, index) => test(name) ? [index] : []);
    if (hits.length) return hits.length === 1 ? hits[0] : -1;
  }
  return -1;
};
const none = (wanted, names) => ({ok: false, error: names.length ? `没有唯一匹配「${wanted}」的选项，没有选` : '没有出现可选项', ...names.length && {options: names.slice(0, 40).map(name => clip(name, 200))}});
// 选项是不是这个下拉框自己的：声明了列表就以声明为准；没声明返回 null
const linked = (node, option) => {
  const lists = [];
  let declared = false;
  for (const at of new Set([node, editable(node)].filter(Boolean))) for (const id of `${at.getAttribute('aria-controls') || ''} ${at.getAttribute('aria-owns') || ''}`.split(/\s+/).filter(Boolean)) {
    declared = true;
    const list = at.getRootNode().getElementById?.(id) || at.ownerDocument.getElementById(id);
    if (list) lists.push(list);
  }
  if (!lists.length) return declared ? false : null;
  return lists.some(list => { const popup = layer(list); return list.contains(option) || !!popup && !popup.contains(node) && popup.contains(option); });
};
const showing = node => { const field = editable(node); return [field ? read(field) : '', squash(shell(node).innerText)]; };
const shorter = wanted => { const full = squash(wanted, 200); return [...new Set(['(（', ',，', ' (（,，'].map(marks => { const cut = [...full].findIndex(c => marks.includes(c)); return cut < 0 ? '' : full.slice(0, cut).trim(); }).filter(word => word.length > 1))]; };

const choose = async (ref, wanted) => {
  check(ref);
  const node = ref.node, field = editable(node), end = Date.now() + 16000;
  if (ref.sensitive || ref.kind === 'field' && sensitive(field || node, ref.name)) refuse(SECRET);
  if (node.matches('select')) {
    const names = Array.from(node.options, o => squash(o.label || o.value)), index = match(wanted, names);
    if (index < 0) return none(wanted, names);
    if (node.options[index].disabled || node.options[index].parentElement.disabled) refuse('该选项不可选');
    aim(ref);
    Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'selectedIndex').set.call(node, index);
    tell(node, 'input', 'change');
    const now = node.selectedOptions[0], value = clip(read(node), 500);
    return now && squash(now.label || now.value) === names[index] ? {ok: true, selected: clip(names[index], 200), value} : {ok: false, value, error: '页面没有接受这个选项，现在是 value 里的内容'};
  }
  if (node.list) {
    const options = [...node.list.options], names = options.map(o => squash(o.label || o.value));
    let index = match(wanted, names);
    if (index < 0) index = match(wanted, options.map(o => o.value));
    if (index < 0) return none(wanted, names);
    const out = await fill(ref, options[index].value);
    return out.ok ? {...out, selected: clip(names[index], 200)} : out;
  }
  if (ref.kind === 'control' && !node.matches('[aria-expanded],[aria-haspopup]')) refuse('它不像下拉框，请先 click，再读取出现的选项');
  const was = showing(node), before = new Set(collect().items.map(item => item.node));
  const typable = field && !field.readOnly && ref.kind === 'field';
  // 展开后新出现的都算候选；原本就在的，只认声明属于这个下拉框的。没标角色的自绘列表认新出现的文字
  const pool = () => {
    const items = collect().items, mine = items.filter(({node: at, role}) => CHOICE.includes(role) && (before.has(at) ? role === 'option' && linked(node, at) : linked(node, at) !== false));
    return mine.length ? mine : items.filter(({node: at, kind}) => kind === 'text' && !before.has(at) && linked(node, at) !== false && !shell(node).contains(at));
  };
  // 不是一字不差的，要停留半秒还是只有它对得上才算：候选可能还在往外冒
  const find = async ms => {
    const stop = Math.min(end, Date.now() + ms), key = squash(wanted, 200).toLowerCase();
    let hit = null, since = 0, names = [];
    while (Date.now() < stop + (hit ? 600 : 0)) {
      await sleep(80);
      const items = pool();
      names = items.map(item => item.name);
      const index = match(wanted, names), now = index < 0 ? null : items[index];
      if (now?.node !== hit?.node) { hit = now; since = Date.now(); }
      if (hit && (hit.name.toLowerCase() === key || Date.now() - since > 500)) return {hit, names};
    }
    return {hit: null, names};
  };
  let found = {hit: null, names: []}, tried = [];
  const opened = pool();
  if (match(wanted, opened.map(item => item.name)) >= 0 && node.getAttribute('aria-expanded') === 'true') found = await find(700);
  if (!found.hit) { press(aim(ref, field)); found = await find(typable ? 700 : 2000); }
  if (!found.hit && typable && !found.names.some(name => name.toLowerCase().includes(squash(wanted).toLowerCase()))) {
    for (const word of [wanted, ...shorter(wanted)]) {
      if (end - Date.now() < 2000) break;
      if (!(await replace(ref, field, word)).ok) continue;
      if (word !== wanted) tried.push(word);
      const next = await find(word === wanted ? 5000 : 3000);
      if (next.hit || next.names.length) found = next;
      if (next.hit) break;
    }
  }
  // 什么都没出现，可能是下拉原本开着、第一下把它关了，再点一次
  if (!found.hit && !found.names.length) { press(aim(ref, field)); found = await find(2500); }
  if (!found.hit) {
    const out = none(wanted, found.names);
    if (tried.length) out.error += `（打全名没搜到，也换短词${tried.map(word => `「${word}」`).join('')}搜过）`;
    if (typable) Object.assign(out, {value: clip(showing(node).find(Boolean), 500), note: '框里现在是 value 里的内容，不对就 clear 或重选'});
    return out;
  }
  const {hit} = found, name = clip(hit.name, 200), prior = node.isConnected ? showing(node) : was;
  const whole = press(aim({node: hit.node}));
  await sleep(150);
  const now = node.isConnected ? showing(node) : ['', squash(shell(node).innerText)], key = squash(hit.name).toLowerCase();
  const took = now.some((text, at) => { const said = squash(text).toLowerCase(); return said && said !== squash(prior[at]).toLowerCase() && (said.includes(key) || said.length > 1 && key.includes(said)); })
    || hit.node.isConnected && hit.node.getAttribute('aria-selected') === 'true';
  const value = clip(now.find(Boolean), 500);
  return took ? {ok: true, value, selected: name} : {ok: true, value, clicked: name, note: whole ? '已点选项，但框里没有因此变成它，请读取核对' : '按下后选项就消失了，没有收到完整的点击，请读取核对'};
};

const ALIAS = {esc: 'Escape', escape: 'Escape', return: 'Enter', enter: 'Enter', tab: 'Tab', backspace: 'Backspace', delete: 'Delete', space: ' ', up: 'ArrowUp', down: 'ArrowDown', left: 'ArrowLeft', right: 'ArrowRight',
  arrowup: 'ArrowUp', arrowdown: 'ArrowDown', arrowleft: 'ArrowLeft', arrowright: 'ArrowRight', home: 'Home', end: 'End', pageup: 'PageUp', pagedown: 'PageDown', a: 'a', z: 'z'};
const MODS = {alt: 'altKey', option: 'altKey', control: 'ctrlKey', ctrl: 'ctrlKey', meta: 'metaKey', command: 'metaKey', cmd: 'metaKey', shift: 'shiftKey'};
const scroller = node => { for (let at = node; at; at = up(at)) if (at.scrollHeight > at.clientHeight + 1 && /auto|scroll|overlay/.test(getComputedStyle(at).overflowY)) return at; return node.ownerDocument.scrollingElement; };
// 按键的效果本来由系统做，脚本发的不会有，这里照着做一遍
const effect = (node, key, mods) => {
  const doc = node.ownerDocument, input = editable(node) === node, lines = input && !node.matches('input'), button = node.matches('button,summary,[type=button],[type=submit],[role=button]');
  if (mods.metaKey || mods.ctrlKey) { if (key === 'a' && input) all(node); else if (key === 'a') doc.execCommand('selectAll'); else doc.execCommand('undo'); return; }
  if (key === 'Enter') {
    if (lines) doc.execCommand(node.matches('textarea') ? 'insertText' : 'insertParagraph', false, '\n');
    else if (button || node.matches('a[href]')) node.click();
    else if (node.form) { const submit = node.form.querySelector('button:not([type]),[type=submit],[type=image]') || [...node.form.elements].find(at => at.type === 'submit'); if (submit) submit.disabled || submit.click(); else node.form.requestSubmit(); }
  } else if (key === 'Tab') {
    const stops = [...doc.querySelectorAll(focusable)].filter(at => at.tabIndex >= 0 && visible(at)), next = stops.indexOf(node) + (mods.shiftKey ? -1 : 1);
    if (stops.length) focus(stops[(next + stops.length) % stops.length]);
  } else if (key === ' ') { if (input && !node.matches(toggles)) doc.execCommand('insertText', false, ' '); else if (button || node.matches(toggles)) node.click(); else doc.scrollingElement.scrollBy(0, innerHeight * .9); }
  else if (key === 'Escape') node.closest('dialog:modal')?.close();
  else if (input && !node.matches(toggles) && (key === 'Backspace' || key === 'Delete')) doc.execCommand(key === 'Backspace' ? 'delete' : 'forwardDelete');
  else if (node.matches('input[type=number],input[type=range]') && /^Arrow(Up|Down)$/.test(key)) { key === 'ArrowUp' ? node.stepUp() : node.stepDown(); tell(node, 'input', 'change'); }
  else if (node.matches('input[type=radio]') && key.startsWith('Arrow')) {
    const group = [...node.getRootNode().querySelectorAll('input[type=radio]')].filter(at => at.name === node.name && at.form === node.form && !at.disabled);
    const next = group[(group.indexOf(node) + (/Up|Left/.test(key) ? -1 : 1) + group.length) % group.length];
    focus(next); next.click();
  } else if (input && !node.matches('select')) { if (node.setSelectionRange && /text|search|url|tel|password|textarea/.test(node.type)) { const at = {Home: 0, End: node.value.length}[key]; if (at !== undefined) node.setSelectionRange(at, at); } }
  else {
    const box = scroller(node), page = box.clientHeight * .9;
    const by = {ArrowUp: [0, -40], ArrowDown: [0, 40], ArrowLeft: [-40, 0], ArrowRight: [40, 0], PageUp: [0, -page], PageDown: [0, page], Home: [0, -1e7], End: [0, 1e7]}[key];
    if (by) box.scrollBy({left: by[0], top: by[1], behavior: 'instant'});
  }
};
const type = async (ref, text) => {
  const parts = text.toLowerCase().split('+'), key = ALIAS[parts.pop()], mods = {};
  for (const part of parts) { if (!MODS[part]) mods.bad = true; else mods[MODS[part]] = true; }
  if (!key || mods.bad || /^[az]$/.test(key) !== !!(mods.metaKey || mods.ctrlKey)) refuse('不支持这个按键。可用 Enter、Tab、Shift+Tab、Escape、方向键、Home、End、PageUp、PageDown、Backspace、Delete、Space、Command+A');
  let node = document.body;
  if (ref) { check(ref); node = editable(ref.node) || ref.node; node.scrollIntoView({block: 'nearest', behavior: 'instant'}); focus(node); if (active(node) !== node) refuse('这个控件拿不到焦点，没有按键'); }
  else {
    node = active(document.body) || document.body;
    for (let doc; node.matches('iframe,frame') && (doc = inner(node)); ) node = active(doc.body) || doc.body;
    if (node.matches('iframe,frame,object,embed')) refuse('看不出焦点在哪个控件上，没有按键；请传 ref');
  }
  const input = editable(node) === node && !node.matches(toggles);
  if (input && !['Tab', 'Escape'].includes(key) && (key !== 'Enter' || !node.matches('input')) && sensitive(node, ref?.name)) refuse(SECRET);
  const go = node.dispatchEvent(keyEvent('keydown', key, mods)) && (key.length > 1 && key !== 'Enter' || node.dispatchEvent(keyEvent('keypress', key === 'Enter' ? '\r' : key, {...mods, key})));
  if (go && node.isConnected) effect(node, key, mods);
  const now = active(document.body) || node;
  (node.isConnected ? node : now).dispatchEvent(keyEvent('keyup', key, mods));
  await sleep(30);
  return {ok: true};
};

const scroll = (ref, x, y) => {
  let node = ref ? (check(ref), ref.node) : deepest(document, innerWidth / 2, innerHeight / 2) || document.body;
  const page = document.scrollingElement;
  let box = page;
  if (ref) for (box = node; box && box !== page; box = up(box)) if ((box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1) && /auto|scroll|overlay/.test(getComputedStyle(box).overflow)) break;
  box ||= page;
  const before = [box.scrollLeft, box.scrollTop];
  if (node.dispatchEvent(new WheelEvent('wheel', {deltaX: x, deltaY: y, bubbles: true, cancelable: true, composed: true, view: window}))) box.scrollBy({left: x, top: y, behavior: 'instant'});
  const out = {ok: true, position: `${box === page ? '页面' : '这一块'}滚动到 ${Math.round(box.scrollTop)} / ${Math.max(0, box.scrollHeight - box.clientHeight)}`};
  if (before[0] === box.scrollLeft && before[1] === box.scrollTop) out.note = ref ? '没有移动，可能已经到头' : '整页没有移动，可能要在内部区域滚动：传该区域里任一项的 ref';
  return out;
};

const slot = ref => { check(ref); const field = editable(ref.node); return !field?.matches('input') ? null : covert(field) ? 'password' : field.autocomplete === 'organization' ? 'company' : 'user'; };
A.slots = ({refs}) => ({ok: true, slots: refs.map(ref => slot(entry(ref)))});
const LABEL = {company: '公司', user: '账号', password: '密码'};
// 把存好的账号填进指定的框；读回的内容就是账号密码，不往外带
A.login = async ({refs, login, site}) => {
  // 外壳以为的网站和这一页真正的网站要是同一个，才拿得出密码
  if (location.origin !== site) refuse('网页刚换了地址，没有填，请重新读取页面');
  const boxes = refs.map(entry).map(ref => ({ref, slot: slot(ref)}));
  if (login.company && !boxes.some(box => box.slot === 'company')) { const ref = A.refs.find(ref => ref.kind === 'field' && ref.node.isConnected && slot(ref) === 'company'); if (ref) boxes.unshift({ref, slot: 'company'}); }
  const filled = [];
  for (const {ref, slot: what} of boxes) {
    const text = login[what], grant = what === 'password' ? 'password' : 'account', before = filled.length ? `已填${filled.join('、')}，` : '';
    try {
      const {value} = await fill(ref, text, grant);
      if (value !== text && !(grant === 'account' && value?.toLowerCase() === text.toLowerCase())) refuse('页面没有原样接受');
    } catch (error) { if (error instanceof Refused) refuse(`${before}${LABEL[what]}没有填好：${error.message}`, true); throw error; }
    filled.push(LABEL[what]);
  }
  return {ok: true, filled};
};

// 选文件：文件已在外壳那头登记好，这里只管点出来
const upload = (ref, names) => {
  check(ref);
  const box = ref.node.matches('input[type=file]') ? ref.node : ref.node.querySelector?.('input[type=file]') || (ref.node.closest('label')?.control?.type === 'file' ? ref.node.closest('label').control : null);
  // 只核对写明了扩展名的限制；写成大类的交给网页自己查
  const rules = (box?.accept || '').split(',').map(rule => rule.trim().toLowerCase()).filter(Boolean), odd = names.filter(name => !rules.some(rule => name.toLowerCase().endsWith(rule)));
  if (rules.length && rules.every(rule => rule.startsWith('.')) && odd.length) refuse(`网页只收 ${rules.join(' ')}，${odd.join('、')} 不符合`);
  if (box) box.click(); else press(aim(ref));
  return {ok: true};
};

const fillClick = async (ref, next, text, real) => {
  if (ref.kind !== 'field' || next.role !== 'button' || ref.node === next.node) refuse('需要输入框和独立的按钮');
  check(next);
  if (!next.node.matches('button,input[type=submit],input[type=button]') || up(next.node)?.closest('a,label,select,[role~=button i],[role~=link i],[onclick]')) refuse('需要独立的原生按钮');
  const out = await fill(ref, text);
  if (!out.ok) return out;
  if (out.matched === false) return {...out, ok: false, error: '已填写，但页面改了内容，未点击'};
  try {
    check(next);
    const spot = aim(next), field = editable(ref.node);
    if (!field || read(field) !== out.value) refuse('输入内容刚变了');
    const done = whole => whole ? {...out, clicked: true} : {...out, ok: false, error: '已填写，但按钮按下后就被换掉或停用，没有收到完整的点击，请核对页面，不要自动重试'};
    return real ? {...out, ...aimed(spot, false, done)} : done(press(spot));
  } catch (error) { if (error instanceof Refused) return {ok: false, value: out.value, error: `已填写，点击未完成：${error.message}，请核对页面，不要自动重试`}; throw error; }
};

A.act = async ({action, ref, next, text, x, y, names, real}) => {
  const at = ref && entry(ref);
  switch (action) {
    case 'click': case 'hover': return at ? click(at, {hover: action === 'hover', real}) : point({x, y, hover: action === 'hover', real});
    case 'fill': return fill(at, text);
    case 'clear': return fill(at, '');
    case 'fill_click': return fillClick(at, entry(next), text, real);
    case 'select': return choose(at, text);
    case 'press': return type(at, text);
    case 'scroll': return scroll(at, x || 0, y || 0);
    case 'upload': return upload(at, names);
  }
  return {ok: false, error: '不支持该操作'};
};

// 外壳统一从这里进：带上代填过的密码名单，把「没让做」的原因变成回复，出门前再遮一遍
A.run = async (name, args, mask) => {
  A.mask = mask;
  A.turn = (A.turn || 0) + 1;
  A.halt = false;
  try {
    learn();
    const out = await A[name](args);
    if (out && typeof out === 'object' && !Array.isArray(out)) for (const key of ['value', 'error', 'note', 'selected', 'clicked']) if (typeof out[key] === 'string') out[key] = clip(out[key], 500);
    return out ?? null;
  } catch (error) {
    if (!(error instanceof Refused)) return {ok: false, error: '页面脚本出错，请重新读取页面', detail: String(error).slice(0, 200)};
    return {ok: false, error: clip(error.message, 500) + (error.done ? '（动作可能已生效，先核对，不要自动重试）' : '')};
  }
};
})();
