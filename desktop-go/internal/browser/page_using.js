// 收起的网页能不能放掉：有填了还没发出去的字、正放着声音，或嵌着一块看不进去的别家页面，就先留着。只答是或不是，内容不带出来。
// 换上新页面时先跑一遍（watch），记下用户往哪些框里打过字：有的网站会把框的「原来的字」跟着改，光比对看不出来。
const mine = globalThis.towerTyped || (globalThis.towerTyped = {boxes: new Set(), pages: new WeakSet(), missed: !watch});  // missed：打字时没人留意，说不准
const inner = frame => { try { return frame.contentDocument } catch { return null } };
const hear = page => {
  if (!page || mine.pages.has(page)) return;
  mine.pages.add(page);
  page.addEventListener('input', event => {
    for (const box of mine.boxes) if (!box.isConnected) mine.boxes.delete(box);
    const at = event.composedPath()[0];
    if (at.localName !== 'select') mine.boxes.add(at);
  }, true);
  page.addEventListener('load', event => { if (event.target.localName === 'iframe') hear(inner(event.target)) }, true);
};
const all = [];
const walk = root => {
  if (!root) return;
  hear(root.nodeType === Node.DOCUMENT_NODE ? root : null);
  for (const node of root.querySelectorAll('*')) {
    all.push(node);
    if (node.shadowRoot) walk(node.shadowRoot);
    if (node.localName === 'iframe') walk(inner(node));
  }
};
walk(document);
if (watch) return false;
const skip = /^(hidden|submit|button|image|reset|checkbox|radio|range|color)$/;
const box = node => /^(input|textarea)$/.test(node.localName) && !skip.test(node.type);
const typed = node => box(node) ? !node.readOnly && !node.disabled && node.value !== node.defaultValue
  : node.isContentEditable && !node.parentElement?.isContentEditable && !!node.textContent.trim();
const loud = node => /^(audio|video)$/.test(node.localName) && !node.paused && !node.ended && !node.muted && node.volume > 0;
const sealed = node => node.localName === 'iframe' && !inner(node) && (node.clientWidth >= 300 && node.clientHeight >= 200 || node === document.activeElement);  // 正停在里面的，多半在登录、付款
return mine.missed || [...mine.boxes].some(node => node.isConnected && !!(box(node) ? node.value : node.textContent || '').trim()) ||
  all.some(node => typed(node) || loud(node) || sealed(node));
