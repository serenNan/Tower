"""顶栏定制自动接管：没登记过的按钮（现有插件的、以后任何插件的）都能右键隐藏、从「···」里用、放回、拖动换位。真浏览器跑。"""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
from tests import test_mirror_nav_perf as nav_perf
from tower_app.features.web.chat import mirror_sessions_ui as ui, mirror_ui_toolbar as tb
from tower_plugins.bookmarks import ui as bookmarks
from tower_plugins.chat_search import ui as search
from tower_plugins.session_recap import ui as recap
from tower_plugins.sidechat import ui as sidechat

PLUGINS = {"#bmOpenBtn": "消息书签", "#csOpenBtn": "搜索本会话", "#schOpenBtn": "旁聊", "#srOpenBtn": "近期完成"}
DOT = '<svg viewBox="0 0 24 24"><path d="M4 4h16v16H4z"/></svg>'


def plugin_buttons():
    """从四个插件真实的源码里取按钮，它们改名改结构时这里跟着变。"""
    out = []
    for mod, key in zip((bookmarks, search, sidechat, recap), PLUGINS):
        html = next(v() if callable(v) else v for n, v in vars(mod).items()
                    if "button" in n.lower() and (callable(v) or isinstance(v, str)))
        assert f'id="{key[1:]}"' in html, key
        out.append(html)
    return "".join(out)


def page(extra="", saved=None):
    store = f'localStorage.setItem("tower-tb",{json.dumps(json.dumps(saved))});' if saved else ""
    return ('<!doctype html><meta charset=utf-8><style>' + ui.CSS + '</style><div class="head hm"><div class="acts">'
            '<button class="pill ico stop" id="stop">停止</button><button class="pill ico macbtn">' + DOT + '</button>'
            '<button class="pill ico bark-btn">' + DOT + '</button>' + plugin_buttons() + extra +
            '<details class="menu"><summary class="pill ico">更多</summary><div class="pop"></div></details>'
            '<button class="pill ico foldbtn" id="fdr" title="折叠">' + DOT + '</button>'
            '<div id="cfm" role="dialog" hidden><button>确定</button></div></div></div>'
            '<script>' + store + 'var mounts=[];window.hits=[];document.addEventListener("click",e=>{const b=e.target.closest(".acts>:not(.menu)");'
            'if(b)hits.push(b.dataset.tbk)});' + tb.JS + ';mounts.forEach(f=>f())</script>')


HELP = """
const keys=()=>page.evaluate(()=>[...document.querySelectorAll('.acts>*')].filter(e=>e.offsetWidth>4&&!e.matches('.menu')).sort((a,b)=>a.getBoundingClientRect().left-b.getBoundingClientRect().left).map(e=>e.dataset.tbk||e.id));
const at=async k=>{const r=await page.evaluate(k=>{const r=[...document.querySelectorAll('.acts>*')].find(e=>e.dataset.tbk===k).getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2,r.width]},k);return r};
const right=async k=>{const [x,y]=await at(k);await page.mouse.click(x,y,{button:'right'});return page.evaluate(()=>{const c=document.querySelector('.tbctx');return c&&c.textContent})};
const pick=()=>page.locator('.tbctx button').click();
const group=()=>page.evaluate(()=>[...document.querySelectorAll('.tbg .tbp')].map(e=>[e.dataset.tbp,e.textContent,!!e.querySelector('svg')]));
const open=()=>page.evaluate(()=>{document.querySelector('.menu').open=true});
const item=k=>page.locator('.tbp').filter({hasText:k});
const drag=async(k,to)=>{const [x,y]=await at(k),[a,,w]=await at(to);await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x-12,y,{steps:2});await page.mouse.move(a-w/2+2,y,{steps:4});await page.mouse.up();await page.waitForTimeout(120)};
const saved=()=>page.evaluate(()=>JSON.parse(localStorage.getItem('tower-tb')));
"""


class ToolbarAutoTest(unittest.TestCase):
    def run_js(self, actions, markup, width=1100):
        return nav_perf.PerfDockLayoutTest.run_browser(self, HELP + actions, {"width": width, "height": 700}, markup)

    def round_trip(self, names, markup, before=""):
        """逐个：右键只出「隐藏」→ 收进「···」→ 点一下照常用 → 右键放回，位置不变。"""
        got = self.run_js(before + """const out={start:await keys()};
for(const [k,name] of Object.entries(NAMES)){const o=out[k]={};o.ctx=await right(k);await pick();o.gone=!(await keys()).includes(k);o.group=await group();o.size=(await at(k))[2];
await open();await page.evaluate(()=>{hits.length=0});await item(name).click();await page.waitForTimeout(60);o.hits=await page.evaluate(()=>hits.slice());
await open();await item(name).click({button:'right'});o.back=await page.evaluate(()=>document.querySelector('.tbctx').textContent);await pick();o.after=await keys();o.left=await group()}
return out""".replace("NAMES", json.dumps(names, ensure_ascii=False)), markup)
        for key, name in names.items():
            o = got[key]
            self.assertEqual((o["ctx"], o["gone"], o["back"]), ("隐藏", True, "放回工具栏"), key)
            self.assertIn([key, name, True], [[k, re.sub("（.*", "", t), svg] for k, t, svg in o["group"]], key)
            self.assertLessEqual(o["size"], 2, key)
            self.assertEqual(o["hits"], [key], "菜单里点一下要正好点到原按钮一次")
            self.assertEqual(o["after"], got["start"], key)
            self.assertNotIn(key, [g[0] for g in o["left"]], key)
        return got["start"]

    def test_four_plugin_buttons_hide_use_and_restore(self):
        start = self.round_trip(PLUGINS, page())
        self.assertEqual(start, ["stop", "term", *PLUGINS, "fdr"])

    def test_any_future_plugin_button_needs_no_registration(self):
        # 页面打开后才塞进来：带 data-tbk、只有类名、包在外壳里、只有名字、是链接，五种都要认
        add = """await page.evaluate(d=>{const m=document.querySelector('.acts>.menu');for(const h of [
'<button data-tbk="my-tool" class="pill ico" title="我的工具">'+d+'</button>','<button class="pill ico zz-btn" aria-label="类名按钮">'+d+'</button>',
'<span class="wrapx"><button class="pill ico" title="外壳按钮">'+d+'</button></span>','<button class="pill ico" title="只有名字">'+d+'</button>',
'<a class="pill ico" id="lnk" href="#x" title="链接按钮">'+d+'</a>'])m.insertAdjacentHTML('beforebegin',h)},DOT);await page.waitForFunction(()=>document.querySelector('#lnk').dataset.tbk,null,{timeout:5000});
""".replace("DOT", json.dumps(DOT))
        self.round_trip({"my-tool": "我的工具", ".zz-btn": "类名按钮", ".wrapx": "外壳按钮", "=只有名字": "只有名字", "#lnk": "链接按钮"}, page(), add)

    def test_drag_mixes_new_and_old_and_survives_remount(self):
        got = self.run_js("""await drag('#srOpenBtn','term');const one=await keys();await drag('#csOpenBtn','#srOpenBtn');const two=await keys();
await page.evaluate(()=>{const a=document.querySelector('.acts');a.innerHTML=a.innerHTML.replace(/ data-tbk="[^"]*"/g,'').replace(/ style="[^"]*"/g,'');mounts.forEach(f=>f())});
return [one,two,await keys(),await page.evaluate(()=>hits)]""", page())
        self.assertEqual(got[0], ["stop", "#srOpenBtn", "term", "#bmOpenBtn", "#csOpenBtn", "#schOpenBtn", "fdr"])
        self.assertEqual(got[1], ["stop", "#csOpenBtn", "#srOpenBtn", "term", "#bmOpenBtn", "#schOpenBtn", "fdr"])
        self.assertEqual(got[2], got[1], "换会话重建顶栏后顺序照旧")
        self.assertEqual(got[3], [], "拖动不能误点按钮")

    def test_old_save_kept_and_absent_buttons_not_forgotten(self):
        saved = {"v": 3, "o": ["term", "stop", "#gone"], "h": ["bark", "#gone", "#csOpenBtn"]}
        got = self.run_js("""const a=await keys(),g=await group();await right('#bmOpenBtn');await pick();return [a,g,await saved()]""", page(saved=saved))
        self.assertEqual(got[0], ["term", "stop", "#bmOpenBtn", "#schOpenBtn", "#srOpenBtn", "fdr"])
        self.assertEqual([x[0] for x in got[1]], ["bark", "#csOpenBtn"])
        self.assertEqual(got[2]["h"], ["bark", "#gone", "#csOpenBtn", "#bmOpenBtn"])
        self.assertIn("#gone", got[2]["o"])
        self.assertEqual(got[2]["v"], 3)

    def test_fixed_ones_stop_and_dialogs_stay_out(self):
        got = self.run_js("""const mk=await page.evaluate(()=>['.menu','#fdr','#cfm'].map(s=>document.querySelector('.acts>'+s).dataset.tbk||null));
return [mk,await right('stop')]""", page())
        self.assertEqual(got, [[None, None, None], None])

    def test_badge_count_and_state_class_do_not_change_identity(self):
        got = self.run_js("""await right('#bmOpenBtn');await pick();await page.evaluate(()=>{const b=document.querySelector('#bmOpenBtn'),c=b.querySelector('.bm-badge');c.hidden=false;c.textContent='7'});await page.waitForFunction(()=>/（7）/.test(document.querySelector('.tbg').textContent),null,{timeout:5000});const g=await group();
await page.evaluate(()=>{const b=document.querySelector('#schOpenBtn');b.classList.add('on');b.title='换了说明'});await page.waitForTimeout(300);return [g,await page.evaluate(()=>document.querySelector('#schOpenBtn').dataset.tbk)]""", page())
        self.assertEqual(got, [[["bark", "通知（关）", True], ["#bmOpenBtn", "消息书签（7）", True]], "#schOpenBtn"])

    def test_layout_changed_elsewhere_applies_at_once(self):
        got = self.run_js("""await page.evaluate(()=>{const v='{"v":3,"o":["#srOpenBtn","term"],"h":["#bmOpenBtn"]}';localStorage.setItem('tower-tb',v);dispatchEvent(new StorageEvent('storage',{key:'tower-tb',newValue:v}))});
return [await keys(),await group()]""", page())
        self.assertEqual(got[0][:2] + ["#bmOpenBtn" in got[0]], ["#srOpenBtn", "term", False])
        self.assertEqual([g[0] for g in got[1]], ["#bmOpenBtn"])

    def test_page_without_more_menu_never_hides(self):
        """访客分享页没有「···」：右键不出「隐藏」，存档里藏过的也照常显示，不然就找不回来了。"""
        markup = re.sub(r"<details.*?</details>", "", page(saved={"v": 3, "o": [], "h": ["bark", "#bmOpenBtn"]}), flags=re.S)
        got = self.run_js("return [await keys(),await right('#bmOpenBtn'),await right('bark')]", markup)
        self.assertEqual(got, [["stop", "term", "bark", *PLUGINS, "fdr"], None, None])

    def test_phone_layout_untouched(self):
        got = self.run_js("""return page.evaluate(()=>[...document.querySelectorAll('.acts>*')].map(e=>e.style.order+(e.classList.contains('tbh')?'h':'')).join(''))""",
                          page(saved={"v": 3, "o": [], "h": ["#bmOpenBtn"]}), 390)
        self.assertEqual(got, "")


if __name__ == "__main__":
    unittest.main()
