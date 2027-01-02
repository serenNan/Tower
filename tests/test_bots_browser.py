"""会话页里的机器人区：菜单、新建、启动、分组、来信归拢和右侧展开。真浏览器走一遍，接口用假数据。设 BOTS_SHOTS=目录 会顺手存截图。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions  # noqa: F401 先把核心加载起来
from tower_plugins.bots import avatars, memo_ui, sidebar, store
from tower_app.features.web.core import mirror_icons, mirror_ui_ask
from tower_app.features.web.core.ui_theme import TOKENS
from tower_app.features.sessions.launch import mirror_ui_new_session as new_session
from tower_app.features.web.chat import mirror_bubbles, mirror_sessions_ui as sessions_ui, mirror_ui_peer
from tower_app.features.web.home import mirror_ui_hub
from tower_app.features.web.home.mirror_ui_linetag import LT_CSS, LT_JS
from tests import test_mirror_nav_perf as nav_perf


def bot(key, name, state, **more):
    return {"id": key, "name": name, "hub": "work", "group": "work", "role": "看构建和测试结果", "boss": False, "focus": False, "tone": "b", "icon": "bot", "state": state,
            "state_label": {"online": "在线待命", "offline": "未启动"}[state], "waits": 0, "note": "没有新情况", "agent": "", "pane": "", "url": "", "no_sleep_tip": False,
            "can_swap": False, "can_sleep": False, "self_run": "", "fixed_name": "", "restart_daily": False, "avatar": "", **more}


ON = {"pane": "w1:p1", "url": "/s/w1:p1", "agent": "agy", "can_sleep": True, "can_swap": True}
BOTS = [bot("b1", "巡检助手", "online", boss=True, focus=True, waits=2, **ON), bot("b2", "写稿助手", "offline"),
        bot("b5", "巡查台", "online", **{**ON, "pane": "w1:p6", "url": "/s/w1:p6"}), bot("b3", "语音前台", "offline", self_run="语音前台由语音功能自己启动，不用在这里开"), bot("b4", "读书助手", "online", **{**ON, "hub": "personal", "group": "personal", "pane": "w1:p5", "url": "/s/w1:p5"})]
GROUPS = [dict(g) for g in store.DEFAULT_GROUPS]
FEED = {"style": "bubble", "motion": True, "bots": BOTS, "groups": GROUPS, "templates": store.templates(), "icons": [{"key": k, "name": n, "path": mirror_icons.path(k)} for k, n in store.ICON_CHOICES]}
MENTIONS = {"enabled": True, "hub": "work", "bot": "巡检助手", "boss": True, "live": {"w1:p2": ["#2 甲线", "running"], "w1:p3": ["#3 乙线", "waiting"]},
            "tasks": [{"id": "w1:p3", "name": "#3 乙线", "state": "running", "waiting": False, "summary": "在查", "group": "run", "asks": [], "stuck": "", "doing": "", "plan": "", "mins": 1, "mt": 1, "key": "k", "can_send": True, "urgent": False, "ago": ""}]}
OPTIONS = {"tools": [
    {"key": "claude", "name": "Claude", "note": "", "models": [{"id": "opus", "label": "Opus", "efforts": ["low", "medium", "high", "max"]},
                                                               {"id": "sonnet", "label": "Sonnet", "efforts": ["low", "medium", "high"]}]},
    {"key": "codex", "name": "Codex", "note": "", "models": [{"id": "sol", "label": "Sol", "efforts": ["medium", "high"]}]},
    {"key": "agy", "name": "Gemini（Agy）", "note": "", "models": [{"id": "neon", "label": "Neon", "efforts": ["medium"]}]},
    {"key": "opencode", "name": "OpenCode", "note": "DeepSeek · high", "models": []},
    {"key": "pi", "name": "DeepSeek（Pi）", "note": "DeepSeek Flash · high", "models": []}],
    "places": [{"workspace": "w1", "cwd": "/demo/a", "label": "甲 · /demo/a"}, {"workspace": "w2", "cwd": "/demo/b", "label": "乙 · /demo/b"}],
    "last": {"b1": {"tool": "claude", "model": "sonnet", "effort": "high", "workspace": "w2", "cwd": "/demo/b"}}}


def mail(key, pane, name, text):
    """用真的来信条：那边改了样子，这里跟着变，接不上就看得出来。"""
    return mirror_bubbles._peer(name, text, key, pane, None, 0, False, ts=f"2026-01-02T02:0{key[-1]}:00Z")[1]


CHAT = (mail("m1", "w1:p2", "#2 甲线", "第一封").replace('data-id="m1"', 'data-id="m1" data-content-ref="m1"').replace("</details>", '</details><div class="shots"><a class="shot" href="#"></a></div>') + mail("m2", "w1:p2", "#2 甲线", "第二封") + mail("m3", "w1:p3", "#3 乙线", "别家来的")
        + '<div class="b ai" data-id="a1"><div class="in">收到</div></div>' + mail("m4", "", "#9 关掉的", "最后一封"))
STUB = r"""
var P="w1:p1",sl=document.getElementById("sidelist"),c=document.getElementById("chat"),hooks=[],mounts=[],stick=true,RAIL_EXT={},LOG=[],__tnSleep=0;
var $=function(i){return document.getElementById(i)},esc=function(s){return String(s==null?"":s).replace(/[&<>"]/g,function(x){return"&#"+x.charCodeAt(0)+";"})};
function go(u){LOG.push("go "+u)}function poll(){LOG.push("poll")}function rail(){$("rail").innerHTML=RAIL_EXT.kidsHtml()}function loadUntil(i,f){f(null)}function fullDecorate(b){b.querySelectorAll('[data-content-ref]').forEach(function(x){window.FULL=x.dataset.contentRef})}
var at="";window.tnSide={session:function(){return at},open:function(u,n){at=decodeURIComponent(u.split("/")[2].split("?")[0]);LOG.push("side "+decodeURIComponent(u)+" "+n);document.dispatchEvent(new Event("tn-side"))},
close:function(){at="";LOG.push("shut");document.dispatchEvent(new Event("tn-side"))}};
"""
DRIVER = r"""
import { resolveShell, loadPlaywright } from '__SHELL__';
import fs from 'node:fs';
const html = fs.readFileSync(process.argv[2], 'utf8'), { feed, options, mentions } = JSON.parse(fs.readFileSync(process.argv[3], 'utf8')), shots = process.argv[4];
const browser = await loadPlaywright().chromium.launch({ executablePath: resolveShell().shell });
const out = {};
try {
  await Promise.all([[402, 1], [1280, 0]].map(async ([width, dark]) => {
    const page = await browser.newPage({ viewport: { width, height: 874 }, colorScheme: dark ? 'dark' : 'light' });
    page.setDefaultTimeout(4000);
    const now = structuredClone(feed), posts = [], seen = out[width] = { errors: [], posts };
    let fail = '', n = 0;
    page.on('pageerror', e => seen.errors.push(e.message));
    await page.route('**/*', async r => {
      const q = r.request(), path = new URL(q.url()).pathname, json = (o, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(o) });
      if (path === '/bots/m') return json(now);
      if (path === '/bots/mentions') return json(mentions);
      if (q.method() === 'POST') {
        const body = q.postDataJSON(); posts.push([path, body, q.headers()['x-board-token']]);
        if (fail) return json({ error: fail }, 409);
        if (path === '/bots/save' && !body.id) { now.bots.push({ ...now.bots[1], id: 'new', name: body.name, pane: '' }); return json({ ok: true, bot: { id: 'new' } }); }
        if (path === '/bots/launch') { Object.assign(now.bots.find(x => x.id === body.id), { state: 'online', pane: 'w1:p9', url: '/s/w1:p9' }); return json({ ok: true, pane: 'w1:p9', note: '' }); }
        return json({ ok: true, bot: body });
      }
      if (path === '/bots/launch') return json(options);
      return r.fulfill({ contentType: 'text/html', body: html });
    });
    await page.goto('http://tower.test/s/w1:p1');
    if (dark) await page.evaluate(() => { document.documentElement.dataset.theme = 'dark'; });
    const shot = async name => { if (shots) await page.screenshot({ path: `${shots}/${++n}-${name}-${width}.png` }); };
    const texts = s => page.locator(s).allInnerTexts(), show = s => page.locator(s).isVisible(), log = () => page.evaluate(() => LOG.splice(0));
    try {
      await page.locator('.bt-pm').first().waitFor(); await shot('来信');
      seen.mail = await page.evaluate(() => [...document.querySelectorAll('.pline')].map(b => [b.dataset.id, b.offsetParent !== null, b.querySelector('.bt-n')?.textContent || '', b.querySelector('.bt-o')?.textContent || '']));
      seen.chips = await page.locator('#bt-src,.bt-src').count();
      seen.wide = await page.evaluate(() => { const m = document.querySelector('#main'); return [...document.querySelectorAll('.bt-pm:not(.bt-hid) summary')].some(s => s.scrollWidth > s.clientWidth + 1) || m.scrollWidth > m.clientWidth; });
      await page.click('[data-id=m2] .bt-n'); seen.unpacked = await texts('[data-id=m2] .bt-ins span');
      seen.carried = [await page.locator('[data-id=m2] .bt-ins .shot').count(), await page.evaluate(() => window.FULL === 'm1')]; await log(); await page.click('[data-id=m2] .bt-o'); seen.opened = [await log(), await texts('[data-id=m2] .bt-o')];
      await page.click('[data-id=m3] .who'); await page.click('[data-id=m3] .bt-o'); seen.switched = await log();
      seen.closed = await page.locator('[data-id=m4] .bt-o').isDisabled();
      await page.evaluate(() => { document.querySelector('#chat').insertAdjacentHTML('beforeend', document.querySelector('[data-id=m3]').outerHTML.replace('m3', 'm5')); }); await page.waitForTimeout(50);
      seen.later = await page.locator('[data-id=m5] .bt-o').count();
      await page.evaluate(() => document.querySelector('.kd [data-kd=go]').click()); seen.kid = await log();

      await page.click('[data-g=off] [data-bt-fold]'); await shot('没启动');
      await page.evaluate(() => { const s = document.querySelector('#sidelist'); s.innerHTML = s.innerHTML.replace(/ shut"/g, '"'); }); await page.waitForTimeout(50);
      seen.fold = await page.evaluate(() => [...document.querySelectorAll('.bt-g')].map(g => g.classList.contains('shut')));
      seen.sel = await page.locator('.bots .sel').count();
      await page.click('[data-bot=b3]'); await page.locator('.tn-ask').waitFor(); seen.selfRun = await page.locator('.tn-ask').innerText(); await page.locator('.tn-ask button').click();

      await page.click('[data-bot=b2]'); await page.locator('[data-tool=claude]').waitFor();
      seen.blank = [await page.locator('[data-tool][aria-pressed=true]').count(), await page.locator('#bg-go').isDisabled()];
      await page.click('[data-tool=pi]'); seen.fixed = [await show('#bg-pick'), await page.locator('#bg-fixed').innerText()];
      await page.click('[data-tool=claude]'); await page.selectOption('#bg-model', 'opus'); await page.selectOption('#bg-effort', 'max'); await page.selectOption('#bg-model', 'sonnet'); seen.effort = await page.inputValue('#bg-effort');
      await shot('启动'); fail = '起不来'; await page.click('#bg-go'); await page.locator('#bg-err').waitFor(); seen.err = await page.locator('#bg-err').innerText();
      fail = ''; await log(); await page.click('#bg-go'); await page.locator('#bt-go').waitFor({ state: 'hidden' }); await page.waitForFunction(() => LOG.some(x => x.startsWith('go '))); seen.started = await log();

      if (width > 900) { await page.click('.bt-nm'); } else { await page.locator('details.menu>summary').click(); await page.click('.bt-mi'); }
      await page.locator('.bt-menu').waitFor(); await shot('菜单'); seen.menu = await texts('.bt-menu>*');
      await page.locator('.bt-menu button', { hasText: '编辑' }).click(); await page.locator('#bc-edit-form').waitFor(); await shot('编辑'); seen.edit = [await page.inputValue('#bc-name'), await page.isChecked('#bc-boss')];
      await page.check('#bc-nosleep'); await page.click('#bc-save'); await page.locator('#bc-body .bc-hero').waitFor(); await page.click('#bt-card [data-bc-shut]'); await page.locator('#bt-card-veil').waitFor({ state: 'hidden' });
      await page.click('[data-bt-new=bot]'); await page.click('[data-tpl="记账管家"]'); await shot('新建'); seen.tpl = [await page.inputValue('#bf-name'), await page.inputValue('#bf-group')];
      await page.click('#bf-save'); await page.locator('#bt-go').waitFor(); await page.keyboard.press('Escape');
      await page.click('[data-bt-new=group]'); await page.fill('#bh-name', '客户'); await page.click('[data-h=personal]'); await shot('分组'); await page.click('#bt-group .bt-primary'); await page.locator('#bt-group').waitFor({ state: 'hidden' });
      await page.click('[data-bt-group=work]'); await page.locator('.bt-menu').waitFor(); seen.group = await page.evaluate(() => [...document.querySelectorAll('.bt-menu button')].map(b => b.disabled));
      seen.small = width > 900 ? [] : await page.evaluate(() => [...document.querySelectorAll('.bots button,.bots a,.bt-menu button,.bt-pm:not(.bt-hid) .bt-o')].filter(b => b.offsetParent && b.getBoundingClientRect().height < 40).map(b => b.className + b.textContent));
    } catch (e) { seen.stuck = String(e).slice(0, 500); await shot('卡住'); }
    await page.close();
  }));
} finally { await browser.close(); }
console.log(JSON.stringify(out));
""".replace("__SHELL__", (ROOT / "tests/tools/playwright_shell.mjs").as_uri())


REFRESH = r"""
import { resolveShell, loadPlaywright } from '__SHELL__';
import fs from 'node:fs';
const html = fs.readFileSync(process.argv[2], 'utf8'), out = {};
const browser = await loadPlaywright().chromium.launch({ executablePath: resolveShell().shell });
try {
  await Promise.all(['work', 'personal'].map(async hub => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 874 } }), seen = out[hub] = {};
    await context.route('**/*', r => new URL(r.request().url()).pathname === '/bots/m' ? r.fulfill({ contentType: 'application/json', body: '{"bots":[],"groups":[]}' }) : r.fulfill({ contentType: 'text/html', body: html }));
    const open = async () => { const p = await context.newPage(); p.setDefaultTimeout(4000); await p.goto('http://tower.test/s'); return p; };
    const faces = p => p.evaluate(() => [...document.querySelectorAll('.bt-g:not(.bt-off) .bt-f')].filter(b => b.getBoundingClientRect().height > 20).map(b => b.dataset.bot));
    const page = await open();
    for (const g of ['work', 'personal']) await page.click(`[data-g=${g}] [data-bt-fold]`);
    seen.all = await faces(page);
    await page.click(`[data-hub-tab=${hub}]`); seen.tab = await faces(page);
    await page.reload(); seen.reload = await faces(page);
    await page.click('[data-hub-tab=all]'); await page.click(`[data-hub-tab=${hub}]`); seen.back = await faces(page);
    await page.reload(); seen.again = await faces(page);
    const other = await open();  // 第二个窗口，打开时记下的是「都收起」
    await page.click('[data-hub-tab=all]');
    for (const g of ['work', 'personal']) await page.click(`[data-g=${g}] [data-bt-fold]`);
    seen.opened = await faces(page);
    await other.click('[data-hub-tab=all]'); await other.click('[data-g=off] [data-bt-fold]');  // 另一个窗口动别的组，不能把刚展开的又写回收起
    await page.reload(); await page.click('[data-hub-tab=all]'); seen.kept = await faces(page);
  }));
} finally { await browser.close(); }
console.log(JSON.stringify(out));
""".replace("__SHELL__", (ROOT / "tests/tools/playwright_shell.mjs").as_uri())


LOOKS = r"""
import { resolveShell, loadPlaywright } from '__SHELL__';
import fs from 'node:fs';
const html = fs.readFileSync(process.argv[2], 'utf8'), { feed, gallery } = JSON.parse(fs.readFileSync(process.argv[3], 'utf8')), png = process.argv[4], shots = process.argv[5], out = {};
const browser = await loadPlaywright().chromium.launch({ executablePath: resolveShell().shell });
try {
  await Promise.all([402, 1280].map(async width => {
    const page = await browser.newPage({ viewport: { width, height: 874 }, colorScheme: width < 900 ? 'light' : 'dark' }), posts = [], now = structuredClone(feed), seen = out[width] = { errors: [], posts };
    page.setDefaultTimeout(4000); page.on('pageerror', e => seen.errors.push(e.message));
    await page.route('**/*', r => { const q = r.request(), path = new URL(q.url()).pathname, json = o => r.fulfill({ contentType: 'application/json', body: JSON.stringify(o) });
      if (q.method() === 'POST') { const body = q.postDataJSON(); posts.push(body); if (body.op === 'style') now.style = body.style; if (body.op === 'motion') now.motion = body.on; return json({ ok: true, bot: body }); }
      return path === '/bots/m' ? json(now) : path === '/bots/avatars' ? json(gallery) : path === '/bots/planet' ? r.fulfill({ contentType: 'image/webp', body: fs.readFileSync(`${process.argv[6]}/${new URL(q.url()).searchParams.get('f')}.webp`) }) : r.fulfill({ contentType: 'text/html', body: html }); });
    await page.goto('http://tower.test/s/w1:p1');
    const shot = async n => { if (shots) await page.screenshot({ path: `${shots}/头像-${n}-${width}.png` }); };
    const moving = () => page.evaluate(() => document.getAnimations().filter(a => a.effect.target.closest('.bots')).length);
    try {
      seen.faces = await page.evaluate(() => [...document.querySelectorAll('.bots .bt-av')].map(a => a.className.split(' ')[1]));
      seen.ids = await page.evaluate(() => { const ids = [...document.querySelectorAll('.bots [id]')].map(x => x.id); return [ids.length > 0, new Set(ids).size === ids.length, ids.some(x => x.includes('QID'))]; });
      seen.select = await page.evaluate(() => [...new Set([...document.querySelectorAll('.bots .nm, .bots small, .bots .bt-gh span')].map(x => getComputedStyle(x).userSelect))]);
      seen.layers = await page.evaluate(() => { const m = document.querySelector('.bt-moon'), at = t => { m.getAnimations().forEach(a => { a.currentTime = t; }); return getComputedStyle(m).zIndex; }; return [at(1200), at(3600)]; });
      seen.moving = await moving(); await page.emulateMedia({ reducedMotion: 'reduce' }); seen.reduced = await moving(); await page.emulateMedia({ reducedMotion: 'no-preference' });
      await page.evaluate(() => document.querySelector('.bots').dataset.live = '0'); seen.still = await moving();
      await shot('列表');
      await page.click('[data-bt-new=look]'); await page.locator('#bt-looks').waitFor(); seen.cards = await page.locator('#bl-cards [aria-pressed=true] b').allInnerTexts(); await shot('风格');
      await page.click('[data-style=planet]'); await page.waitForFunction(() => document.querySelector('[data-style=planet]').getAttribute('aria-pressed') === 'true');
      await page.uncheck('#bl-motion'); await page.waitForFunction(() => !document.querySelector('#bl-motion').checked); await page.click('#bt-looks [data-bt-shut]');
      const edit = async () => { if (width > 900) await page.click('.bt-nm'); else { await page.locator('details.menu>summary').click(); await page.click('.bt-mi'); } await page.locator('.bt-menu button', { hasText: '编辑' }).click(); await page.locator('#bc-edit-form').waitFor(); };
      await edit(); await page.locator('#bc-face .k-planet').waitFor(); seen.follow = await page.locator('#bc-look [aria-pressed=true]').innerText(); seen.choices = await page.locator('#bc-icons .bt-ip .k-planet').count();
      await page.click('[data-bc-look=bubble]'); await page.click('[data-bc-icon=wallet]'); await page.waitForLoadState('networkidle'); seen.broken = await page.evaluate(() => [...document.querySelectorAll('.bt-av img')].filter(i => i.src.includes('/planet') && !i.naturalWidth).length); seen.face = await page.locator('#bc-face .k-bubble').count(); await shot('编辑'); await page.click('#bc-save'); await page.locator('#bc-body .bc-hero').waitFor(); await page.click('#bt-card [data-bc-shut]');
      await edit(); await page.click('[data-bc-look=img]'); await page.setInputFiles('#bc-pick', png); await page.locator('#bc-face img').waitFor(); await shot('上传'); await page.click('#bc-save'); await page.locator('#bc-body .bc-hero').waitFor(); await page.click('#bt-card [data-bc-shut]');
      await edit(); await page.click('[data-bc-look=img]'); await page.setInputFiles('#bc-pick', process.argv[3]); await page.locator('#bc-err').waitFor({ state: 'visible' }); seen.bad = await page.locator('#bc-err').innerText(); await page.click('#bc-save'); await page.locator('#bc-body .bc-hero').waitFor(); await page.click('#bt-card [data-bc-shut]'); seen.dots = await page.evaluate(() => [...document.querySelectorAll('.bots .s-run')].map(x => getComputedStyle(x, '::before').content)); await edit();
      seen.wide = await page.evaluate(() => { const d = document.querySelector('#bc-body'); return d.scrollWidth > d.clientWidth; });
    } catch (e) { seen.stuck = String(e).slice(0, 400); }
  }));
} finally { await browser.close(); }
console.log(JSON.stringify(out));
""".replace("__SHELL__", (ROOT / "tests/tools/playwright_shell.mjs").as_uri())


FACES = r"""
const q=s=>document.querySelector(s),all=s=>[...document.querySelectorAll(s)],wait=()=>new Promise(r=>setTimeout(r,60)),kind=e=>e&&e.firstElementChild?e.firstElementChild.className:e&&e.textContent;
const out={};for(const w of [402,1280]){await page.setViewportSize({width:w,height:874});await page.reload();await page.locator('.hl .bt-face').waitFor();
out[w]=await page.evaluate(async([q,all,wait,kind])=>{q=eval(q);all=eval(all);wait=eval(wait);kind=eval(kind);const r={};
r.head=kind(q('.hl>.bt-face'));r.sw=kind(q('#sw>.bt-face'));r.dot=getComputedStyle(q('.hl>.dot')).display;r.size=q('.hl .bt-av').getBoundingClientRect().width;
r.mail=all('.pline .pa').map(kind);r.badge=all('.bt-face .n,.pa .bt-moon').length;
const ids=all('svg [id]').map(x=>x.id);r.own=new Set(ids).size===ids.length;
const a=q('.pline .pa').innerHTML;q('#chat').insertAdjacentHTML('beforeend',q('.pline').outerHTML.replace(/<span class="pa[\s\S]*?<\/span>(?=<)/,'<span class="pa">巡</span>'));await wait();r.later=kind(all('.pline .pa').pop());r.kept=q('.pline .pa').innerHTML===a;
q('#sidelist').innerHTML=q('#sidelist').innerHTML.replace('k-bubble t-b s-run','k-planet t-b s-slp');await wait();r.follow=[kind(q('.hl>.bt-face')),kind(q('.pline .pa'))];
r.tip=q('#sw>.bt-face').getAttribute('aria-label');q('#sw').innerHTML='<span class="dot"></span><b>重写</b>';await wait();r.again=[all('#sw>.bt-face').length,getComputedStyle(q('#sw>.dot')).display];
all('.bots [data-pid]').forEach(x=>x.dataset.pid='w1:other');document.dispatchEvent(new Event('tower-painted'));r.gone=[all('.hl>.bt-face,#sw>.bt-face').length,getComputedStyle(q('.hl>.dot')).display!=='none'];return r},[q,all,wait,kind].map(String))}return out"""


# 假接口：页面里自己记着规矩、提议、笔记，规则和真接口一样
MEMO_API = r"""
var DB={rules:[{n:1,text:"先说结论"}],asks:[{n:2,text:"以后别发表情"},{n:3,text:"以后 <b>六点前</b> 发"}],notes:[{n:4,text:"周一数据晚到",why:"再犯",at:1798800000}],max:20,why:{"纠正":"你纠正过","再犯":"又踩了一次"}},POSTS=window.POSTS=[],FAIL="";
window.failNext=function(t){FAIL=t};
window.fetch=function(u,o){var d,json=function(x,s){return Promise.resolve(new Response(JSON.stringify(x),{status:s||200}))};
if(u.indexOf("/bots/mentions")===0)return json({enabled:true,hub:"work",bot:"巡检助手",id:"b1",boss:true,live:{},tasks:[],asks:DB.asks});
if(u==="/bots/m")return json(FEED_);if(u.indexOf("/bots/memo?")===0)return json(DB);
if(u==="/bots/memo"){d=JSON.parse(o.body);POSTS.push([d.op,d.n||0,d.text||"",o.headers["X-Board-Token"]]);if(FAIL){var f=FAIL;FAIL="";return json({error:f},400)}
var at=function(k){var i=DB[k].findIndex(function(r){return r.n===d.n});return DB[k].splice(i,1)[0]},r;
if(d.op==="rule_add")DB.rules.push({n:9,text:d.text});if(d.op==="rule_set")DB.rules.find(function(r){return r.n===d.n}).text=d.text;if(d.op==="rule_del")at("rules");if(d.op==="ask_no")at("asks");if(d.op==="note_del")at("notes");
if(d.op==="ask_yes"){r=at("asks");DB.rules.push({n:r.n,text:d.text||r.text})}if(d.op==="note_up"){r=at("notes");DB.rules.push(r)}return json({ok:true})}return json({})};
"""
MEMO = r"""
const out={};for(const w of [402,1280]){await page.setViewportSize({width:w,height:874});await page.reload();const r=out[w]={},txt=s=>page.locator(s).allInnerTexts(),posts=()=>page.evaluate(()=>POSTS.splice(0));
await page.locator('#bmAsk p').waitFor();r.ask=await txt('#bmAsk small,#bmAsk p');r.low=await page.evaluate(()=>[...document.querySelectorAll('#bmAsk button')].map(b=>b.offsetHeight));
await page.click('[data-bma=edit]');await page.fill('#bmAsk textarea',' ');await page.click('[data-bma=yes]');r.empty=[await page.locator('#bmAsk .bad').innerText(),(await posts()).length];await page.fill('#bmAsk textarea','以后少发表情');await page.evaluate(()=>{failNext('没写进去');document.dispatchEvent(new Event('bt-stale'))});await page.waitForTimeout(80);r.typing=await page.inputValue('#bmAsk textarea');
await page.click('[data-bma=yes]');await page.locator('#bmAsk .bad').waitFor();r.bad=[await page.locator('#bmAsk .bad').innerText(),await page.inputValue('#bmAsk textarea')];
await page.click('[data-bma=yes]');await page.locator('#bmAsk p',{hasText:'六点前'}).waitFor();r.next=await txt('#bmAsk p');r.cardPosts=await posts();
if(w>900)await page.click('.bt-nm');else{await page.locator('details.menu>summary').click();await page.click('.bt-mi')}
await page.locator('.bt-menu button',{hasText:'资料卡'}).click();await page.locator('#bc-rules .bc-r').first().waitFor();r.title=await page.locator('#bc-title').innerText();r.rules=await txt('#bc-rules .bc-r>div');r.notes=await txt('#bc-notes .bc-r>div');r.asks=await txt('#bc-asks .bc-ask p');r.count=await txt('#bc-rules .bc-sec-h em,#bc-notes .bc-sec-h em');
r.wide=await page.evaluate(()=>{const d=document.querySelector('#bc-body');return d.scrollWidth>d.clientWidth});r.small=await page.evaluate(()=>[...document.querySelectorAll('#bt-card button')].filter(b=>b.offsetParent&&b.offsetHeight<(innerWidth<900?40:30)).length);
await page.click('#bc-asks [data-bcm=ask_no]');await page.locator('#bc-asks').waitFor({state:'detached'});
await page.click('#bc-rules [data-bc-edit="1"]');await page.fill('#bc-rule-ed','先说结论，再说原因');await page.evaluate(()=>failNext('网络断了'));await page.click('#bc-rules [data-bcm=rule_set]');await page.locator('#bc-err').waitFor({state:'visible'});r.keep=await page.inputValue('#bc-rule-ed');await page.click('#bc-rules [data-bcm=rule_set]');await page.locator('#bc-rules .bc-r',{hasText:'再说原因'}).waitFor();
await page.click('#bc-notes [data-bcm=note_up]');await page.locator('#bc-notes .bc-none').waitFor();
await page.click('#bc-rules [data-bc-sure="r4"]');r.unsure=(await page.evaluate(()=>POSTS.length));await page.click('#bt-card .sure');await page.locator('#bc-rules .bc-r',{hasText:'周一'}).waitFor({state:'detached'});
await page.evaluate(()=>failNext('这条已经是规矩了'));await page.fill('#bc-new-rule','先说结论');await page.press('#bc-new-rule','Enter');await page.locator('#bc-err').waitFor({state:'visible'});r.err=[await page.locator('#bc-err').innerText(),await page.inputValue('#bc-new-rule')];
await page.press('#bc-new-rule','Enter');await page.waitForFunction(()=>document.querySelector('#bc-new-rule').value==='');r.end=await txt('#bc-rules .bc-r>div');r.posts=await posts();
await page.click('#bt-card [data-bc-shut]');await page.evaluate(()=>document.dispatchEvent(new Event('bt-stale')));await page.locator('#bmAsk').waitFor({state:'hidden'})}return out"""


def page_html(bots=None):
    bots = bots or BOTS
    data = {"bots": bots, "groups": GROUPS, "broken": False, "style": "bubble", "motion": True}
    with mock.patch.object(sidebar.snapshot, "cards", return_value=(bots, data)):
        side = sidebar.side([], {})["html"]
    extra = ".chat{padding:0 16px}.chat .b{margin:8px 0}.chat .in p{margin:0}#main{flex:1;min-width:0;display:flex;flex-direction:column}.side{width:300px;padding:10px;box-sizing:border-box}body{display:flex;margin:0;font:15px var(--sans);background:var(--bg);color:var(--fg)}@media(max-width:899px){body{display:block}.side{width:auto}}"
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'<style>{TOKENS}{mirror_ui_ask.CSS}{LT_CSS}{mirror_ui_peer.CSS}{sidebar.chat_css()}{extra}</style></head><body data-list data-csrf="tok-1">'
            f'<div class="side">{sidebar.side_ui.new_items()}<div id="sidelist" data-hub-view="all">{side}</div></div>'
            f'<div id="main"><div class="head"><div class="hl"><b class="nm">巡检助手</b></div><details class="menu"><summary>更多</summary>{sidebar.side_ui.menu_item({}, "t")}</details></div>'
            f'<div class="cw"><div class="chat" id="chat">{CHAT}</div></div><textarea id="txt"></textarea><div id="rail"></div></div>'
            f'<script>(function(){{{STUB.replace("LOG=[]", "LOG=window.LOG=[]")}{mirror_ui_ask.JS}{LT_JS}{sidebar.chat_js()}mounts.forEach(function(f){{f()}})}})()</script></body></html>')


class BotsBrowserTest(unittest.TestCase):
    def test_bots_in_the_session_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = {"drive.mjs": DRIVER, "page.html": page_html(), "data.json": json.dumps({"feed": FEED, "options": OPTIONS, "mentions": MENTIONS})}
            for name, text in files.items():
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            done = subprocess.run(["node", *(str(Path(tmp) / n) for n in files), os.environ.get("BOTS_SHOTS", "")], capture_output=True, text=True, timeout=110)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        for size, seen in json.loads(done.stdout).items():
            with self.subTest(size=size):
                self.assertEqual((seen["errors"], seen.get("stuck")), ([], None))
                self.assertEqual(seen["mail"], [["m1", False, "", ""], ["m2", True, "2 封", "右侧展开"], ["m3", True, "", "右侧展开"], ["m4", True, "", "会话已关"]])
                self.assertEqual(seen["chips"], 0)  # 顶上不再排一行来信的会话：左侧列表已经有了
                self.assertFalse(seen["wide"])
                self.assertEqual([x.strip() for x in seen["unpacked"]], ["第一封", "第二封"])
                self.assertEqual(seen["carried"], [1, True])  # 归拢后前几封的截图和「查看完整正文」还在
                self.assertEqual(seen["opened"], [["side /s/w1:p2?embed=1&from=w1:p1&mail=m2 #2 甲线"], ["已展开"]])
                self.assertEqual(seen["switched"], ["side /s/w1:p3?embed=1&from=w1:p1&mail=m3 #3 乙线", "shut"])
                self.assertEqual((seen["closed"], seen["later"], seen["sel"]), (True, 1, 1))
                self.assertEqual(seen["kid"], ["side /s/w1:p3?embed=1 #3 乙线"])
                self.assertEqual(seen["fold"], [False] * 3)  # 列表整段刷新后，展开着的还展开
                self.assertIn("不用在这里开", seen["selfRun"])
                self.assertEqual((seen["blank"], seen["effort"], seen["err"]), ([0, True], "medium", "起不来"))
                self.assertEqual(seen["fixed"], [False, "这个工具的模型是固定的：DeepSeek Flash · high"])
                self.assertIn("go /s/w1:p9", seen["started"])
                self.assertEqual(seen["menu"], ["资料卡", "取消重点", "移到分组", "编辑", "换工具", "休眠"])
                self.assertEqual((seen["edit"], seen["tpl"]), (["巡检助手", True], ["记账管家", "personal"]))
                self.assertEqual(seen["group"], [False, True, True])
                self.assertEqual(seen["small"], [])
                posts = {}
                for path, body, token in seen["posts"]:
                    self.assertEqual(token, "tok-1")
                    posts.setdefault(path, []).append(body)
                self.assertEqual({k: posts["/bots/launch"][1][k] for k in ("id", "tool", "model", "effort", "cwd", "swap")},
                                 {"id": "b2", "tool": "claude", "model": "sonnet", "effort": "medium", "cwd": "/demo/a", "swap": False})
                self.assertEqual([posts["/bots/save"][0][k] for k in ("id", "was", "no_sleep_tip", "boss")], ["b1", "巡检助手", True, True])
                self.assertEqual(posts["/bots/arrange"], [{"op": "group_add", "name": "客户", "hub": "personal"}])

    def test_refresh_in_one_hub_never_loses_the_avatars(self):
        """单看一边时组名那行会藏起来，收起就没有展开的地方：头像得照样在。工作刷新、个人刷新、切全部再切回都走一遍。"""
        tabs = mirror_ui_hub.tabs({"work": [], "personal": []}, set())
        body = (page_html().replace(' data-hub-view="all">', ">" + tabs, 1).replace("function go(u)", "function filt(){hubFilter()}function go(u)", 1)
                .replace("mounts.forEach(", mirror_ui_hub.JS + "filt();mounts.forEach(", 1))
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in {"refresh.mjs": REFRESH, "page.html": body}.items():
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            done = subprocess.run(["node", str(Path(tmp) / "refresh.mjs"), str(Path(tmp) / "page.html")], capture_output=True, text=True, timeout=110)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        for hub, seen in json.loads(done.stdout).items():
            mine = {"work": ["b5"], "personal": ["b4"]}[hub]
            for step, want in {"all": [], "tab": mine, "reload": mine, "back": mine, "again": mine, "opened": ["b5", "b4"], "kept": ["b5", "b4"]}.items():
                with self.subTest(hub=hub, step=step):
                    self.assertEqual(seen[step], want)

    def test_choosing_avatars(self):
        """整套换、关动效、单独换、上传图片；打不开的图说清楚。"""
        png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c63f8cfc0f01f00050001ff89993d1d0000000049454e44ae426082")
        busy = [{**b, "state": "running", "waits": 0} if b["id"] == "b1" else {**b, "avatar": "planet", "state": "running"} if b["id"] == "b5" else {**b, "avatar": "line"} if b["id"] == "b4" else b for b in BOTS]
        with tempfile.TemporaryDirectory() as tmp:
            files = {"looks.mjs": LOOKS, "page.html": page_html(busy), "data.json": json.dumps({"feed": {**FEED, "bots": busy}, "gallery": avatars.gallery()})}
            for name, text in files.items():
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            (Path(tmp) / "a.png").write_bytes(png)
            done = subprocess.run(["node", *(str(Path(tmp) / n) for n in (*files, "a.png")), os.environ.get("BOTS_SHOTS", ""), str(ROOT / "tower_plugins/bots/planets")], capture_output=True, text=True, timeout=110)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        for size, seen in json.loads(done.stdout).items():
            with self.subTest(size=size):
                self.assertEqual((seen["errors"], seen.get("stuck")), ([], None))
                self.assertEqual(seen["faces"], ["k-bubble", "k-planet", "k-line", "k-bubble", "k-bubble"])
                self.assertEqual(seen["select"], ["none"])  # 苹果内核在链接上点右键会先选中整段字
                self.assertEqual(seen["ids"], [True, True, False])  # 编号重了，后面的头像会用错前面的颜色
                self.assertEqual((seen["moving"], seen["reduced"], seen["still"]), (3, 0, 0))
                self.assertEqual(seen["layers"], ["auto", "-1"])  # 小月球先从前面过，再从后面过
                self.assertEqual((seen["cards"], seen["follow"], seen["choices"], seen["face"]), (["气泡"], "跟整套", 16, 1))
                self.assertEqual(seen["broken"], 0)
                self.assertEqual((seen["bad"], seen["wide"]), ("这张图打不开，换一张试试", False))
                style, motion, own, up, none = seen["posts"]
                self.assertFalse({"avatar", "avatar_image"} & set(none))  # 选了上传却没给图：原来的头像不动
                self.assertEqual(seen["dots"], ['""', "none"])  # 星球有小月球绕着，不再另加绿点
                self.assertEqual((style, motion), ({"op": "style", "style": "planet"}, {"op": "motion", "on": False}))
                self.assertEqual((own["avatar"], own["icon"]), ("bubble", "wallet"))
                self.assertTrue(up["avatar_image"].startswith("data:image/jpeg;base64,"))
                self.assertNotIn("avatar", up)

    def test_avatars_follow_into_the_chat(self):
        """标题栏、手机顶栏和机器人来信都换成头像；任务会话的来信照旧是色块；换风格、换会话跟着变。"""
        busy = [{**b, "state": "running", "state_label": "运行中", "waits": 1} if b["id"] == "b1" else b for b in BOTS]
        body = page_html(busy).replace('<div class="hl">', '<button id="sw"><span class="dot"></span><b>巡检助手</b></button><div class="hl"><span class="dot"></span>', 1)
        body = body.replace(CHAT, mail("m1", "w9:old", "巡检助手", "换过窗口的旧来信") + mail("m2", "w1:p6", "改名前的巡查台", "按窗口认") + mail("m3", "w1:p2", "#2 甲线", "任务会话"), 1)
        got = nav_perf.PerfDockLayoutTest.run_browser(self, FACES, {"width": 1280, "height": 874}, body)
        for width in ("402", "1280"):
            with self.subTest(width=width):
                seen = got[width]
                self.assertEqual((seen["head"], seen["sw"], seen["dot"], seen["size"]), ("bt-av k-bubble t-b s-run", "bt-av k-bubble t-b s-run", "none", 28))
                self.assertEqual(seen["mail"], ["bt-av k-bubble t-b", "bt-av k-bubble t-b", "2"])
                self.assertEqual((seen["badge"], seen["own"], seen["kept"]), (0, True, True))  # 编号和左侧重名，手机上左侧一藏头像就没颜色
                self.assertEqual(seen["later"], "bt-av k-bubble t-b")
                self.assertEqual(seen["follow"], ["bt-av k-planet t-b s-slp", "bt-av k-planet t-b"])
                self.assertEqual((seen["tip"], seen["again"]), ("巡检助手：运行中", [1, "none"]))  # 手机顶栏会被单独重写，头像要补回来
                self.assertEqual(seen["gone"], [0, True])

    def test_rules_and_notes(self):
        """输入框上方点头、改几个字再记、没记成不丢字；弹窗里加、改、删、升成规矩。"""
        card = memo_ui.chat_notice({"id": "w1:p1"}, {}, "t", False)
        self.assertEqual((memo_ui.chat_notice({"id": "w1:p1"}, {}, "t", True), memo_ui.chat_notice({"id": "w1:p1"}, {}, "", False)), ("", ""))
        body = page_html().replace('<textarea id="txt">', card + '<textarea id="txt">', 1).replace("<script>(function(){", f"<script>{MEMO_API.replace('FEED_', json.dumps(FEED, ensure_ascii=False))}(function(){{", 1)
        got = nav_perf.PerfDockLayoutTest.run_browser(self, MEMO, {"width": 1280, "height": 874}, body)
        for width in ("402", "1280"):
            with self.subTest(width=width):
                seen = got[width]
                self.assertEqual(seen["ask"], ["它想记成规矩（还有 1 条），你点了才算", "以后别发表情"])
                self.assertGreaterEqual(min(seen["low"]), 40 if width == "402" else 30)
                self.assertEqual((seen["typing"], seen["bad"]), ("以后少发表情", ["没写进去", "以后少发表情"]))  # 正改着字，后台刷新不能冲掉
                self.assertEqual(seen["next"], ["以后 <b>六点前</b> 发"])
                self.assertEqual(seen["cardPosts"], [["ask_yes", 2, "以后少发表情", "tok-1"]] * 2)
                self.assertEqual((seen["title"], seen["rules"], seen["asks"]), ("机器人资料卡", ["先说结论", "以后少发表情"], ["以后 <b>六点前</b> 发"]))
                self.assertEqual((len(seen["notes"]), seen["count"]), (1, ["2 条 · 下一句话生效", "1/20 · 冲突时听规矩"]))
                self.assertIn("又踩了一次 · ", seen["notes"][0])
                self.assertEqual((seen["wide"], seen["small"]), (False, 0))
                self.assertEqual(seen["keep"], "先说结论，再说原因")  # 没保存成，打的字还在
                self.assertEqual(seen["empty"], ["写点内容再记，或者点取消", 0])
                self.assertEqual(seen["unsure"], 4)  # 点第一下垃圾桶只是再问一句
                self.assertEqual(seen["err"], ["这条已经是规矩了", "先说结论"])
                self.assertEqual(seen["end"], ["先说结论，再说原因", "以后少发表情", "先说结论"])
                self.assertEqual([p[:3] for p in seen["posts"]], [["ask_no", 3, ""], *[["rule_set", 1, "先说结论，再说原因"]] * 2, ["note_up", 4, ""], ["rule_del", 4, ""], ["rule_add", 0, "先说结论"], ["rule_add", 0, "先说结论"]])

    def test_every_skin_keeps_the_top_row_and_avatars_in_shape(self):
        """皮肤自己改过页签和列表行：不能让「+」压住页签，也不能把行的内边距套到头像上。"""
        tabs = mirror_ui_hub.tabs({"work": [], "personal": []}, set(), 3)
        body = page_html().replace('<div id="sidelist" data-hub-view="all">', new_session.side_button() + '<div id="sidelist" data-hub-view="all">' + tabs, 1)
        css = [f"<style>{x}</style>" for x in (sessions_ui.page_css(), new_session.CSS, *(p.read_text(encoding="utf-8") for p in sorted((ROOT / "tower_themes").glob("*/theme.css"))))]
        body = body.replace("</head>", css[0] + css[1] + f"<style>{sidebar.chat_css()}</style>" + "".join(css[2:]) + "</head>", 1)
        skins = ["", *(p.name for p in sorted((ROOT / "tower_themes").iterdir()) if (p / "theme.css").exists())]
        got = nav_perf.PerfDockLayoutTest.run_browser(self, """const out={};for(const w of [402,1280]){await page.setViewportSize({width:w,height:874});out[w]=await page.evaluate(skins=>skins.map(k=>{const w=innerWidth,bare=q=>getComputedStyle(document.querySelector(q)).backgroundColor==='rgba(0, 0, 0, 0)',edge=(q,n)=>{const c=getComputedStyle(document.querySelector(q));return c.borderTopWidth===n&&(n==='0px'||c.borderTopColor==='rgba(0, 0, 0, 0)')},h=document.documentElement;h.dataset.skin=h.dataset.palette=k;h.dataset.theme='dark';const s=document.querySelector('.bots a.bt-big');s.classList.add('sel');
const t=document.querySelector('.hub-tabs').getBoundingClientRect(),p=document.querySelector('.ns-plus').getBoundingClientRect(),a=getComputedStyle(document.querySelector('.bots .bt-f')),b=getComputedStyle(document.querySelector('.bots .bt-big'));return [k,p.left-t.right>=4,Math.abs(p.top+p.height/2-t.top-t.height/2)<=3,a.paddingLeft,b.paddingLeft,a.minHeight,b.minHeight,b.boxShadow.includes('2px 0px 0px 0px inset'),bare('.hub-tabs')&&bare('.hub-tabs [aria-selected=false]')&&bare('.ns-plus')&&!bare('.hub-tabs [aria-selected=true]')&&edge('.ns-plus','0px')&&edge('.hub-tabs [aria-selected=true]',w>899?'0px':'4px')&&(w>899||getComputedStyle(document.querySelector('.hub-tabs [aria-selected=true]')).backgroundClip==='padding-box')]}),SKINS)}return out""".replace("SKINS", json.dumps(skins)),
            {"width": 1280, "height": 874}, body)
        for width in ("402", "1280"):
            self.assertEqual(got[width], [[k, True, True, "0px", "10px", *got[width][0][5:]] for k in skins], width)
            self.assertTrue(got[width][0][-1])  # 只有选中的带底；手机点得到 40 高，底只画 32


if __name__ == "__main__":
    unittest.main()
