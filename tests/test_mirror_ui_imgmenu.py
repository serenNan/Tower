"""图片右键的中文菜单：该有哪几项、点了做什么、什么时候让给系统自带的。"""
import json
import shutil
import subprocess
import unittest

from tower_app.features.web.core import mirror_ui_imgmenu as menu
from tower_app.features.web.core import mirror_ui_viewer as viewer

DOM = r"""
const on={},won={};let calls=[],timers=[];
function el(tag){const e={tagName:tag.toUpperCase(),children:[],style:{},attrs:{},offsetWidth:170,offsetHeight:110,
 setAttribute(k,v){e.attrs[k]=v},appendChild(c){c.parent=e;e.children.push(c)},remove(){if(e.parent)e.parent.children=e.parent.children.filter(x=>x!==e)},
 addEventListener(n,f){e['on'+n]=f},click(){calls.push(['click',e.tagName,e.href,e.download]);e.onclick&&e.onclick({preventDefault(){},stopPropagation(){}})},focus(){document.activeElement=e},
 contains(x){return x===e||e.children.includes(x)},set innerHTML(v){e.children=[];e.lastChild={textContent:''}}};return e}
globalThis.document={body:Object.assign(el('body'),{dataset:{csrf:'tok'}}),createElement:el,addEventListener(n,f){on[n]=f}};
globalThis.window=globalThis;globalThis.addEventListener=(n,f)=>{won[n]=f};globalThis.setTimeout=f=>{timers.push(f)};
globalThis.innerWidth=1000;globalThis.innerHeight=700;globalThis.location={href:'http://127.0.0.1:8792/s/x'};
globalThis.isSecureContext=SECURE;globalThis.ClipboardItem=function(d){this.d=d};
Object.defineProperty(globalThis,'navigator',{value:{userAgent:UA,clipboard:{write:i=>{calls.push(['copy',Object.keys(i[0].d)]);return i[0].d['image/png']}}},configurable:true});
globalThis.matchMedia=()=>({matches:MOUSE});globalThis.tnViewer={open:l=>calls.push(['view',l[0].src])};
globalThis.fetch=(u,o)=>{calls.push(['fetch',u,o&&o.body]);return Promise.resolve({ok:OK,blob:()=>Promise.resolve({type:'image/png'})})};
const box=()=>document.body.children.find(x=>x.className==='im-m'),rows=()=>box()?box().children.map(b=>b.lastChild.textContent):null;
function pic(src,where){const i={tagName:'IMG',src,currentSrc:src,alt:'图'},a={href:src.replace('thumb','full'),querySelector:()=>i};
 i.matches=()=>where==='data-view';i.closest=s=>s==='.lb'?(where==='lb'?{}:null):s==='.im-m'?null:(where==='shot'?a:null);return i}
function right(t,x=10,y=10){let stopped=false;on.contextmenu({target:t,clientX:x,clientY:y,preventDefault(){stopped=true},stopImmediatePropagation(){}});return stopped}
function key(k){let s=false;won.keydown({key:k,preventDefault(){s=true},stopImmediatePropagation(){}});return s}
const tick=()=>new Promise(r=>setImmediate(r));
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class ImageMenu(unittest.TestCase):
    def run_js(self, body, app=False, mouse=True, secure=True, ok=True):
        head = DOM.replace("SECURE", json.dumps(secure)).replace("MOUSE", json.dumps(mouse)).replace("OK,", json.dumps(ok) + ",")
        head = head.replace("UA,", json.dumps(app if isinstance(app, str) else "Mozilla TowerApp/1.0" if app else "Mozilla Chrome") + ",", 1)
        code = head + menu.JS + "\n(async()=>{let out;" + body + "\nconsole.log(JSON.stringify(out))})()"
        p = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        return json.loads(p.stdout)

    def test_items_follow_where_the_page_is_open(self):
        web = self.run_js("out=[right(pic('http://127.0.0.1:8792/s/x/img/a/0','shot')),rows()]")
        self.assertEqual(web, [True, ["放大看", "复制图片", "下载图片"]])
        on_disk = self.run_js("right(pic('http://127.0.0.1:8792/i/tmp/a.png','shot'));out=rows()", app=True)
        self.assertEqual(on_disk, ["放大看", "复制图片", "在 Finder 中显示"])
        pasted = self.run_js("right(pic('http://127.0.0.1:8792/s/x/img/a/0','shot'));out=rows()", app=True)
        self.assertEqual(pasted, ["放大看", "复制图片"])  # 没有原文件，就不给这一项
        for agent, want in (("Macintosh TowerLite/0.1", ["下载图片", "在 Finder 中显示"]), ("Windows TowerLite/0.1", ["下载图片"])):
            lite = self.run_js("right(pic('http://127.0.0.1:8792/i/tmp/a.png','shot'));out=rows()", app=agent)
            self.assertEqual(lite, ["放大看", "复制图片", *want])
        big = self.run_js("right(pic('http://127.0.0.1:8792/i/tmp/a.png','lb'));out=rows()")
        self.assertEqual(big, ["复制图片", "下载图片"])  # 已经在看大图

    def test_touch_and_plain_pictures_keep_the_system_menu(self):
        self.assertEqual(self.run_js("out=[right(pic('http://h/a.png','shot')),rows()]", mouse=False), [False, None])
        self.assertEqual(self.run_js("out=[right(pic('http://h/avatar.png','')),rows()]"), [False, None])
        self.assertEqual(self.run_js("right(pic('http://h/a.png','shot'));out=rows()", secure=False), ["放大看", "下载图片"])

    def test_holding_a_small_copy_swaps_in_the_original(self):
        """手机长按存图走系统菜单，拿的是 <img> 正载着的那张，不能把小图存走。"""
        hold = ("let off=0;globalThis.clearTimeout=()=>{off++;timers=[]};globalThis.Image=function(){setImmediate(()=>this.onload())};"
                "const i=pic('http://h/i/tmp/a.png?s=1','shot'),down=(t,k)=>on.pointerdown({target:t,pointerType:k});")
        held = self.run_js(hold + "down(i,'touch');timers.forEach(f=>f());await tick();out=i.src", mouse=False)
        self.assertEqual(held, "http://h/i/tmp/a.png")
        for body in ("down(i,'touch');on.pointercancel();", "down(i,'touch');on.pointerup();", "down(i,'mouse');"):
            self.assertEqual(self.run_js(hold + body + "timers.forEach(f=>f());await tick();out=i.src", mouse=False), "http://h/i/tmp/a.png?s=1", body)

    def test_view_and_download_use_the_full_picture_and_close(self):
        got = self.run_js("right(pic('http://h/thumb.png','shot'));box().children[0].click();const a=rows();"
                          "right(pic('http://h/thumb.png','shot'));box().children[2].click();out=[a,rows(),calls.filter(c=>c[0]==='view'||c[1]==='A')]")
        self.assertEqual(got, [None, None, [["view", "http://h/full.png"], ["click", "A", "http://h/full.png", ""]]])

    def test_copy_says_how_it_went_then_goes_away(self):
        body = "right(pic('http://h/a.png','shot'));box().children[1].click();await tick();await tick();const t=rows();timers.forEach(f=>f());out=[t[1],rows(),calls.find(c=>c[0]==='copy')]"
        self.assertEqual(self.run_js(body), ["已复制", None, ["copy", ["image/png"]]])
        self.assertEqual(self.run_js(body, ok=False)[:2], ["没复制成", None])

    def test_finder_sends_only_the_picture_address(self):
        got = self.run_js("right(pic('http://127.0.0.1:8792/i/tmp/a%20b.png?v=1','shot'));box().children[2].click();await tick();await tick();"
                          "out=[calls.find(c=>c[0]==='fetch'),rows()[2]]", app=True)
        self.assertEqual(got, [["fetch", "/open", '{"reveal_img":"/i/tmp/a%20b.png"}'], "已打开 Finder"])

    def test_keyboard_edges_and_outside_click(self):
        got = self.run_js("right(pic('http://h/a.png','shot'),990,690);const p=[box().style.left,box().style.top];key('ArrowUp');"
                          "const last=document.activeElement===box().children[2];const esc=key('Escape'),a=rows(),idle=key('Escape');"
                          "right(pic('http://h/a.png','shot'));on.pointerdown({target:{}});out=[p,last,esc,a,idle,rows()]")
        self.assertEqual(got, [["826px", "586px"], True, True, None, False, None])

    def test_live_chat_scrolling_keeps_the_menu_but_the_wheel_closes_it(self):
        got = self.run_js("right(pic('http://h/a.png','shot'));const auto=!!on.scroll,n=rows().length;on.wheel({});out=[auto,n,rows()]")
        self.assertEqual(got, [False, 3, None])

    def test_turning_to_another_picture_closes_the_menu(self):
        got = self.run_js("right(pic('http://h/a.png','lb'));const taken=key('ArrowRight');out=[taken,rows()]")
        self.assertEqual(got, [False, None])  # 键照常交给大图翻页，菜单不留着对着上一张

    def test_comes_with_the_viewer_and_listens_first(self):
        for head in (viewer.HEAD, viewer.DOC_HEAD):
            self.assertLess(head.index("window.tnImgMenu"), head.index("window.tnViewer={"))  # Esc 先收菜单，不连大图一起关

    def test_optional_self_message_quote_item_in_chat_only(self):
        got = self.run_js(
            "window.tnSelfMsgQuote=(el,pt)=>({label:'引用这条消息',run:()=>calls.push(['quote',pt.left,pt.top])});"
            "right(pic('http://h/a.png','shot'),30,40);const a=rows();box().children[3].click();const after=rows();"
            "right(pic('http://h/a.png','lb'),30,40);const big=rows();"
            "out=[a,after,big,calls.filter(c=>c[0]==='quote')]"
        )
        self.assertEqual(got, [
            ["放大看", "复制图片", "下载图片", "引用这条消息"],
            None,
            ["复制图片", "下载图片"],
            [["quote", 30, 40]],
        ])


if __name__ == "__main__":
    unittest.main()
