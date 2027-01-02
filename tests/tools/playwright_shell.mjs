// 测试用无头浏览器的唯一来源：本机缓存里已安装的 Playwright headless shell。
// 只读、只解析，不下载、不安装，绝不回退日常 Chrome。
// 作为模块导出 resolveShell() / loadPlaywright()；单独运行时打印 {"shell":…,"playwright":…}。
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const PLATFORM = process.arch === 'x64' ? 'mac-x64' : `mac-${process.arch}`;
const cacheDir = () => process.env.TOWER_PW_SHELL_CACHE || path.join(os.homedir(), 'Library', 'Caches', 'ms-playwright');

const exe = (dir, platform) => path.join(dir, `chrome-headless-shell-${platform}`, 'chrome-headless-shell');

function usable(file) {
  try {
    fs.accessSync(file, fs.constants.X_OK);
    return fs.statSync(file).isFile();
  } catch { return false; }
}

export function resolveShell(cache = cacheDir(), platform = PLATFORM) {
  let entries = [];
  try { entries = fs.readdirSync(cache); } catch { entries = []; }
  const revisions = entries
    .map((name) => /^chromium_headless_shell-(\d+)$/.exec(name))
    .filter(Boolean)
    .map((m) => Number(m[1]))
    .sort((a, b) => b - a);
  for (const rev of revisions) {
    const file = exe(path.join(cache, `chromium_headless_shell-${rev}`), platform);
    if (usable(file)) return { shell: file, revision: rev };
  }
  throw new Error(`没找到缓存的 Playwright headless shell（${cache}/chromium_headless_shell-*/chrome-headless-shell-${platform}/chrome-headless-shell）；不下载、不回退日常 Chrome`);
}

function npxPlaywrights() {
  const root = path.join(os.homedir(), '.npm', '_npx');
  let dirs = [];
  try { dirs = fs.readdirSync(root); } catch { return []; }
  return dirs
    .map((name) => path.join(root, name, 'node_modules', 'playwright'))
    .filter((dir) => {
      try { return fs.statSync(path.join(dir, 'package.json')).isFile(); } catch { return false; }
    })
    .sort((a, b) => fs.statSync(b).mtimeMs - fs.statSync(a).mtimeMs);
}

export function loadPlaywright() {
  const tried = [];
  for (const dir of npxPlaywrights()) {
    try {
      const { chromium } = createRequire(dir + '/')('playwright');
      if (chromium) return { playwright: dir, chromium };
    } catch (err) {
      tried.push(`${dir}: ${String(err).split('\n')[0]}`);
    }
  }
  throw new Error('没找到能加载的 Playwright 模块（~/.npm/_npx/*/node_modules/playwright）；不下载、不安装' +
    (tried.length ? `；试过 ${tried.length} 个都失败` : ''));
}

export const describe = (cache) => ({ ...resolveShell(cache), playwright: loadPlaywright().playwright });

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    console.log(JSON.stringify(describe()));
  } catch (err) {
    console.error(String(err.message || err));
    process.exit(1);
  }
}
