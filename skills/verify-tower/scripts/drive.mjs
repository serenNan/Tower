// drive.mjs — 用 Playwright 驱动预览：截会话列表和一个子页，落证据到 <证据目录>。
// 用法: node skills/verify-tower/scripts/drive.mjs .local/verify/<运行号> [/todo]
// 证据目录可给绝对路径或相对仓库根的路径；playwright 包自己找（见 find-playwright.sh 的探测顺序）。
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { execFileSync } from 'node:child_process';

const arg = process.argv[2];
if (!arg) {
  console.error('用法: node skills/verify-tower/scripts/drive.mjs .local/verify/<运行号> [子页路径]');
  process.exit(2);
}
// 脚本在 <仓库根>/skills/verify-tower/scripts/ 下，仓库根往上三层
const ROOT = path.resolve(import.meta.dirname, '../../..');
const EVID = path.isAbsolute(arg) ? arg : path.join(ROOT, arg);
const SUB = process.argv[3] || '/todo';
if (!fs.existsSync(path.join(EVID, 'run.env'))) {
  console.error(`缺 ${path.join(EVID, 'run.env')}，先跑 launch.sh`);
  process.exit(1);
}

// playwright 包：优先 $PLAYWRIGHT_PKG，否则问 find-playwright.sh（同一套探测顺序，别抄两处）
function findPlaywright() {
  const env = process.env.PLAYWRIGHT_PKG;
  if (env && fs.existsSync(path.join(env, 'index.mjs'))) return env;
  try {
    return execFileSync('sh', [path.join(ROOT, 'skills/verify-tower/scripts/find-playwright.sh')],
      { encoding: 'utf8' }).trim();
  } catch (e) {
    console.error('找不到可用的 playwright：' + String(e.stderr || e.message).trim());
    process.exit(1);
  }
}

const PW = findPlaywright();
const { chromium } = await import(path.join(PW, 'index.mjs'));
const run = Object.fromEntries(
  fs.readFileSync(path.join(EVID, 'run.env'), 'utf8').split('\n').filter(Boolean)
    .map((l) => l.split('=').slice(0, 2)).map(([k, v]) => [k, v]),
);
const BASE = `http://127.0.0.1:${run.PORT}`;

// 浏览器按顺序真起：ms-playwright 里的 chromium 快照（版本号高的先用）→ 本机 Edge → playwright 自带 chromium。
// 不用本机 Chrome：无窗口实例会占住用户的 Chrome 图标，被掐断还会残留。
// 起不来就换下一个，全部失败才报错；实际用了哪个写进 facts.json 的「浏览器」。
function msPlaywrightChromium() {
  const root = path.join(os.homedir(), 'Library', 'Caches', 'ms-playwright');
  if (!fs.existsSync(root)) return null;
  const dirs = fs.readdirSync(root).filter((d) => /^chromium-\d+$/.test(d)).sort().reverse();
  for (const d of dirs) {
    const p = path.join(root, d, 'chrome-mac-arm64', 'Google Chrome for Testing.app',
      'Contents', 'MacOS', 'Google Chrome for Testing');
    if (fs.existsSync(p)) return { exe: p, tag: d };
  }
  return null;
}

async function launch() {
  const tries = [];
  const snap = msPlaywrightChromium();
  if (snap) tries.push({ name: `chromium 快照 ${snap.tag}`, opts: { executablePath: snap.exe } });
  tries.push({ name: '本机 Edge', opts: { channel: 'msedge' } });
  tries.push({ name: 'playwright 自带 chromium', opts: {} });
  const errors = [];
  for (const t of tries) {
    try {
      const browser = await chromium.launch({ headless: true, args: ['--no-first-run'], ...t.opts });
      return { browser, used: t.name };
    } catch (e) {
      errors.push(`${t.name}: ${String(e.message).split('\n')[0]}`);
    }
  }
  throw new Error('所有浏览器都起不来：\n' + errors.join('\n'));
}

const shot = async (page, name) => {
  const p = path.join(EVID, name);
  await page.screenshot({ path: p, fullPage: false });
  console.log(`截图 ${p}`);
  return p;
};

const facts = {};
const errors = [];

const { browser, used } = await launch();
facts['浏览器'] = used;
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
const page = await ctx.newPage();
page.on('pageerror', (e) => errors.push(`pageerror: ${e.message}`));

try {
  // 1) 首页：/ 会 302 到 /s（会话列表）
  await page.goto(`${BASE}/`, { waitUntil: 'domcontentloaded', timeout: 20000 });
  await page.waitForTimeout(800);
  facts['根路径落点'] = new URL(page.url()).pathname;
  facts['会话条数'] = await page.locator('[data-pid]').count();
  facts['导航项'] = await page.$$eval('a[aria-label]', (els) => els.map((e) => e.getAttribute('aria-label')));

  // 会话列表真打字搜索：⌘P 打开快速跳转，拿第一个会话的名字去找
  const found = () => page.locator('.tnp-row').count();
  await page.locator('#sidelist a[data-pid]').first().waitFor();
  const name = (await page.locator('#sidelist .pr[data-id] .nm, #sidelist a[data-pid] .nm').first().innerText()).replace(/^#\S+\s*/, '').slice(0, 4);
  await page.keyboard.press('Meta+p');
  await page.locator('.tnp-q').waitFor();
  await page.locator('.tnp-row').first().waitFor();
  facts['快速跳转条数'] = await found();
  await page.locator('.tnp-q').pressSequentially(name, { delay: 60 });
  await page.waitForTimeout(400);
  facts['输入名字后条数'] = await found();
  await page.keyboard.press('Escape');

  await shot(page, '01-list.png');

  // 2) 子页：默认 /todo；也支持 /ledger、/docs、/quota。每页断言都用仓库里真实的 id
  await page.goto(`${BASE}${SUB}${SUB.includes('?') ? '&' : '?'}whole=1`, { waitUntil: 'domcontentloaded', timeout: 20000 });
  await page.waitForTimeout(1200);
  facts['子页路径'] = SUB;
  facts['子页标题'] = await page.title();
  facts['子页当前导航'] = await page.$eval('a[aria-current]', (e) => e.getAttribute('aria-label')).catch(() => null);
  if (SUB === '/todo') {  // 待办：#ta 输入 / #tb 添加 / #tl 列表（含已完成折叠块里的 li）
    facts['待办条目数'] = await page.locator('#tl li').count();
    facts['待办输入框'] = await page.locator('#ta').count();
  } else if (SUB === '/docs') {  // 讲解页：#lf 目录列表，分组标题是 .sec
    facts['目录分组'] = await page.$$eval('#lf .sec', (els) => els.map((e) => e.textContent.trim()).slice(0, 6));
    facts['目录条目数'] = await page.locator('#lf li[data-a="d"]').count();
  } else if (SUB === '/quota') {  // 额度：#qs 摘要、#qb/#qu/#qr 三块面板
    facts['额度面板'] = await page.$$eval('#qb,#qu,#qr', (els) => els.map((e) => e.id));
    facts['额度标题'] = await page.$eval('h1', (e) => e.innerText.trim()).catch(() => null);
  } else if (SUB === '/ledger') {  // 台账：#lg-q 搜索、#lg-list 列表
    facts['台账搜索框'] = await page.locator('#lg-q').count();
    facts['台账列表条目'] = await page.locator('#lg-list > *').count();
  } else if (SUB === '/task') {  // 任务中控：内嵌上游 SPA，浏览器里只有 401 空壳
    facts['任务中控提示'] = '内嵌 SPA 需单独登录态，浏览器看到的是空壳（见 SKILL.md 已知坑）';
  }
  facts['子页首屏文字'] = (await page.evaluate(() => document.getElementById('tl')?.innerText
    || document.getElementById('lf')?.innerText
    || document.getElementById('main')?.innerText
    || document.body.innerText)).slice(0, 300);
  await shot(page, `02${SUB.replace(/\//g, '-')}.png`);

  // 3) 从列表点一行进会话页，证明跳转真能通
  await page.goto(`${BASE}/s`, { waitUntil: 'domcontentloaded', timeout: 20000 });
  await page.waitForSelector('[data-pid]', { timeout: 10000 });
  const href = `/s/${encodeURIComponent(await page.locator('[data-pid]').first().getAttribute('data-pid'))}`;
  await page.goto(`${BASE}${href}`, { waitUntil: 'domcontentloaded', timeout: 20000 });
  await page.waitForSelector('#main', { timeout: 10000 });
  await page.waitForTimeout(800);
  facts['会话页路径'] = decodeURIComponent(href);
  facts['会话页标题栏'] = await page.$eval('.nm', (e) => e.textContent.trim()).catch(() => null);
  facts['会话页状态'] = await page.$eval('#st', (e) => e.textContent.trim()).catch(() => null);
  facts['会话页回复框'] = await page.locator('#txt').count();
  await shot(page, '03-session.png');
} finally {
  await browser.close();
}

facts['页面 JS 报错'] = errors;
// 同一个运行号下会跑多个子页：facts-<子页>.json 是本次快照，facts.json 按轮累加（后跑的键覆盖同名键）
const slug = SUB.replace(/^\/+/, '').replace(/[^a-z0-9]+/gi, '-') || 'root';
const factsPath = path.join(EVID, 'facts.json');
let merged = {};
try {
  merged = JSON.parse(fs.readFileSync(factsPath, 'utf8'));
} catch {
  merged = {};
}
fs.writeFileSync(path.join(EVID, `facts-${slug}.json`), JSON.stringify(facts, null, 2));
fs.writeFileSync(factsPath, JSON.stringify({ ...merged, ...facts }, null, 2));
console.log(JSON.stringify(facts, null, 2));
if (errors.length) {
  console.error('有页面 JS 报错，见 facts.json');
  process.exit(1);
}
