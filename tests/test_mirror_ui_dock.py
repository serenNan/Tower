import json
import re
import subprocess
import unittest

from tests.test_mirror_server import srv  # noqa: F401  先把脚本目录放进搜索路径
import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.chat import mirror_left_resize, mirror_ui_fold
from tower_app.features.web.core import mirror_nav as nav, mirror_settings as settings, mirror_ui_dock as dock
from tower_app.features.web.core.ui_theme import TOKENS
from tower_plugins.voice.ui import mirror_voice_diary_ui as diary_ui
from tests import test_mirror_nav_perf as nav_perf  # 只借它起浏览器那段；整模块引入，别把它的用例再收一遍

from tests.feature_file import has, here, needs

WIDE_FOUR = here(("docs", "steward", "issues", "quota", "todo", "command"))[:4]   # 没装的由后面的补上


def head(rail=None, pins=None, wide=True, phone=False):
    """跑 <head> 里那段：返回 <html> 上的标记（没生效是 None）和四个常用的先后。"""
    store = {k: v for k, v in (("tn-rail", rail), ("tn-pins", pins)) if v is not None}
    js = dock.HEAD.removeprefix("<script>").removesuffix("</script>")
    code = f"""const store={json.dumps(store)},vars={{}},data={{}};globalThis.window=globalThis;
globalThis.localStorage={{getItem:k=>k in store?store[k]:null}};globalThis.matchMedia=q=>({{matches:q.includes("max-width:899px")?{json.dumps(phone)}:{json.dumps(wide)},addEventListener(){{}}}});
globalThis.document={{documentElement:{{dataset:data,style:{{setProperty:(k,v)=>vars[k]=v}}}}}};
{js}
console.log(JSON.stringify([data.dock===undefined?null:data.dock,vars]))"""
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


def home(path, store=None, dock_on=True, top=True):
    """跑「直接打开功能页」那段：返回（转去哪，右格要开什么）；没转是 (None, None)。"""
    js = dock.HOME.removeprefix("<script>").removesuffix("</script>")
    code = f"""const kept={json.dumps(store or {})},u=new URL({json.dumps(path)},"http://x");let went=null;globalThis.self={{}};globalThis.top={"self" if top else "{}"};
globalThis.sessionStorage={{getItem:k=>k in kept?kept[k]:null,setItem:(k,v)=>kept[k]=v}};globalThis.document={{documentElement:{{dataset:{'{dock:""}' if dock_on else "{}"},style:{{}}}}}};
globalThis.location={{pathname:u.pathname,search:u.search,hash:u.hash,replace:x=>went=x}};
{js}
console.log(JSON.stringify([went,JSON.parse(kept["tower-sidepane"]||"null")]))"""
    return tuple(json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout))


class DockTests(unittest.TestCase):
    def test_opening_a_page_directly_lands_beside_the_last_session(self):
        """语音、收藏、敲网址直接打开额度：回到刚才那条会话、开在右边，不停在只有竖条的整页。"""
        last = {"tn-last": "/s/w1%3Ap2"}
        self.assertEqual(home("/quota?t=used#relogin", last), ("/s/w1%3Ap2", {"d": 1, "u": "/quota?t=used#relogin"}))
        self.assertEqual(home("/todo"), ("/s", {"d": 1, "u": "/todo"}))
        self.assertEqual(home("/todo", {"tn-last": "//evil.example/s/x"})[0], "/s")
        self.assertEqual(home("/todo?reminder=a%2Fb&reminder_at=9&x=1", last), ("/s/w1%3Ap2?reminder=a%2Fb&reminder_at=9", {"d": 1, "u": "/todo?x=1"}))  # 点提醒通知进来的：会话页去确认
        for path in ("/s", "/s/w1%3Ap2", "/voice", "/b", "/docs/r?doc=x", "/quota?whole=1", "/quota?t=used&whole=1", "/quota?embed=1", "/quota/accounts"):
            self.assertEqual(home(path, last), (None, None), path)
        self.assertEqual(home("/quota", {**last, "tn-whole": "1"}), (None, None))  # 右边开不了退回整页的：接着点别的也留在整页
        self.assertEqual(home("/quota", last, dock_on=False), (None, None))  # 手机、竖屏、选了竖条
        self.assertEqual(home("/quota", last, top=False), (None, None))
        self.assertIn(dock.HEAD + dock.HOME, settings.inject("<html><head></head><body></body></html>"))

    def test_every_entry_is_reachable(self):
        """导航里每个入口（看板、会话除外）都要分到「全部」的某一组，不然撤了竖条就找不到它。"""
        self.assertEqual(sorted(dock.KEYS), sorted(h[1:] for h, _, _ in nav.TABS if h not in ("/", "/s")))
        self.assertEqual(len(dock.KEYS), len(set(dock.KEYS)))
        self.assertTrue(set(dock.KEYS) <= set(dock.WORDS))

    def test_groups_order_matches_baseline(self):
        """「全部」面板分组顺序与搬家前（fa0076eb）完全一致。"""
        got = dock.GROUPS if has("steward") else tuple((name, tuple(sorted(ks))) for name, ks in dock.GROUPS)   # 少了管家，跟在它后面的先后会变
        row = lambda *ks: here(ks) if has("steward") else tuple(sorted(here(ks)))
        self.assertEqual(got, (
            ("看一眼", row("c", "issues", "quota", "todo")),
            ("阅读", row("docs", "radar")),
            ("干活", row("creator", "orders", "steward", "command", "voice", "task")),
        ))
        self.assertEqual(dock.SPARE, ("todo", "command"))

    def test_mark_only_on_wide_screens_without_the_rail_choice(self):
        self.assertEqual(head()[0], " ".join(WIDE_FOUR))
        self.assertIsNone(head(wide=False)[0])
        self.assertIsNone(head(rail="1")[0])
        self.assertIn("orientation:landscape", dock.WIDE)
        self.assertIn("min-height:500px", dock.WIDE)  # 大屏手机横过来不算电脑

    def test_bad_saved_choice_never_breaks_the_bar(self):
        self.assertEqual(head(pins="坏的")[0], " ".join(WIDE_FOUR))
        kept = here(("quota", "voice", "c", "todo", "task"))
        self.assertEqual(head(pins='["quota","quota","没有","s","voice","c","todo","task"]'), [" ".join(kept), {f"--d-{k}": i for i, k in enumerate(kept, 1)}])
        self.assertEqual(head(pins="[]")[0], "")  # 一个都不放也行：还有「全部」

    def test_rules_never_apply_without_the_mark(self):
        """没有标记（手机、竖屏、选了竖条）时一条都不能匹配：改到共用元素的规则都得带 html[data-dock]。"""
        css = re.sub(r"/\*.*?\*/", "", dock.CSS, flags=re.S)
        for sel in re.findall(r"([^{}]+)\{", css):
            if re.search(r"\.tn(?![\w-])|\.tn-perf|\.tn-wl|\.side|body", sel):
                for one in re.split(r",(?![^(]*\))", sel):
                    self.assertIn("html[data-dock", one, sel)

    def test_nav_keeps_every_link_and_the_settings_button(self):
        """右格、设置、快捷键都按 .tn a 和 #tnSet 找入口：只许藏，不许删。"""
        page = nav.tabs("/s")
        for h, _, _ in nav.visible_tabs():
            self.assertIn(f'<a href="{h}"', page)
        self.assertEqual((page.count('id="tnAll"'), page.count('id="tnSet"')), (1, 1))
        self.assertIn(dock.HEAD, settings.inject("<html><head></head><body></body></html>"))
        self.assertIn('id="tnRail"', settings.PANEL)

    def test_all_pages_keep_unified_left_rail_without_bottom_bar(self):
        """会话页与独立功能页统一保持最左 64px 竖栏，不再把导航横排塞到会话列表左下角。"""
        self.assertNotIn("margin-left:0", dock.CSS)
        self.assertIn('.tn a[href="/s"]{display:flex!important;order:0}', dock.CSS)
        self.assertIn(dock.HEAD, diary_ui.page())

class DockBrowserTests(unittest.TestCase):
    """真浏览器：五格点得到、浮层里每个入口都落到原来的链接上、切回竖条和没加这套东西时一样。"""
    WIDE = {"width": 1280, "height": 800}

    def go(self, actions, viewport=None, lst=True, dock_on=True):
        head_js = '<script>Object.defineProperty(window,"localStorage",{value:{m:{},getItem(k){return k in this.m?this.m[k]:null},setItem(k,v){this.m[k]=String(v)},removeItem(k){delete this.m[k]}}})</script>'
        css = nav.CSS if dock_on else nav.CSS.replace(dock.CSS, "")
        page = ('<!doctype html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' + head_js + (dock.HEAD if dock_on else "")
                + "<style>body,p{margin:0}" + TOKENS + css + ".bar{position:fixed;z-index:20}.wrap{display:flex;height:100vh}.side{box-sizing:border-box;overflow:auto;border-right:1px solid var(--line)}" + mirror_ui_fold.FOLD_CSS + "</style></head><body"
                + (" data-list" if lst else "") + '><script>window.fetch=()=>new Promise(()=>{});window.went=[];window.stopped=0;'
                'addEventListener("keydown",e=>{if(e.key==="Escape"&&e.target.tagName==="INPUT")window.tnEsc(e)},true);'  # 会话页快捷键的写法，排在最前
                'addEventListener("click",e=>{let a=e.target.closest&&e.target.closest(".tn a");if(a&&!window.free){e.preventDefault();went.push(a.getAttribute("href"))}},true)</script>'
                '<header class="bar">' + nav.tabs("/s").replace("" if dock_on else dock.BTN, "") + '</header><div class="wrap"><div class="side">' + "<p>会话</p>" * 60 + '</div><main><textarea id="txt"></textarea></main></div><script>' + mirror_left_resize.JS
                + 'window.tnEsc=()=>{stopped++;return true}</script></body>')  # 真页面里各层 tnEsc 也是在导航之后才装的
        return nav_perf.PerfDockLayoutTest.run_browser(self, actions, viewport or self.WIDE, page)

    BOX = """const box=s=>page.evaluate(s=>{let r=document.querySelector(s).getBoundingClientRect();return [r.left,r.top,r.right,r.bottom].map(Math.round)},s);
const cells=()=>page.evaluate(()=>[...document.querySelectorAll('.tn>a,.tn>button')].filter(e=>e.getClientRects().length).sort((a,b)=>{a=a.getBoundingClientRect();b=b.getBoundingClientRect();return a.left-b.left||a.top-b.top}).map(e=>e.getAttribute('href')||e.id));"""

    def test_links_go_straight_to_where_they_end(self):
        """从整页点到额度这些：直接去它最后停的那一页，不先打开再转一道；新窗口、下载、本页锚点、别处接管的、别的页都不管。"""
        page = "<!doctype html><head>" + dock.HEAD + dock.HOME + "</head><body>" + nav.tabs("/voice") + "</body>"
        got = nav_perf.PerfDockLayoutTest.run_browser(self, "const HTML=" + json.dumps(page) + """;let asked=[];await page.route('http://tower.test/**',one=>{const r=one.request();if(r.isNavigationRequest())asked.push(new URL(r.url()).pathname);return one.fulfill({contentType:'text/html; charset=utf-8',body:HTML})});
const out={},go=async(href,more='',set='')=>{await page.goto('http://tower.test/voice');await page.evaluate(()=>{sessionStorage.setItem('tn-last','/s/w1%3Ap2');sessionStorage.removeItem('tower-sidepane')});asked=[];
 const left=await page.evaluate(([href,more,set])=>{const a=document.createElement('a');a.href=href;a.textContent='去';if(set)a.setAttribute(...set.split('='));document.body.append(a);let stop;addEventListener('click',e=>{stop=e.defaultPrevented;if(more||set)e.preventDefault()});
  if(more==='taken')a.addEventListener('click',e=>e.preventDefault());a.dispatchEvent(new MouseEvent('click',{bubbles:true,cancelable:true,metaKey:more==='meta'}));return [stop,sessionStorage.getItem('tower-sidepane')]},[href,more,set]);await page.waitForTimeout(250);return [[...asked],...left]};
out.quota=await go('/quota?t=used');out.board=await go('/b');for(const [k,...how] of [['meta','meta'],['blank','','target=_blank'],['save','','download=x'],['taken','taken']])out[k]=(await go('/quota',...how)).slice(0,1).concat(await page.evaluate(()=>sessionStorage.getItem('tower-sidepane')));out.here=(await go('/voice#x'))[2];return out;""", self.WIDE)
        self.assertEqual(got["quota"], [["/s/w1%3Ap2"], True, '{"d":1,"u":"/quota?t=used"}'], "只请求一次，直接是最后那一页")
        self.assertEqual(got["board"], [["/b"], False, None])
        for one in ("meta", "blank", "save", "taken"):
            self.assertEqual(got[one], [[], None], one)
        self.assertIsNone(got["here"])

    def test_unified_left_rail_stays_fixed_on_session_and_feature_pages(self):
        """会话页与功能页统一使用最左 64px 固定竖栏：顶部会话+常用，底部机器+全部，不跳变、不占会话列表底部高度。"""
        got = self.go(self.BOX + """let hit=await page.evaluate(()=>[...document.querySelectorAll('.tn>a,.tn>button')].filter(e=>e.getClientRects().length).every(e=>{let r=e.getBoundingClientRect();return e.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2))}));
return {cells:await cells(),tn:await box('.tn'),side:await box('.side'),body:await page.evaluate(()=>getComputedStyle(document.body).marginLeft),hit}""")
        self.assertEqual(got["cells"], ["/s", *("/" + k for k in WIDE_FOUR), "tnMon", "tnAll"])
        self.assertEqual((got["tn"], got["body"]), ([0, 0, 64, 800], "64px"))
        self.assertEqual(got["side"][0], 64)  # 会话列表紧贴 64px 竖栏右侧
        self.assertTrue(got["hit"])

    def test_stands_up_when_the_list_is_away(self):
        got = self.go(self.BOX + """const out=[];for(const c of ['nofl','dpo']){await page.evaluate(c=>document.body.className=c,c);await page.waitForTimeout(260);out.push([await box('.tn'),(await cells()).length,await page.evaluate(()=>getComputedStyle(document.body).marginLeft)])}return out""")
        self.assertEqual(got, [[[0, 0, 64, 800], 7, "64px"]] * 2)

    @needs('orders', 'issues')
    def test_news_behind_the_panel_shows_on_the_button(self):
        got = self.go("""await page.evaluate(()=>{localStorage.setItem('tn-pins','["docs","orders","issues","quota"]');__tnBar.put();tnBar.sync()});
const dot=()=>page.locator('.tn-new:visible').count();const out=[await dot()];
await page.evaluate(()=>{let n=document.getElementById('tn-num-orders');n.hidden=false;n.textContent='3';tnBar.sync()});out.push(await dot());
await page.evaluate(()=>{localStorage.setItem('tn-pins','["docs"]');__tnBar.put();tnBar.sync()});out.push(await dot());await page.click('#tnAll');return {out,num:await page.locator('.ta-c[data-k=orders] .tn-num').textContent()}""")
        self.assertEqual(got, {"out": [0, 0, 1], "num": "3"})  # 接单摆在外面时它自己有数字，不重复亮

    def test_machine_cell_opens_the_panel_in_one_click(self):
        """机器那格：颜色和说明跟着原来的圆点，正常时和旁边几格一个颜色；一点就开，关了能再开。"""
        got = self.go("""const ink=s=>page.evaluate(s=>getComputedStyle(document.querySelector(s+' svg')).color,s),out={};
const state=(lv,words)=>page.evaluate(([lv,words])=>{const g=document.getElementById('tn-perf');g.dataset.level=lv;g.querySelector('summary').title='机器状态：'+words;tnBar.sync()},[lv,words]);
const same=[];for(const lv of ['healthy','stale','warning','critical']){await state(lv,lv);same.push(await ink('#tnMon')===await ink('.tn>a[href="/quota"]'))}out.same=same;
out.two=await page.evaluate(()=>{const p=document.createElement('p');p.style.color='var(--old)';document.body.append(p);return getComputedStyle(p).color===getComputedStyle(document.querySelector('#tnMon svg')).color});
out.said=await page.getAttribute('#tnMon','aria-label');out.dot=await page.locator('.tn-new:visible').count();
const open=()=>page.evaluate(()=>[document.getElementById('tn-perf').open,document.getElementById('tnMon').getAttribute('aria-expanded')]);out.open=[];
const till=on=>page.waitForFunction(on=>document.getElementById('tn-perf').open===on&&document.getElementById('tnMon').getAttribute('aria-expanded')===String(on),on,{timeout:3000}).catch(()=>{});      // 电脑忙时晚几百毫秒才画，固定等会赶在前头
for(let i=0;i<2;i++){await page.click('#tnMon');await till(true);out.open.push(await open());out.shown=await page.locator('.tn-perf-panel').isVisible();await page.click('.tn-perf-close');await till(false);out.open.push(await open())}
out.back=[];const at=()=>page.evaluate(()=>document.activeElement.id);out.back.push(await at());await page.keyboard.press('Enter');await till(true);out.back.push((await open())[0]);await page.keyboard.press('Escape');out.back.push(await at());
await page.click('#tnAll');await page.click('#tnMon');await till(true);out.all=await page.locator('.tn-all.on').count();out.both=(await open())[0];return out""")
        self.assertEqual(got, {"same": [True, True, False, False], "two": True, "said": "机器状态：critical", "dot": 0, "shown": True,
                               "open": [[True, "true"], [False, "false"]] * 2, "back": ["tnMon", True, "tnMon"], "all": 0, "both": True})

    def test_sessions_goes_back_to_the_last_one(self):
        got = self.go("""await page.evaluate(()=>{window.free=1;sessionStorage.setItem('tn-last','/s/w1%3Ap2')});
const [r]=await Promise.all([page.waitForRequest(r=>r.isNavigationRequest()),page.click('.tn>a[href="/s"]')]);return new URL(r.url()).pathname""", lst=False)
        self.assertEqual(got, "/s/w1%3Ap2")

    def test_pages_without_a_list_keep_a_short_rail(self):
        got = self.go(self.BOX + "return {cells:await cells(),tn:await box('.tn'),body:await page.evaluate(()=>getComputedStyle(document.body).marginLeft)}", lst=False)
        self.assertEqual(got, {"cells": ["/s", *("/" + k for k in WIDE_FOUR), "tnMon", "tnAll"], "tn": [0, 0, 64, 800], "body": "64px"})

    def test_every_tile_lands_on_the_original_link(self):
        got = self.go("""let keys=await page.evaluate(()=>{document.querySelector('#tnAll').click();return [...document.querySelectorAll('.tn-all [data-k]')].map(x=>x.dataset.k)});
for(let k of keys){if(!await page.locator('.tn-all.on').count())await page.click('#tnAll');await page.click('.tn-all [data-k="'+k+'"]')}
return {keys,went:await page.evaluate(()=>went)}""")
        self.assertEqual(got["went"], ["/" + k for k in got["keys"]])
        self.assertEqual(sorted(got["went"]), sorted(h for h, _, _ in nav.visible_tabs() if h not in ("/", "/s")))

    def test_escape_closes_only_the_panel(self):
        got = self.go("""await page.click('#tnAll');await page.focus('#txt');
const first=await page.evaluate(()=>{let e=new KeyboardEvent('keydown',{key:'Escape'});return [window.tnEsc(e),stopped,!!document.querySelector('.tn-all.on')]});
const second=await page.evaluate(()=>{let e=new KeyboardEvent('keydown',{key:'Escape'});window.tnEsc(e);return stopped});return {first,second}""")
        self.assertEqual(got, {"first": [True, 0, False], "second": 1})

    def test_escape_in_the_search_box_goes_no_further(self):
        """会话页的快捷键先替输入框问 tnEsc，问完不拦事件；浮层要自己拦住，不然同一下 Esc 又把旁边的讲解页关了。"""
        got = self.go("""await page.evaluate(()=>{window.later=0;document.addEventListener('keydown',e=>{if(e.key==='Escape')later++})});
await page.click('#tnAll');await page.keyboard.press('Escape');const one=await page.evaluate(()=>[document.querySelectorAll('.tn-all.on').length,later,stopped]);await page.keyboard.press('Escape');return {one,two:await page.evaluate(()=>later)}""")
        self.assertEqual(got, {"one": [0, 0, 0], "two": 1})

    def test_escape_while_picking_a_word_keeps_the_panel(self):
        """拼音候选框开着时的 Esc 是取消选字：浮层和已经打的字都留着，也不停会话。"""
        got = self.go("""await page.click('#tnAll');await page.keyboard.type('花');
return page.evaluate(()=>{document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',isComposing:true,bubbles:true,cancelable:true}));return [document.querySelectorAll('.tn-all.on').length,document.querySelector('.ta-q input').value,stopped]})""")
        self.assertEqual(got, [1, "花", 0])

    @needs('steward', 'issues', 'radar')
    def test_switched_off_entry_does_not_take_a_slot(self):
        """业务开关关掉的入口点不到；电脑端放开上限可自由增删不禁用，藏起来的设置项带 hidden。"""
        got = self.go("""await page.evaluate(()=>{document.querySelector('.tn a[href="/issues"]').remove();let s=document.createElement('div');s.id='stg';s.innerHTML=PANEL+'<ul class="nvl"></ul>';document.body.append(s);document.getElementById('tnSet').click()});
const look=()=>page.evaluate(()=>({on:document.querySelectorAll('#dkPins [aria-pressed=true]').length,off:document.querySelectorAll('#dkPins :disabled').length,tip:document.getElementById('dkTip').textContent.slice(0,5),hid:['.dk-set','.dk-pins','.nvl'].map(s=>document.querySelector('#stg '+s).hidden)}));
const a=await look();await page.evaluate(()=>document.querySelector('#dkPins [data-k=radar]').click());const b=await look();
await page.evaluate(()=>document.getElementById('tnRail').click());return {a,b,rail:(await look()).hid,saved:await page.evaluate(()=>localStorage.getItem('tn-pins'))}""".replace("PANEL", json.dumps(dock.PANEL)))
        self.assertEqual(got["a"], {"on": 3, "off": 0, "tip": "已固定 3", "hid": [False, False, True]})
        want = json.dumps([k for k in dock.DEFAULT if k != "issues"] + ["radar"], separators=(",", ":"))
        self.assertEqual((got["b"]["on"], got["b"]["off"], got["saved"], got["rail"]), (4, 0, want, [False, True, False]))

    @needs('steward', 'issues')
    def test_slack_pin_bottom_popup_context_hide_and_drag_reorder(self):
        """Slack 图钉式：弹窗贴左下远离绿灯、点图钉可增删超过4项且不关弹窗、左栏右键隐藏、拖拽排序、一键恢复默认。"""
        base = ["/" + k for k in dock.DEFAULT]
        first, second, last = dock.DEFAULT[0], dock.DEFAULT[1], dock.DEFAULT[-1]
        got = self.go(self.BOX + f"""
await page.click('#tnAll');
const popRect = await box('.tn-all.on');
// 1. 点图钉添加第 5 项（todo）到左栏，弹窗保持打开且不跳页
await page.click('.ta-c[data-k=todo] .ta-pin');
const afterAdd = {{cells: await cells(), open: await page.locator('.tn-all.on').count(), went: await page.evaluate(()=>went.length), resetVis: await page.locator('.ta-r[data-do=reset]').count()}};
// 2. 再点图钉取消固定（{first}）
await page.click('.ta-c[data-k={first}] .ta-pin');
const afterUnpin = await cells();
// 3. 左栏拖拽排序（把 todo 拖到 {second} 位置）
await page.evaluate(()=>{{
  const a=document.querySelector('.tn>a[href="/todo"]'), b=document.querySelector('.tn>a[href="/{second}"]');
  a.dispatchEvent(new Event('dragstart',{{bubbles:true}}));
  b.dispatchEvent(new Event('dragover',{{bubbles:true,cancelable:true}}));
  b.dispatchEvent(new Event('drop',{{bubbles:true,cancelable:true}}));
  a.dispatchEvent(new Event('dragend',{{bubbles:true}}));
}});
const afterDrag = await cells();
// 4. 关闭全部面板后，在左栏右键隐藏 {last}
await page.click('#tnAll');
await page.locator('.tn>a[href="/{last}"]').click({{button:'right'}});
const ctxCount = await page.locator('.tn-ctx.on').count();
await page.click('.tn-ctx.on button[data-op=hide]');
const afterCtxHide = await cells();
// 5. 打开全部面板点恢复默认左栏
await page.click('#tnAll');
await page.click('.ta-r[data-do=reset]');
const afterReset = await cells();
return {{popRect, afterAdd, afterUnpin, afterDrag, ctxCount, afterCtxHide, afterReset}};""")
        self.assertGreaterEqual(got["popRect"][1], 40)  # 顶部远离左上角绿灯
        self.assertTrue(780 <= got["popRect"][3] <= 796, got["popRect"])  # 贴左下展开（含 6px 入场位移）
        self.assertEqual(got["afterAdd"], {"cells": ["/s", *base, "/todo", "tnMon", "tnAll"], "open": 1, "went": 0, "resetVis": 1})
        mid = [x for x in base if x != "/" + first]
        self.assertEqual(got["afterUnpin"], ["/s", *mid, "/todo", "tnMon", "tnAll"])
        self.assertEqual(got["afterDrag"], ["/s", "/todo", *mid, "tnMon", "tnAll"])
        self.assertEqual(got["ctxCount"], 1)
        self.assertEqual(got["afterCtxHide"], ["/s", "/todo", *[x for x in mid if x != "/" + last], "tnMon", "tnAll"])
        self.assertEqual(got["afterReset"], ["/s", *base, "tnMon", "tnAll"])

    def test_hovering_a_tile_counts_as_hovering_the_link(self):
        """「停一下先取好页面」在 document 上听 mouseover，每来一个就先取消上一个：方块自己的那一下不能跟着传上去。"""
        got = self.go("""await page.evaluate(()=>{window.over=[];document.addEventListener('mouseover',e=>over.push(e.target.closest('.tn a')?e.target.closest('.tn a').getAttribute('href'):'别处'))});
await page.click('#tnAll');await page.hover('.ta-c[data-k=todo]');await page.hover('.ta-c[data-k=todo] svg');const on=await page.evaluate(()=>over.slice(-1)[0]);await page.hover('.ta-q');return {on,off:await page.evaluate(()=>over.slice(-1)[0])}""")
        self.assertEqual(got, {"on": "/todo", "off": "别处"})

    def test_machine_row_stays_on_one_line(self):
        """机器状态那行只写前半句；状态再长、字号放大，名字也不换行。"""
        got = self.go("""const out=[];for(const [ui,words] of [['1','内存偏紧 · 没有该处理的，可以挑不用的退出'],['1.3','内存正常，电脑正忙 · 建议先处理下面 3 项'],['1','很长很长的状态'.repeat(9)]]){
await page.evaluate(([ui,words])=>{document.documentElement.style.setProperty('--ui',ui);document.querySelector('#tn-perf>summary').title='机器状态：'+words},[ui,words]);await page.click('#tnAll');await page.fill('.ta-q input','机器');
out.push(await page.evaluate(()=>{const r=document.querySelector('.ta-r[data-do=perf]'),s=r.querySelector('span'),m=r.querySelector('small'),g=document.createRange();g.selectNodeContents(s);
const right=m.getBoundingClientRect().right;return [m.textContent.slice(0,9),g.getClientRects().length,m.scrollWidth>m.clientWidth,right<=r.getBoundingClientRect().right,r.scrollWidth<=r.clientWidth]}));await page.click('#tnAll')}return out""")
        self.assertEqual(got, [["内存偏紧", 1, False, True, True], ["内存正常，电脑正忙", 1, False, True, True], ["很长很长的状态很长", 1, True, True, True]])

    def test_machine_row_is_listed_only_when_not_already_outside(self):
        """底下摆着「机器」时「全部」里不重复列，搜得到；「插件」跟设置排一起，不混在功能方块里。"""
        got = self.go("""await page.click('#tnAll');const rows=()=>page.locator('.ta-r:visible span').allTextContents();const a=await rows();await page.fill('.ta-q input','内存');const b=await rows();
await page.click('#tnAll');await page.addStyleTag({content:'#tnMon{display:none!important}'});await page.click('#tnAll');return {a,b,c:await rows(),tile:await page.locator('.ta-c[data-k=plugins]').count()}""")
        self.assertEqual(got, {"a": ["设置", "插件"], "b": ["机器状态"], "c": ["设置", "插件", "机器状态"], "tile": 0})

    def test_search_then_enter(self):
        got = self.go("""await page.click('#tnAll');await page.keyboard.type('花费');let n=await page.locator('.ta-c:visible').count();await page.keyboard.press('Enter');
return {n,went:await page.evaluate(()=>went),open:await page.locator('.tn-all.on').count()}""")
        self.assertEqual(got, {"n": 1, "went": ["/quota"], "open": 0})

    def test_back_to_the_rail_looks_like_before(self):
        look = self.BOX + """const look=()=>page.evaluate(()=>[...document.querySelectorAll('.tn,.tn>a,.tn .tn-set,.side,body')].map(e=>{let r=e.getBoundingClientRect(),c=getComputedStyle(e);return [e.className,r.left,r.top,r.width,r.height,c.display,c.backgroundColor,c.color,c.borderBottomWidth].join()}));"""
        before = self.go(look + "return {look:await look(),all:0}", dock_on=False)
        for size in (None, {"width": 932, "height": 430}, {"width": 1024, "height": 1366}):
            with self.subTest(size=size):
                if size:
                    before = self.go(look + "return {look:await look(),all:0}", viewport=size, dock_on=False)
                flip = "" if size else "await page.evaluate(()=>{let c=document.getElementById('tnRail')||Object.assign(document.body.appendChild(document.createElement('input')),{type:'checkbox',id:'tnRail'});c.style.display='none';c.checked=true;c.dispatchEvent(new Event('change',{bubbles:true}))});await page.waitForTimeout(50);"
                after = self.go(look + flip + "return {look:await look(),all:await page.locator('#tnAll:visible').count()}", viewport=size)
                self.assertEqual(after, before)


if __name__ == "__main__":
    unittest.main()
