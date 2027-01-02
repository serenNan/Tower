// 真实注入脚本的行为测试：直接执行 WebScripts+Theme.swift 里的 JS 原文，不靠字符串包含断言。
// 运行：bash Scripts/browser-theme-check/run.sh
'use strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

const swiftPath = path.join(__dirname, '../../Sources/Shared/WebScripts+Theme.swift');
const source = fs.readFileSync(swiftPath, 'utf8');
const literal = /static let theme = """\r?\n([\s\S]*?)\r?\n[ \t]*"""/.exec(source);
if (!literal) {
  console.error('FAIL 无法从 WebScripts+Theme.swift 取出 theme 脚本原文');
  process.exit(1);
}
const script = literal[1];
if (/\\\(/.test(script)) {
  console.error('FAIL theme 脚本含 Swift 插值，无法按原文执行');
  process.exit(1);
}

let failures = 0;
function check(ok, name, detail) {
  console.log((ok ? 'PASS ' : 'FAIL ') + name + (ok || detail === undefined ? '' : ' → ' + detail));
  if (!ok) failures += 1;
}

function makeEnv(options = {}) {
  const posts = [];
  const observers = [];
  const windowListeners = {};
  const docListeners = {};
  const vars = Object.assign({}, options.vars || {
    '--bg': '#15141b', '--card': '#1c1b22', '--sunk': '#211d26', '--fg': '#edecee',
    '--mute': '#adacae', '--faint': '#7e7e7e', '--line': '#2d2b38',
    '--acc': '#a277ff', '--acc-soft': '#3d375e', '--sel': '#29263c',
  });
  const dataset = Object.assign({ 'theme': 'dark', 'palette': 'aura', 'skin': 'default' }, options.dataset || {});
  const root = { dataset, style: {} };
  const mediaListeners = [];
  const media = {
    matches: !!options.systemDark,
    addEventListener: (type, fn) => { if (type === 'change') mediaListeners.push(fn); },
    removeEventListener: (type, fn) => {
      const i = mediaListeners.indexOf(fn);
      if (type === 'change' && i >= 0) mediaListeners.splice(i, 1);
    },
    fire() { mediaListeners.slice().forEach((fn) => fn({ matches: this.matches })); },
    count: () => mediaListeners.length,
  };
  const document = {
    documentElement: root,
    readyState: options.readyState || 'complete',
    addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
    removeEventListener(type, fn) {
      const list = docListeners[type] || [];
      const i = list.indexOf(fn);
      if (i >= 0) list.splice(i, 1);
    },
  };
  const window = {
    addEventListener(type, fn) { (windowListeners[type] = windowListeners[type] || []).push(fn); },
    removeEventListener(type, fn) {
      const list = windowListeners[type] || [];
      const i = list.indexOf(fn);
      if (i >= 0) list.splice(i, 1);
    },
    webkit: { messageHandlers: { tower: { postMessage: (payload) => posts.push(payload) } } },
  };
  window.window = window;
  window.document = document;
  window.getComputedStyle = () => ({ getPropertyValue: (name) => (name in vars ? vars[name] : '') });
  window.matchMedia = () => media;
  window.MutationObserver = function (callback) {
    const record = { callback, targets: [], disconnected: false, options: null };
    this.observe = (target, opts) => {
      if (!record.targets.length) { record.targets = [target].flat(); record.options = opts; }
    };
    this.disconnect = () => { record.disconnected = true; };
    env.observers.push(record);
  };
  const env = {
    posts, observers, vars, dataset, media, window, document, root,
    fire() { observers.filter((o) => !o.disconnected).forEach((o) => o.callback([{ type: 'attributes' }])); },
    fireLoad() { (windowListeners['load'] || []).slice().forEach((fn) => fn()); },
    fireDomReady() { (docListeners['DOMContentLoaded'] || []).slice().forEach((fn) => fn()); },
    run() { vm.runInNewContext(script, window); },
  };
  return env;
}

// 1. 首载推送一次
{
  const env = makeEnv();
  env.run();
  check(env.posts.length === 1, '首载推送一次', '实际 ' + env.posts.length);
  const first = env.posts[0] || { tokens: {} };
  check(first.type === 'theme', 'type=theme', first.type);
  check(first.scheme === 'dark', '首载 scheme=dark', first.scheme);
  check(first.tokens && first.tokens.bg === '#15141b', '首载带 bg token', JSON.stringify(first.tokens && first.tokens.bg));
  check(Object.keys(first.tokens || {}).length === 10, 'token 数=10', Object.keys(first.tokens || {}).length);
}

// 2. data-theme 变化（含系统外观变化写回 data-theme）推送
{
  const env = makeEnv();
  env.run();
  const before = env.posts.length;
  env.dataset['theme'] = 'light';
  env.vars['--bg'] = '#fff';
  env.vars['--fg'] = '#0d0d0d';
  env.fire();
  check(env.posts.length === before + 1, 'data-theme 变化推送一次', env.posts.length - before);
  check(env.posts.at(-1).scheme === 'light', '变化后 scheme=light', env.posts.at(-1).scheme);
  check(env.posts.at(-1).tokens.bg === '#fff', '变化后 token 更新', env.posts.at(-1).tokens.bg);
}

// 3. 系统 light/dark 变化推送（data-theme 缺失时也要跟 computed 变量走）
{
  const env = makeEnv({
    systemDark: false,
    dataset: { theme: '' },
    vars: { '--bg': '#ffffff', '--fg': '#0d0d0d', '--card': '#ffffff', '--line': '#e5e5e5' },
  });
  env.run();
  check(env.posts.at(-1).scheme === 'light', '系统亮色时 scheme=light', env.posts.at(-1).scheme);
  const before = env.posts.length;
  env.media.matches = true;
  env.vars['--bg'] = '#212121';
  env.vars['--fg'] = '#ececec';
  env.media.fire();
  check(env.posts.length === before + 1, '系统切深色推送一次', env.posts.length - before);
  check(env.posts.at(-1).scheme === 'dark', '系统切深色后 scheme=dark', env.posts.at(-1).scheme);
  check(env.posts.at(-1).tokens['bg'] === '#212121', '系统切深色后 token 更新', env.posts.at(-1).tokens['bg']);
}

// 4. 配色/皮肤变化推送
{
  const env = makeEnv();
  env.run();
  const before = env.posts.length;
  env.dataset['palette'] = 'breeze';
  env.fire();
  env.dataset['skin'] = 'starry';
  env.fire();
  check(env.posts.length === before + 2, 'palette/skin 变化各推送一次', env.posts.length - before);
  check(env.posts.at(-1).palette === 'breeze' && env.posts.at(-1).skin === 'starry', 'palette/skin 透传',
    env.posts.at(-1).palette + '/' + env.posts.at(-1).skin);
}

// 5. 同 payload 去重
{
  const env = makeEnv();
  env.run();
  const before = env.posts.length;
  env.fire();
  env.fire();
  env.fireLoad();
  check(env.posts.length === before, '同 payload 不重复推送', env.posts.length - before);
}

// 6. 空变量不推送
{
  const env = makeEnv({ vars: {} });
  env.run();
  check(env.posts.length === 0, '无可用 token 不推送', JSON.stringify(env.posts));
}

// 7. 重复注入只保留一个观察者
{
  const env = makeEnv();
  env.run();
  const active = env.observers.filter((o) => !o.disconnected).length;
  env.run();
  const active2 = env.observers.filter((o) => !o.disconnected).length;
  check(active === 1 && active2 === 1, '重复注入只保留一个 observer', active + '→' + active2);
  check(env.media.count() === 1, '重复注入只有一个 media 监听', env.media.count());
}

// 8. destroy 后静默
{
  const env = makeEnv();
  env.run();
  const before = env.posts.length;
  env.window.__towerTheme.destroy();
  env.dataset['theme'] = 'light';
  env.fire();
  env.media.fire();
  check(env.posts.length === before, 'destroy 后不再推送', env.posts.length - before);
  check(env.media.count() === 0, 'destroy 移除 media 监听', env.media.count());
  check(env.observers.every((o) => o.disconnected), 'destroy 断开 observer',
    env.observers.filter((o) => !o.disconnected).length + ' 个仍连着');
}

// 9. 未就绪时不在首帧推空 payload
{
  const env = makeEnv({ readyState: 'loading' });
  env.run();
  check(env.posts.length === 0, 'readyState=loading 不立即推送', JSON.stringify(env.posts));
  env.fireDomReady();
  check(env.posts.length === 1, 'DOMContentLoaded 后推送一次', env.posts.length);
}

console.log(failures === 0 ? 'theme-check: ALL PASS' : 'theme-check: ' + failures + ' FAIL');
process.exit(failures === 0 ? 0 : 1);
