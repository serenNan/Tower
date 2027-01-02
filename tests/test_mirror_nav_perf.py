"""性能圆圈执行真实 JS；虚拟时间、DOM 与 fetch，不采集机器数据。"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.core.mirror_nav as nav
from tests.feature_file import here, needs
from tower_app.features.web.core.ui_theme import TOKENS

NODE = shutil.which('node')
BROWSER = r'''
const {createRequire}=require('node:module'),fixture=FIXTURE;
const {chromium}=createRequire(PW+'/')('playwright');
(async()=>{let browser=await chromium.launch({headless:true,executablePath:SHELL_PATH});
try {let page=await browser.newPage({viewport:VIEWPORT,...EXTRA});
await page.route('**/*',r=>r.request().url()==='http://perf.fixture/'?
r.fulfill({contentType:'text/html',body:fixture}):r.abort());
await page.goto('http://perf.fixture/');await page.waitForTimeout(300);
const result=await (async()=>{ACTIONS})();console.log(JSON.stringify(result));
} finally {await browser.close()}})().catch(e=>{console.error(e);process.exit(1)})
'''

TOOLS = Path(__file__).resolve().parent / 'tools'


class ShellUnavailable(RuntimeError):
    """测试浏览器壳不可用；带原因，跳过时原样告诉调用方，不静默吞掉。"""


def cached_shell():
    """测试浏览器只取自本机缓存的 Playwright headless shell；失败抛 ShellUnavailable（不碰日常 Chrome）。"""
    if not NODE:
        raise ShellUnavailable('没找到 node，无法解析缓存的 headless shell')
    try:
        r = subprocess.run([NODE, str(TOOLS / 'playwright_shell.mjs')], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise ShellUnavailable('解析缓存的 headless shell 超时（30 秒）') from None
    if r.returncode != 0:
        raise ShellUnavailable((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip()
                               else '解析缓存的 headless shell 失败，无输出')
    try:
        got = json.loads(r.stdout)
    except ValueError:
        raise ShellUnavailable('解析缓存的 headless shell 输出不是 JSON') from None
    if not got.get('shell') or not got.get('playwright'):
        raise ShellUnavailable('解析结果缺壳或 Playwright 路径')
    return got['shell'], got['playwright']


@unittest.skipUnless(NODE, '需要 node')
class PerfDockLayoutTest(unittest.TestCase):
    def run_browser(self, actions, viewport=None, fixture=None, phone=False):
        if os.environ.get('TOWER_TEST_SKIP_HEAVY') == '1':  # tests/run_all.py 日常全量默认置 1，单独跑不受影响
            self.skipTest('TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器')
        try:
            shell, playwright = cached_shell()
        except ShellUnavailable as exc:
            self.skipTest(f'真浏览器不可用，跳过（不碰日常 Chrome）：{exc}')
        navigation = nav.tabs('/')
        fixture = fixture or ('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'
                   '<style>' + TOKENS + nav.CSS + '</style><body class="tn-pad">'
                   '<script>window.fetch=()=>new Promise(()=>{});</script><header class="bar">'
                   + navigation + '</header><main id="outside">看板</main>'
                   + '<script>window.tnEsc=()=>false;</script>')
        code = BROWSER.replace('PW', json.dumps(playwright))
        code = code.replace('VIEWPORT', json.dumps(viewport or {'width': 390, 'height': 844}))
        code = code.replace('EXTRA', '{isMobile:true,hasTouch:true}' if phone else '{}')
        code = code.replace('SHELL_PATH', json.dumps(shell))
        code = code.replace('FIXTURE', json.dumps(fixture)).replace('ACTIONS', actions)
        result = subprocess.run([NODE, '-'], input=code, text=True, capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_mobile_dot_sizes_and_position_without_bottom_strip_space(self):
        navigation = nav.tabs('/')
        mobile = ('<!doctype html><head><meta name="viewport" content="width=device-width,initial-scale=1">'
                  + nav.dock.HEAD + '<style>' + TOKENS + nav.CSS + '</style></head><body class="tn-pad">'
                  '<script>window.fetch=()=>new Promise(()=>{});</script><header class="bar">'
                  + navigation + '</header><main id="outside">看板</main>'
                  + '<script>window.tnEsc=()=>false;</script>')
        got = self.run_browser('''return await page.evaluate(()=>{
let g=document.getElementById('tn-perf'),r=g.getBoundingClientRect(),n=document.querySelector('.tn').getBoundingClientRect(),pressure=document.createElement('span'),value=document.createElement('dd');pressure.className='tn-perf-dot tn-perf-pressure-dot';value.className='tn-perf-pressure';value.appendChild(pressure);g.querySelector('.tn-perf-data').appendChild(value);
let sizes=['normal','warning','critical','stale'].map(level=>{g.dataset.level=level;
let s=getComputedStyle(g.querySelector('summary span')),p=getComputedStyle(pressure),v=getComputedStyle(value);return [s.width,s.height,s.animationName,p.width,p.height,p.backgroundColor===s.backgroundColor,level!=='stale'||p.borderColor===s.borderColor,v.fontWeight,v.fontSize]});
document.getElementById('tnAll').click();let row=!!document.querySelector('.tn-all.on .ta-r[data-do="perf"]');
return {open:g.open,tabs:document.documentElement.dataset.tabs,summary:getComputedStyle(g.querySelector('summary')).display,
width:r.width,height:r.height,padding:getComputedStyle(document.body).paddingBottom,bottom:n.bottom,row,sizes}});''', fixture=mobile)
        self.assertEqual((got['open'], got['tabs'], got['summary'], got['width'], got['height']), (False, ' '.join(here(('docs', 'steward', 'quota'))[:3]), 'none', 0, 0))
        self.assertEqual((got['padding'], got['bottom'], got['row']), ('54px', 844, True))
        self.assertEqual(got['sizes'], [[f'{size}px', f'{size}px', 'none', '8px', '8px', True, True, '700', '14px'] for size in (10, 12, 20, 10)])

    def test_desktop_without_composer_dot_sits_in_nav_under_settings(self):
        first, second, scroll = nav.FOLDS  # 每一档收紧的前后各量一次，加了入口也不会叠
        heights = [first + 1, first, second + 1, second, scroll + 1]
        got = self.run_browser('''let out=[];for(let height of HEIGHTS){await page.setViewportSize({width:1200,height});
out.push(await page.evaluate(()=>{
let r=document.getElementById('tn-perf').getBoundingClientRect(),gear=document.querySelector('.tn-set').getBoundingClientRect(),nav=document.querySelector('.tn');
return [r.x+r.width/2,gear.x+gear.width/2,r.top>=gear.bottom,r.right<=64,nav.scrollHeight<=nav.clientHeight,getComputedStyle(document.body).paddingBottom]}))}return out;'''.replace('HEIGHTS', str(heights)),
                               {'width': 1200, 'height': 900})
        for height, (dot, gear, below, inside, fits, padding) in zip(heights, got, strict=True):
            with self.subTest(height=height):
                self.assertLess(abs(dot - gear), 1)
                self.assertEqual((below, inside, fits, padding), (True, True, True, '0px'))

    @needs('steward', 'creator')
    def test_landscape_phone_scrolls_entries_above_dot(self):
        got = self.run_browser('''return await page.evaluate(()=>{let nav=document.querySelector('.tn'),out=[];
for(let top of [0,9999]){nav.scrollTop=top;let r=document.getElementById('tn-perf').getBoundingClientRect(),n=nav.getBoundingClientRect();
out.push([n.bottom<=r.top,nav.contains(document.elementFromPoint(r.x+16,r.y+16))])}
return [nav.scrollHeight>nav.clientHeight,...out]});''', {'width': 932, 'height': 430})
        self.assertEqual(got, [True, [True, False], [True, False]])  # 滚到哪都不盖住入口

    def test_escape_closes_panel_when_chat_style_focus_returns_to_draft(self):
        got = self.run_browser('''await page.locator('#tn-perf summary').click();
await page.evaluate(()=>{let x=document.createElement('textarea');x.id='draft';x.value='保留草稿';document.body.appendChild(x);x.focus()});
await page.keyboard.press('Escape');return [await page.locator('#tn-perf').evaluate(e=>e.open),
await page.locator('#draft').inputValue(),await page.locator('#tn-perf summary').evaluate(e=>e===document.activeElement)];''')
        self.assertEqual(got, [False, '保留草稿', True])

    def test_machine_off_404_hands_polling_back_to_core_nav(self):
        """真浏览器：页面开着时关掉机器状态，/perf.json 回 404 后机器轮询停下、核心接手轮询 /nav.json，角标和横幅继续更新。"""
        from tower_plugins.machine import ui as machine_ui
        fixture = (
            '<!doctype html><head><meta charset="utf-8"><style>' + TOKENS + nav.CSS + machine_ui.CSS + '</style></head>'
            '<body><nav class="tn"><a href="/issues"><i id="tn-dot-issues" class="tn-dot" hidden></i></a>' + machine_ui.DOCK_BTN + '</nav>'
            '<form class="say" style="position:fixed;left:80px;right:16px;bottom:0;height:44px"></form>'
            '<script>window.__seen=[];window.tnBanners={wb:function(rows){window.__banner=rows}};var perf404=false;'
            'var origST=window.setTimeout.bind(window);window.setTimeout=function(fn,ms){return origST(fn,ms>=10000?80:ms)};'
            'window.fetch=function(u){window.__seen.push(u);'
            'if(u.indexOf("/perf.json")===0){if(perf404)return Promise.resolve(new Response("not found",{status:404}));'
            'return Promise.resolve(new Response(JSON.stringify({level:"normal",headline:"正常",summary:"正常",stale:false,updated_at:Date.now()/1000,'
            'pressure:{value:1,label:"正常"},load:{one:2,cores:10},swap:{used:1,total:4,percent:25},memory:{total:24,used:16,compressed:2},'
            'claude:{count:1,memory:1},codex:{count:0,idle:0,memory:0},chronod:{count:0,memory:0},alerts:[],plan:{fix:[],totals:null},'
            'badges:{issues:{dot:false,hot:false}},banners:{wb:["初始"]}}),{status:200}))}'
            'if(u==="/nav.json")return Promise.resolve(new Response(JSON.stringify({badges:{issues:{dot:true,hot:true}},banners:{wb:["接手后更新"]}}),{status:200}));'
            'return new Promise(function(){})};</script>'
            + nav.NAV_POLL_JS + machine_ui.HTML + machine_ui.JS + '</body>'
        )
        got = self.run_browser('''
await page.waitForFunction(()=>window.__seen.some(u=>u.startsWith('/perf.json'))&&document.body.classList.contains('tn-perf-below'),null,{timeout:4000});
const before=await page.evaluate(()=>({seen:[...window.__seen],banner:window.__banner,dotHidden:document.getElementById('tn-dot-issues').hidden,below:document.body.classList.contains('tn-perf-below')}));
await page.evaluate(()=>{perf404=true;window.__seen.length=0});
await page.waitForFunction(()=>window.__seen.filter(u=>u==='/nav.json').length>=2,null,{timeout:4000});
const after=await page.evaluate(()=>({seen:[...window.__seen],banner:window.__banner,dotHidden:document.getElementById('tn-dot-issues').hidden,ext:window.__tnPollExt,perfEl:!!document.getElementById('tn-perf'),monEl:!!document.getElementById('tnMon'),below:document.body.classList.contains('tn-perf-below')}));
return {before,after};''', {'width': 1000, 'height': 1200}, fixture)
        self.assertTrue(any(u.startswith('/perf.json') for u in got['before']['seen']))
        self.assertNotIn('/nav.json', got['before']['seen'])
        self.assertEqual(got['before']['banner'], ['初始'])
        self.assertTrue(got['before']['dotHidden'])
        self.assertTrue(got['before']['below'])
        # 404 后：最多发一次 /perf.json 拿到 404 就停下，收起圆点与「机器」按钮并摘掉 tn-perf-below，转而连续请求 /nav.json，角标和横幅更新
        self.assertEqual(sum(1 for u in got['after']['seen'] if u.startswith('/perf.json')), 1)
        self.assertGreaterEqual(sum(1 for u in got['after']['seen'] if u == '/nav.json'), 2)
        self.assertEqual(got['after']['banner'], ['接手后更新'])
        self.assertFalse(got['after']['dotHidden'])
        self.assertEqual(got['after']['ext'], 0)
        self.assertFalse(got['after']['perfEl'])
        self.assertFalse(got['after']['monEl'])
        self.assertFalse(got['after']['below'])
