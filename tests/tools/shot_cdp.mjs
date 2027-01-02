// 截图：用本机缓存的 Playwright headless shell，给定视口宽高后出 PNG。
// 用法: node shot_cdp.mjs <url> <out.png> <width> <height>
// 输出: viewport <宽>x<高> scrollW=<n>（park_live_shots.py 按键读这一行）
// 不挑调试端口、不建临时资料夹、不碰日常 Chrome。
import fs from 'node:fs/promises';
import { loadPlaywright, resolveShell } from './playwright_shell.mjs';

const [url, out, w, h] = process.argv.slice(2);
if (!url || !out || !w || !h) {
  console.error('用法: node shot_cdp.mjs <url> <out.png> <width> <height>');
  process.exit(2);
}

let browser, revision = '未解析';
try {
  let shell;
  ({ shell, revision } = resolveShell());
  const { chromium } = loadPlaywright();
  browser = await chromium.launch({ headless: true, executablePath: shell });
  const context = await browser.newContext({
    viewport: { width: +w, height: +h },
    deviceScaleFactor: 2,
  });
  const page = await context.newPage();
  await page.goto(url, { waitUntil: 'load', timeout: 30000 });
  await page.waitForTimeout(3500);
  await page.screenshot({ path: out, fullPage: false });
  const vw = await page.evaluate(
    () => `${document.documentElement.clientWidth}x${document.documentElement.clientHeight} `
      + `scrollW=${document.documentElement.scrollWidth}`);
  console.log(`viewport ${vw}`);
} catch (err) {
  console.error(`截图失败（headless shell ${revision}）：${String(err.message || err).split('\n')[0]}`);
  process.exitCode = 1;
} finally {
  await browser?.close();
}
