// 标题栏融进页面：红黄绿按钮浮在左栏上，内容给它让位；顶部空白处按住能拖窗口，双击按系统设置缩放。
(function () {
  var root = document.documentElement, send = window.webkit && webkit.messageHandlers;
  if (!root || window.__towerTitlebar || !send || !send.towerWindow) return;
  window.__towerTitlebar = true;
  root.classList.add('mac-titlebar');
  var on = 'html.mac-titlebar:not(.mac-fullscreen) ', style = document.createElement('style');
  style.textContent =
    '@media (min-width:900px){' + on + '.tn{padding-top:38px!important}}' +
    '@media (max-width:899px){' + on + '.bar{padding-left:82px!important}' + on + 'body.reading .rd{padding-top:34px!important}}' +
    on + 'body:not(:has(.tn)) .bar{padding-left:82px!important}';
  root.appendChild(style);
  // 后退回来的页面脚本不重跑，每次露出来都问一次是不是全屏
  addEventListener('pageshow', function () { send.towerWindow.postMessage('ready'); });
  // 右侧网页面板的底色跟着页面走
  var last, pen = document.createElement('canvas').getContext('2d');
  function theme() {
    if (!document.body) return;
    pen.fillStyle = '#212121';
    pen.fillStyle = getComputedStyle(root).getPropertyValue('--bg').trim() || getComputedStyle(document.body).backgroundColor;
    if (pen.fillStyle !== last && /^#/.test(pen.fillStyle)) send.towerWindow.postMessage('theme:' + (last = pen.fillStyle));
  }
  new MutationObserver(theme).observe(root, {attributes: true});
  addEventListener('DOMContentLoaded', theme);
  addEventListener('load', theme);
  // 用着右侧网页时按的快捷键归原生那边管，用户改过的要告诉它
  function keys() {
    var all = {}, own = window.towerKeys;
    if (!own || self !== top) return;
    own.rows.forEach(function (row) { if (row.group === '内置浏览器' || /^(reload|back|fwd)$/.test(row.id)) all[row.id] = own.bindings(row); });
    if (all.newTab) send.towerWindow.postMessage('keys:' + JSON.stringify(all));
  }
  addEventListener('tower-keys', keys);
  addEventListener('load', keys);
  var busy = 'a,button,input,textarea,select,option,summary,label,[role=button],[role=tab],[contenteditable],.pill,.foldbtn,.mi,.sw,.acts,.menu';
  // 弹层、遮罩和看着能点的东西留给网页
  function taken(el) {
    if (getComputedStyle(el).cursor === 'pointer') return true;
    for (; el && el !== document.body; el = el.parentElement)
      if (!el.matches('.tn,.bar,body.reading .rd') && getComputedStyle(el).position === 'fixed') return true;
    return false;
  }
  document.addEventListener('mousedown', function (e) {
    if (e.button || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
    var el = e.target.nodeType === 1 ? e.target : e.target.parentElement;
    if (!el || el.closest(busy) || (e.clientY > 34 && !el.closest('.head,.bar')) || taken(el)) return;
    e.preventDefault();
    if (e.detail === 2) send.towerWindow.postMessage('zoom');
    else send.external.postMessage('drag');
  });
})();
