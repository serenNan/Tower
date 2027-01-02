"""输入框下方模型行的真实几何：和输入框同列、在输入框下、在底部状态行上、不进右栏；手机隐藏但保留圆环。

CSS 全部从 mirror_sessions_ui 导入（模型行样式在 mirror_sessions_ui.py 末尾追加），断言的是真实
headless Chrome 里量出来的矩形，不铺一份待测布局的副本。首屏四字段与 modelbar 初始化均使用真实合同；几何验证同时保留手机圆环。
"""
import html
import json
import unittest

from tests import test_mirror_nav_perf as perf
from tower_app.features.web.chat.mirror_sessions_ui import SAY, page_css
import tower_app.features.web.chat.mirror_status_line as status_line
from tower_app.features.web.core.mirror_nav import CSS as NAV_CSS
from tower_app.features.web.chat.mirror_ui_mat import MAT_CSS, MAT_JS
from tower_app.features.web.chat.mirror_ui_ring import RING_CSS, RING_JS
from tower_app.features.web.chat.mirror_tools_html import TODO_BOX, SHEETS

RING = '{"model":"Sonnet 5.5","effort":"high","model_at":1793231340,"pct":42,"used":160000,"win":400000}'
STATUS = dict(status_line.UNKNOWN, model="Sonnet 5.5", five={"pct": 5, "kind": "used"},
              seven={"pct": 75, "kind": "used"}, source="terminal")
SAY_HTML = (SAY.replace("__TOK__", "t")
               .replace("__RING__", html.escape(RING, quote=True))
               .replace("__MODEL__", status_line.render(STATUS))
               .replace("__MODEL_DATA__", html.escape(json.dumps(STATUS), quote=True))
               .replace("__MODEL_AGENT__", "Claude")
               .replace("__BGRUN__", "")
               .replace("__GIT__", "")
               .replace("__STOP_HELP__", "")
               .replace("__FORM_ATTRS__", "")
               .replace("__PLUS_ATTRS__", "")
               .replace("__SEND_ATTRS__", ""))

HEAD = '<div class="head"><b class="hl"><b class="nm">#1 测试会话</b></b></div>'
MAIN = (HEAD + TODO_BOX + '<div class="cw"><div class="chat" id="chat" data-history-rev="">'
        '<div class="b ai"><div class="in"><p>你好</p></div></div></div>'
        '<button type="button" class="latest" id="latest">↓ 最新</button></div>'
        + SAY_HTML + SHEETS)
SIDE = ('<div class="side" data-tok="t">'
        '<div id="sidelist"><a href="/s/x" class="sel"><span class="nm">#1 测试会话</span></a></div></div>')


def fixture():
    # 模型行初始内容照 mirror_chat_view 的 MODEL 字段给一份，mounts 里 RING_JS 会再刷一次
    return ('<!doctype html><html><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"></head>'
            '<style>' + page_css() + NAV_CSS + MAT_CSS + RING_CSS + '</style>'
            '<body class="tn-pad">'
            '<script>window.fetch=()=>new Promise(()=>{});</script>'
            '<header class="bar"><b class="ttl">会话</b></header>'
            '<div class="wrap">' + SIDE + '<div class="main" id="main" data-pid="p">' + MAIN + '</div></div>'
            '<aside class="mat" id="mat"><div class="mh"><b>资料</b></div>'
            '<div class="mbody mp" id="matbody">抽屉资料</div></aside>'
            + MAT_JS + RING_BOOT + '</body></html>')


# 只摆测量需要的三样：输入框、模型行、底部状态行
SETUP = '''await page.evaluate(()=>{
 ['bgrun','gitbar','act','cfm','appr','atts','saymsg','chg','subs','todo','shf','shd'].forEach(id=>{
  let e=document.getElementById(id);if(e)e.remove()});
 let f=document.getElementById('stbar');f.hidden=false;f.textContent='项目 git:(分支*) +1 -2';
 document.querySelector('.say').style.height='300px';});
await page.waitForTimeout(60);'''

# RING_JS 在主 JS 闭包里用 $ 取节点，单独注入时补同一个 $（业务整包已有，不是改行为）
RING_BOOT = ('<script>const hooks=[],mounts=[];function $(i){return document.getElementById(i)}'
             + RING_JS + ';mounts.forEach(f=>f());</script>')

SCENES = [(w, fl, fr, rail) for w in (1280, 1440, 2560) for fl in (0, 1) for fr in (0, 1) for rail in (0, 1)]


@unittest.skipUnless(perf.NODE, "需要 node")
class ModelLineLayoutTest(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def test_desktop_modelbar_column_above_footer_across_nofl_nofr_railon(self):
        got = self.run_browser('''let states=[];
for(let width of [1280,1440,2560]){await page.setViewportSize({width,height:900});
 for(let nofl of [0,1])for(let nofr of [0,1])for(let rail of [0,1]){
  await page.evaluate(([nofl,nofr,rail])=>{
   document.body.classList.toggle('nofl',!!nofl);
   document.body.classList.toggle('nofr',!!nofr);
   let r=document.getElementById('rail');
   r.hidden=!rail;r.innerHTML=rail?'<div class="mp" style="height:1200px">任务、改动、资料</div>':'';
   document.getElementById('main').classList.toggle('railon',!!rail);
  },[nofl,nofr,rail]);
  ''' + SETUP + '''
  states.push(await page.evaluate(([width,nofl,nofr,rail])=>{
   let b=document.getElementById('modelbar').getBoundingClientRect(),
       s=document.querySelector('.say').getBoundingClientRect(),
       m=document.getElementById('main').getBoundingClientRect(),
       r=document.getElementById('rail').getBoundingClientRect(),
       f=document.getElementById('stbar').getBoundingClientRect(),
       side=document.querySelector('.side');
   let sideShown=!!side&&getComputedStyle(side).display!=='none';
   let railIn=!!rail&&!nofr;
   let R=x=>Math.round(x*100)/100;
   return [width,[!!nofl,!!nofr,!!rail,sideShown],getComputedStyle(document.getElementById('modelbar')).display,
     R(b.left-s.left), R(b.width-s.width), R(s.bottom-b.top), R(b.bottom-f.top),
     b.left>=m.left-0.5, b.right<=m.right+0.5, railIn?b.right<=r.left+0.5:true,
     b.top>=0&&b.bottom<=innerHeight];},[width,nofl,nofr,rail]));
 }}
return states;''', {'width': 1280, 'height': 900}, fixture())
        bad = [s for s in got if
               s[2] != 'flex'
               or abs(s[3]) > 1                 # modelbar 左边和输入框对齐（误差 <=1px）
               or abs(s[4]) > 1                 # modelbar 宽度和输入框一致（误差 <=1px）
               or s[5] > 1                      # 输入框底 <= 模型行顶（模型行在输入框下方）
               or s[6] > 1                      # 模型行底 <= 状态行顶（模型行在状态行上方）
               or s[7] is not True or s[8] is not True or s[9] is not True or s[10] is not True]
        self.assertEqual(len(got), len(SCENES))
        self.assertEqual(bad, [], "模型行和输入框不同列、钻进栏里或和状态行错位：共 %d/%d 组不达标\n%s"
                         % (len(bad), len(got), "\n".join(map(repr, bad))))

    def test_mobile_hides_modelbar_but_keeps_context_ring(self):
        got = self.run_browser('''let states=[];for(let width of [390,320]){await page.setViewportSize({width,height:844});
 await page.waitForTimeout(80);
 states.push(await page.evaluate(width=>{
  let mb=document.getElementById('modelbar'),r=document.getElementById('ctxr');
  let s=document.querySelector('.say');
  let cs=getComputedStyle(s),b=s.getBoundingClientRect(),g=r.getBoundingClientRect();
  return [width,getComputedStyle(mb).display,r.hidden,cs.display,
    g.left>=b.left+parseFloat(cs.paddingLeft)-0.5&&g.right<=b.right-parseFloat(cs.paddingRight)+0.5
    &&g.top>=b.top-0.5&&g.bottom<=b.bottom+0.5,g.width>0&&g.height>0];},width));}
return states;''', {'width': 390, 'height': 844}, fixture())
        self.assertEqual(got, [[390, 'none', False, 'flex', True, True],
                               [320, 'none', False, 'flex', True, True]])
