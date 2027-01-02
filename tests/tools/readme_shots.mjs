// README 截图：对着 readme_demo.py 起的演示看板拍，浅色深色各一套。
// 用法：node tests/tools/readme_shots.mjs <演示地址> <输出目录>
import { execFileSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const [base, out] = process.argv.slice(2);
if (!base || !out) { console.error('用法：readme_shots.mjs <演示地址> <输出目录>'); process.exit(2); }
const here = dirname(fileURLToPath(import.meta.url));
const found = JSON.parse(execFileSync('node', [join(here, 'playwright_shell.mjs')], { encoding: 'utf8' }));
const { chromium } = await import(pathToFileURL(join(found.playwright, 'index.mjs')).href);
const DESK = { width: 1440, height: 900 }, PHONE = { width: 390, height: 844 };
const SHOTS = [
  ['session', '/s/wA%3Ap1', DESK],
  ['phone-list', '/s', PHONE], ['phone-session', '/s/wA%3Ap1', PHONE],
];
mkdirSync(out, { recursive: true });
const browser = await chromium.launch({ executablePath: found.shell });
let bad = 0;
// 一张一张拍：两套一起拍会抢同一个演示仓库，改动面板会报「Git 正忙」
for (const colorScheme of ['light', 'dark']) {
  for (const [name, path, viewport] of SHOTS) {
    const phone = viewport === PHONE;
    const context = await browser.newContext({ viewport, colorScheme, deviceScaleFactor: 2, isMobile: phone, hasTouch: phone,
      locale: 'zh-CN', reducedMotion: 'reduce' });
    const page = await context.newPage();
    page.on('pageerror', (e) => { bad++; console.error(name, colorScheme, e.message); });
    await page.goto(base + path, { waitUntil: 'domcontentloaded' });
    await page.waitForTimeout(2500);
    const text = await page.locator('body').innerText();
    const broken = text.match(/正忙|超时|稍后刷新|加载失败|读取失败|不在线/);
    if (broken) { bad++; console.error(name, colorScheme, '页面上有报错：', broken[0]); }
    await page.screenshot({ path: join(out, `${name}-${colorScheme}.png`) });
    await context.close();
  }
}
await browser.close();
process.exit(bad ? 1 : 0);
