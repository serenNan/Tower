// 在网页的独立脚本环境里读控件；网页自己的脚本看不到也改不了这里。动手的部分在 page_act.js。
(() => {
if (globalThis.towerAgent) return;
const A = globalThis.towerAgent = {refs: [], stamp: '', known: null, mask: null, secrets: new Set()};

const element = node => node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
const squash = (text, limit) => (text || '').replace(/\s+/g, ' ').trim().slice(0, limit);
const up = node => node.parentElement || node.getRootNode().host || null;
// 从控件一路走到主文档，逐层给出「根 + 本层代表节点」
const layers = node => { const out = []; for (let at = node; at;) { const root = at.getRootNode(); out.push([root, at]); at = root.host; } return out; };
// 输入框、播放器这类自带控件的内层是浏览器自己画的，不是网页内容；只有下面这些标签网页才挂得了组件
const hosts = /^(?:article|aside|blockquote|body|div|footer|h[1-6]|header|main|nav|p|section|span|.*-.*)$/i;
const shade = node => hosts.test(node.tagName) ? node.shadowRoot || globalThis.towerShades?.get(node) || null : null;
const typing = 'input,textarea,[contenteditable=""],[contenteditable=true],[contenteditable=plaintext-only]';
const editable = node => node.matches(typing) || node.isContentEditable ? node : node.querySelector(typing) || shade(node)?.querySelector(typing) || null;
const read = node => node.matches('select') ? Array.from(node.selectedOptions, o => squash(o.label)).join('、')
  : 'value' in node && !node.matches('button') ? String(node.value ?? '') : node.innerText || '';
const attributes = ['action', 'method', 'target', 'enctype'];
// 控件指纹：读取时记一份，动手前再比一次。值会变，不算在内；提交到哪算
const print = node => JSON.stringify([node.tagName, node.getAttribute('role'), node.getAttribute('aria-label'), node.name, node.closest('a,area')?.href,
  node.matches('input,textarea,select') ? node.type : squash(node.innerText, 100), node.matches('button,input[type=submit],input[type=button]') ? node.value : null,
  node.form?.action, node.formAction, ...attributes.map(key => [node.form && Element.prototype.getAttribute.call(node.form, key), node.getAttribute('form' + key)])]);

const controls = 'input,textarea,select,button,[contenteditable]';
// 没有正式标签的输入框，用紧挨在前面的文字当名称；中间隔着别的控件就不算
const nearby = (node, limit = 60) => {
  for (let at = node, level = 0; at && level < 4; level++, at = up(at)) {
    let text = '';
    for (let side = at.previousSibling; side; side = side.previousSibling) {
      const box = side.nodeType === Node.ELEMENT_NODE;
      if (box && (side.matches(controls) || side.querySelector(controls))) return squash(text).slice(-limit);
      if (!box && side.nodeType !== Node.TEXT_NODE || box && side.matches('style,script')) continue;
      text = side.textContent + ' ' + text;
      if (text.length > 400) break;
    }
    if (squash(text, 1)) return squash(text).slice(-limit);
  }
  return '';
};
const toggles = 'input[type=checkbox],input[type=radio]';
// 组件库常把占位文字盖在输入框上、把原生勾选框缩没了另外画一个，点到外壳一样有效
const shell = node => {
  const toggle = node.matches(toggles);
  if (!toggle && node.matches('button,a,select,[role]:not([role=combobox],[role=textbox])')) return node;
  let best = node;
  const limit = Math.max(80, node.getBoundingClientRect().height * 3);
  for (let at = node.parentElement, level = 0; at && level < 6; at = at.parentElement, level++) {
    const {width, height} = at.getBoundingClientRect();
    if (at.querySelectorAll('input,textarea,select,button,a').length > 1 || height > limit) break;
    best = at;
    if (toggle && width >= 8 && height >= 8) break;
  }
  return best;
};
const checked = node => { const said = node.getAttribute('aria-checked'); return said ? (said === 'mixed' ? said : said === 'true') : 'checked' in node ? node.checked : null; };
// 浮在页面上的那一层：日历、菜单、弹出的列表
const layer = node => {
  for (let at = node; at && at !== at.ownerDocument.body; at = up(at)) {
    const {position, zIndex} = getComputedStyle(at);
    if (/absolute|fixed/.test(position) && zIndex !== 'auto') return at;
  }
  return null;
};

// 打进去的字显示成圆点的框
const covert = node => node.type === 'password' || !['', 'none', undefined].includes(getComputedStyle(node).webkitTextSecurity);
const about = ['autocomplete', 'name', 'id', 'aria-label', 'placeholder', 'title', 'label', 'type'];
const words1 = new RegExp('password|passwd|passcode|onetimecode|verif(?:y|ication)code|securitycode|smscode|authcode|creditcard|debitcard|cardnumber|cvv|cvc|otpcode|'
  + '(?:sms|login|email|mobile|phone|user|input|txt)otp|密码|验证码|校验码|动态码|短信码|安全码|口令');
const words2 = / (?:otp|csc|pin|pwd) | card (?:number|num|no) | cc (?:name|number|num|no|exp|csc|type|given|additional|family) /;
// own：只看控件自己怎么标注，不看旁边的文字
const sensitive = (node, name, own) => {
  const context = own ? '' : nearby(node, 4000);
  const hints = own ? [] : [name, context.slice(0, 100), context.slice(-400)];
  for (const [, at] of layers(node)) hints.push(...about.map(key => at.getAttribute(key)));
  // 下拉框写 new-password 只是为了关掉浏览器自动填充，不是密码框
  if (node.matches('input[role=combobox]:not([type=password])') && node.autocomplete === 'new-password') hints.splice(hints.indexOf('new-password'), 1);
  for (const label of node.labels || []) hints.push(label.textContent);
  for (const id of (node.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean)) hints.push(node.getRootNode().getElementById?.(id)?.textContent);
  // 同一个词有 otpCode、otp-code、OTP code 几种写法：拆成单词比一次，去掉分隔再比一次
  const plain = hints.map(value => (value || '').normalize('NFKC').replace(/[\u200b-\u200d]/g, '')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z])([A-Z][a-z])/g, '$1 $2').toLowerCase());
  return words1.test(plain.map(value => value.replace(/[\s_\-.:*/]+/g, '')).join('|')) || words2.test(plain.map(value => ' ' + value.replace(/[^a-z0-9]+/g, ' ') + ' ').join('|'))
    || plain.some(value => /(?:^|[^a-z])cc-/.test(value)) || covert(node) || !own && !!A.mask?.words.includes(read(node));
};
const marked = node => /username|email|tel/.test(node.autocomplete) || node.type === 'email' || Array.from(node.labels || []).some(label => squash(label.textContent, 1))
  || ['placeholder', 'aria-label', 'aria-labelledby', 'title'].some(key => node.getAttribute(key));
const coded = node => /captcha/i.test([node.name, node.id]) || !marked(node) && /(?:验证码|校验码|动态码)[\s:：*]*$/.test(nearby(node));
// 能不能往里输入。代填时密码只进显示成圆点的框，账号框只看它自己是不是验证码、卡号
const barred = (node, name, granted) => granted === 'password' ? !covert(node) : sensitive(node, name, granted === 'account') || granted === 'account' && coded(node);

const paper = node => node.ownerDocument.contentType === 'application/pdf';
const inner = node => { try { return node.contentDocument; } catch { return null; } };
const fields = ':is(input:not([type=button],[type=submit],[type=reset],[type=checkbox],[type=radio],[type=image],[type=file],[type=hidden]),'
  + 'textarea,select,[contenteditable=""],[contenteditable=true],[contenteditable=plaintext-only],[role=slider],[role=spinbutton],[role=combobox],[role=searchbox],[role=textbox])';
// 走遍主文档、组件和同源框架；别家网站的框架进不去，交给 blocked
const walk = (root, visit, blocked, enter) => {
  enter?.(root);
  for (const node of root.querySelectorAll('*')) {
    if (shade(node)) walk(shade(node), visit, blocked, enter);
    if (node.matches('iframe,frame,object,embed')) { const doc = inner(node); if (doc) walk(doc, visit, blocked, enter); else if (!paper(node)) blocked?.(node); }
    else if (node.matches(fields) && sensitive(node, '')) visit(node);
  }
};
const values = node => [read(node), node.getAttribute('aria-valuetext'), node.getAttribute('aria-valuenow')]
  .filter(value => value?.length >= 3 && (!node.matches('select') || /\d{3}/.test(value)));

const escape = text => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
// 页面上敏感字段的当前值和代填过的密码，出现在哪都遮掉
const learn = () => walk(document, node => values(node).forEach(value => { A.secrets.add(value); A.secrets.add(squash(value)); }));
const hide = text => {
  text = String(text ?? '');
  if (A.mask?.pattern) text = text.replace(new RegExp(A.mask.pattern, 'gi'), '…');
  for (const secret of [...A.secrets].sort((a, b) => b.length - a.length)) {
    if (secret.length > 3) text = text.replaceAll(secret, '…');
    else if (secret.length === 3) text = text.replace(new RegExp(`(?<![0-9A-Za-z])${escape(secret)}(?![0-9A-Za-z])`, 'g'), '…');
  }
  return text;
};
// 先遮再截：恰好被截断的验证码认不出来，会漏出前几位
const clip = (text, limit) => hide(squash(text)).slice(0, limit);

const FIELD = ['textbox', 'searchbox', 'spinbutton', 'combobox', 'slider'], CHOICE = ['option', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'treeitem'];
const CONTROL = ['button', 'link', 'checkbox', 'radio', 'switch', 'tab', ...CHOICE];
const INPUT = {checkbox: 'checkbox', radio: 'radio', button: 'button', submit: 'button', reset: 'button', image: 'button', file: 'button', range: 'slider', number: 'spinbutton',
  search: 'searchbox', date: 'date', 'datetime-local': 'datetime', time: 'time', month: 'date', week: 'date', color: 'color'};
const role = node => {
  const said = (node.getAttribute('role') || '').trim().split(/\s+/)[0];
  if (FIELD.includes(said) || CONTROL.includes(said)) return said;
  if (node.matches('input')) return node.type === 'hidden' ? '' : node.list ? 'combobox' : INPUT[node.type] || 'textbox';
  if (node.matches('textarea')) return 'textbox';
  if (node.matches('select')) return 'combobox';
  if (node.matches('button,summary')) return 'button';
  if (node.matches('a[href],area[href]')) return 'link';
  return node.isContentEditable && !node.parentElement?.isContentEditable ? 'textbox' : '';
};
const kind = what => what === 'text' ? 'text' : CONTROL.includes(what) ? 'control' : 'field';
const visible = node => node.checkVisibility({visibilityProperty: true}) && !node.closest('[aria-hidden=true],[inert]');
const pictured = node => Array.from(node.querySelectorAll('img[alt],svg title,[aria-label]'), at => at.getAttribute('aria-label') || at.getAttribute('alt') || at.textContent).join(' ');
const label = (node, what) => {
  const root = node.getRootNode(), by = (node.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map(id => root.getElementById?.(id)?.textContent || '').join(' ');
  const named = squash(by) || squash(node.getAttribute('aria-label')) || squash(Array.from(node.labels || [], at => at.innerText).join(' '));
  if (named) return named;
  if (kind(what) === 'control') return squash(node.matches('input') ? node.value || node.alt || (node.type === 'file' ? '选择文件' : '') : node.innerText) || squash(pictured(node)) || squash(node.title);
  return squash(node.title);
};
const states = node => {
  const out = {}, on = (key, yes) => { if (yes) out[key] = true; };
  on('disabled', node.matches(':disabled') || !!node.closest('[aria-disabled=true]'));
  on('readonly', node.readOnly === true || node.getAttribute('aria-readonly') === 'true');
  on('required', node.required === true || node.getAttribute('aria-required') === 'true');
  on('selected', node.getAttribute('aria-selected') === 'true');
  on('invalid', !['false', null, ''].includes(node.getAttribute('aria-invalid')));
  on('focused', node.getRootNode().activeElement === node && node.ownerDocument.activeElement !== node.ownerDocument.body);
  if (node.matches(toggles) || node.hasAttribute('aria-checked')) out.checked = checked(node);
  if (node.hasAttribute('aria-expanded')) out.expanded = node.getAttribute('aria-expanded') === 'true';
  return out;
};

// 整页看得见的控件和文字，按页面顺序。框里的文字是它的值，可能是验证码，绝不当普通文字
const collect = () => {
  const items = [];
  let frames = 0;
  const words = (parent, text) => {
    text = squash(text);
    if (!/[\p{L}\p{N}\p{S}]/u.test(text)) return;
    const last = items.at(-1);
    if (last?.kind === 'text' && last.node === parent) last.name += ' ' + text; else items.push({node: parent, kind: 'text', role: 'text', name: text});
  };
  const visit = (node, quiet) => {
    if (node.nodeType === Node.TEXT_NODE) { if (!quiet) words(element(node), node.data); return; }
    if (node.nodeType !== Node.ELEMENT_NODE || node.matches('script,style,noscript,template,datalist,head')) return;
    if (node.matches('iframe,frame,object,embed')) {
      const doc = inner(node);
      if (doc?.body && visible(node)) visit(doc.body, quiet); else if (node.getClientRects().length && !doc) frames++;
      return;
    }
    const what = role(node), hidden = node.matches(toggles) || node.type === 'file';
    if (node.getAttribute('aria-hidden') === 'true' || !visible(hidden ? shell(node) : node)) { if (getComputedStyle(node).display !== 'contents' && getComputedStyle(node).visibility !== 'hidden') return; }
    else if (what) {
      const name = label(node, what), sort = kind(what);
      if (sort === 'field') { items.push({node, kind: sort, role: what, name}); if (what !== 'combobox' || node.matches('select,input')) return; quiet = true; }
      else { if (name || what === 'button') items.push({node, kind: sort, role: what, name}); quiet = true; }
    }
    if (node.matches('slot')) { const given = node.assignedNodes(); (given.length ? given : [...node.childNodes]).forEach(at => visit(at, quiet)); return; }
    for (const child of (shade(node) || node).childNodes) visit(child, quiet);
  };
  if (document.body) visit(document.body, false);
  // 标签文字紧挨着同名控件时只留控件
  const kept = items.filter((item, index) => item.kind !== 'text' || ![items[index - 1], items[index + 1]].some(near =>
    near && near.kind !== 'text' && !CHOICE.includes(near.role) && near.name.includes(item.name)));
  return {items: kept, frames};
};

const describe = (item, times) => {
  const {node} = item, field = node.matches('select') ? null : editable(node), input = item.kind === 'field';
  const secret = input && (sensitive(field || node, item.name) || !!field && field !== node && sensitive(node, ''));
  const hint = item.name || (input ? squash(node.placeholder || field?.placeholder) || nearby(node) || node.name || '' : '');
  const row = {role: item.role, name: clip(secret ? hint.replace(/\d{3,}/g, '…') : hint, 200) || '（无名称）', ...states(input && field || node)};
  if (secret) row.sensitive = true;
  else if (input) {
    row.value = clip(read(field || node), 500);
    if (!row.value && item.role === 'combobox') row.shown = clip(shell(node).innerText, 100) || undefined;
    if (node.matches('select')) row.options = Array.from(node.options, o => clip(o.label, 100)).slice(0, 60);
  }
  if (times.get(item.name) > 1 && item.kind === 'control') {
    const line = clip(node.closest('tr,[role=row],li,[role=listitem]')?.innerText, 60);
    if (line && line !== row.name) row.row = line;
  }
  return {row, ref: {node, kind: item.kind, role: item.role, name: item.name, print: print(node), sensitive: secret, password: input && covert(field || node)}};
};

const guarded = () => /^just a moment/i.test(document.title) || [...document.querySelectorAll('iframe')].some(frame =>
  /captcha-delivery\.com|hcaptcha\.com.*frame=challenge|recaptcha\/[a-z0-9]+\/bframe|arkoselabs\.com/.test(frame.src) && frame.offsetHeight > 200 && visible(frame));

const LIMIT = 400;
A.snapshot = ({filter}) => {
  learn();
  const {items, frames} = collect(), wanted = filter.toLowerCase(), times = new Map();
  for (const item of items) if (item.kind === 'control') times.set(item.name, (times.get(item.name) || 0) + 1);
  A.known = new Set(items.map(item => clip(item.name, 200)));
  let rows = items.map(item => item.kind === 'text' ? {row: {role: 'text', name: clip(item.name, 200)}, ref: item} : describe(item, times));
  // 敏感框里的内容对不上筛选也不说，免得靠筛选猜出验证码
  if (wanted) rows = rows.filter(({row}) => [row.name, row.value, row.shown].some(text => text?.toLowerCase().includes(wanted)));
  const total = rows.length;
  if (total > LIMIT) { let room = Math.max(0, LIMIT - rows.filter(({ref}) => ref.kind !== 'text').length); rows = rows.filter(({ref}) => ref.kind !== 'text' || room-- > 0).slice(0, LIMIT); }
  A.refs = rows.map(({ref}) => ref);
  A.stamp = Array.from(crypto.getRandomValues(new Uint8Array(3)), n => n.toString(16).padStart(2, '0')).join('');
  const out = {title: hide(document.title), items: rows.map(({row}, index) => ({...row, ref: `${A.stamp}:${index + 1}`}))};
  if (total > rows.length) out.omitted = `还有 ${total - rows.length} 项没列出，用 text 筛选`;
  if (paper(document.documentElement)) out.note = '这是 PDF，文字列不出来：用 screenshot 看画面，scroll 传 x、y 翻页';
  else if (frames) out.frames = `页面有 ${frames} 个内嵌框架，里面的内容读不到，其他网站的截图也看不到`;
  if (guarded()) out.verify = '网站要求真人验证，内容被挡在后面：请用户在 Mac 右侧网页里自己完成，完成后再读取。别反复刷新或重开，会越拦越严';
  out.password = A.refs.some(ref => ref.password);
  return out;
};

// 这段字现在在不在页面上
A.shows = ({text}) => { learn(); const names = collect().items.map(item => clip(item.name, 200)); A.known = new Set([...A.known || [], ...names]); return names.some(name => name.includes(squash(text, 200))); };
// 动作之后新冒出来的文字：保存成功、校验报错
A.fresh = () => {
  if (!A.known) return [];
  learn();
  const out = collect().items.map(item => clip(item.name, 200)).filter(name => name && !A.known.has(name) && A.known.add(name));
  return out.slice(0, 15);
};
A.title = () => { learn(); return hide(document.title); };

// 截图前把敏感字段、它们的回显和进不去的框架都遮掉；返回遮了几处，-1 是遮不住
A.veil = () => {
  const veiled = A.veiled ??= new Map(), found = new Set(), roots = [], add = node => {
    found.add(node);
    const look = getComputedStyle(node);
    if (!veiled.has(node) && (Number(look.opacity) < .1 || /, 0\)$/.test(look.color))) found.add(shell(node));
  };
  learn();
  walk(document, add, node => found.add(node), root => roots.push(root));
  for (const root of roots) {
    for (const field of root.querySelectorAll('input,textarea,select')) if (!found.has(field) && [read(field), field.placeholder].some(text => text && hide(text) !== text)) add(field);
    const texts = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (texts.nextNode()) { const {data, parentElement} = texts.currentNode; if (parentElement && !parentElement.matches('script,style') && hide(data) !== data) found.add(parentElement); }
  }
  let fresh = 0;
  for (const node of found) {
    if (!veiled.has(node)) {
      fresh++;
      veiled.set(node, ['opacity', 'transition', 'animation'].map(key => [key, node.style.getPropertyValue(key), node.style.getPropertyPriority(key)]));
      for (const [key, value] of [['transition', 'none'], ['animation', 'none'], ['opacity', '0']]) node.style.setProperty(key, value, 'important');
    }
    if (!['', '0'].includes(getComputedStyle(node).opacity)) return -1;
  }
  return fresh;
};
A.unveil = () => {
  const back = (node, [key, value, priority]) => value ? node.style.setProperty(key, value, priority) : node.style.removeProperty(key);
  // 先还原透明度并让它生效，再还原过渡动画，免得字段慢慢浮现
  for (const [node, old] of A.veiled || []) { back(node, old[0]); void getComputedStyle(node).opacity; }
  for (const [node, old] of A.veiled || []) old.slice(1).forEach(entry => back(node, entry));
  A.veiled = null;
};

Object.assign(A, {lib: {shade, element, squash, up, layers, editable, read, print, shell, checked, layer, covert, sensitive, barred, toggles, collect, clip, CHOICE, visible, learn, inner}});
})();
