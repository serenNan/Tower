"""会话页那张任务清单卡片：整页脚本守卫（语法、没定义的函数）+ 用 node 跑真实脚本的行为用例
（三态渲染、清单没变不重写 DOM、隐藏/不跑不转圈、HTML 转义、数据随 d.plan 原地刷新）。"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402
import tower_plugins.live_progress.mirror_todo_tail as tail  # noqa: E402
import tower_app.features.web.chat.mirror_ui_todopanel as plan_ui  # noqa: E402
import tower_app.features.web.chat.mirror_ui_awbtn as awbtn  # noqa: E402
from tests import jsguard  # noqa: E402
from tests.test_mirror_ui_awbtn import DOM  # noqa: E402

HARNESS = r"""
/* 假 DOM（awbtn 那套 Element 树）+ 卡片脚本 + 「在等你」脚本一起跑：
   卡片把最新一轮的橙卡搬进 #tpa，按钮/收起逻辑仍是 awbtn 那份，这里验证搬动没把交互弄坏。 */
__DOM__

var E={tpw:new Element("div","tpw"),tp:new Element("div","tp"),tpa:new Element("div","tpa"),
  tps:new Element("button","tps"),tpl:new Element("div","tpl"),tpb:new Element("div","tpb")};
E.tpa.hidden=true;E.tpw.hidden=true;E.tpb.hidden=true;
function resetC(){c=new Element();E.tpa.children=[]}
/* 汇总行里那截文字：脚本按 .tx 找它，重画时只改这段 */
E.tps.appendChild(new Element("span","tx"));
var _SS={};var sessionStorage={getItem:function(k){return k in _SS?_SS[k]:null},setItem:function(k,v){_SS[k]=String(v)},removeItem:function(k){delete _SS[k]}};
document.getElementById=function(id){return E[id]||null};
resetC();
function $(id){return E[id]||null}
/* gap/down 可调：贴底的用例要看得见补滚了几次 */
var GAP=0,DOWN=0;
function gap(){return GAP}
function down(){DOWN++}
var W=0;  /* 清单 DOM 写了几次 */
/* 假布局：卡片高 = 内容字符数 /60。要验「变高补贴底」，得让高度真的变 */
var CH=0;  /* 变高用的字数 */
E.tpw.getBoundingClientRect=function(){return {height:20+Math.round((E.tpl.textContent.length+E.tpb.textContent.length+CH)/60)}};
Object.defineProperty(E.tpl,"innerHTML",{get:function(){return this.textContent},
  set:function(v){W++;this.textContent=v}});
var FS=require("fs");
eval(FS.readFileSync(process.env.AW_JS,"utf8"));
eval(FS.readFileSync(process.env.PLAN_JS,"utf8"));
mounts.forEach(function(f){f()});
function fire(){hooks.forEach(function(f){f(box)})}
function show(p){box={plan:p};fire();return {card:E.tpl.innerHTML,cardHidden:E.tp.hidden,wrapHidden:E.tpw.hidden,
  cardCls:E.tp.className,awCards:E.tpa.children.length,rowHidden:E.tpl.hidden,sum:E.tps.hidden?"":E.tps.querySelector(".tx").textContent,
  sumHidden:E.tps.hidden,sumOpen:E.tps.classList.contains("open"),
  brief:E.tpb.innerHTML,briefHidden:E.tpb.hidden}}
var TODO={items:[{status:"in_progress",text:"报第 1 个",activeForm:"正在报第 1 个"},
  {status:"pending",text:"报第 2 个",activeForm:""}],done:0,total:2,cur:"正在报第 1 个"};
function running(extra){return Object.assign({todo:TODO,act:{k:"正在执行命令",v:"ls"},dur:null,tokens:null,
  since:Math.floor(Date.now()/1000)-10},extra||{})}
var out={};
show(running());W=0;
/* 清单没变就不重写 DOM：只换动作文字、连发同一份清单都不该再写一次 */
show(running({act:{k:"正在读文件",v:"a.py"}}));
var wAct=W;show(running());
var wSame=W;
show(running({todo:{items:[{status:"completed",text:"报第 1 个"}],done:1,total:1,cur:""}}));
out.rewrite={same:wSame,otherAct:wAct,newList:W};
/* 四种组合：待办+在等你 / 只有在等你 / 只有待办 / 都没有 */
out.running=show(running());
out.done=show({todo:{items:[{status:"completed",text:"报第 1 个",activeForm:""}],done:1,total:1,cur:""},
  act:null,dur:71,tokens:289,since:null});
out.nolist=show({todo:null,act:{k:"思考中…",v:""},dur:null,tokens:null,since:Math.floor(Date.now()/1000)});
out.paused=show({todo:{items:[{status:"in_progress",text:"审 diff",activeForm:"等你说继续"}],done:0,total:1,cur:""},
  act:null,dur:null,tokens:null,since:null});
out.empty=show({todo:null,act:null,dur:null,tokens:null,since:null});
out.escaping=show({todo:{items:[{status:"pending",text:"<img src=x onerror=1>",activeForm:""}],done:0,total:1,cur:""},
  act:null,dur:null,tokens:null,since:null});
/* 两轮回复各一张橙卡：只有最新一轮那张搬进卡片，旧的留在原处 */
var old1=bubble("m1",["1. 旧的做不做"]),new1=bubble("m2",["1. 新的做不做"]);
fire();
out.aw={moved:E.tpa.children.length,inCardClass:E.tpa.children.map(function(x){return x.className}).join(","),
  newLeft:new1.querySelectorAll(".aw").length,oldLeft:old1.querySelectorAll(".aw").length,
  meta:JSON.stringify([!!E.tpa.children[0]&&!!E.tpa.children[0].tpHome===false,!!E.tpa.children[0].tpHome])};
/* 搬进卡片后按钮照旧：awRefresh 认得出这些卡，点一下进待发列表 */
awRefresh();
var btns=E.tpa.querySelectorAll("button").filter(function(x){return !x.classList.contains("awfold")&&!(x.parentNode&&x.parentNode.classList.contains("aw-drop"))});
out.buttons={n:btns.length,labels:btns.map(function(x){return (x.dataset.k||"")+x.textContent})};
if(btns.length)btns[0].onclick({preventDefault:function(){}});
out.picked=PD.map(function(x){return x.n+":"+x.reply});
/* 来新的一轮：旧卡还回原位，新卡搬进来，不重复 */
var newer=bubble("m3",["1. 再新一点做不做"]);
fire();
out.next={moved:E.tpa.children.length,newLeft:newer.querySelectorAll(".aw").length,
  oldLeft:old1.querySelectorAll(".aw").length,backHome:new1.querySelectorAll(".aw").length===1};
/* 最新一轮气泡被整体替换（旧节点断了）：卡片里那张丢掉，不留死引用；清单还在就不藏卡片 */
newer.remove();
fire();
out.gone={moved:E.tpa.children.length,owner:E.tpa.children[0].tpHome.dataset.id,
  cardHidden:E.tp.hidden,wrapHidden:E.tpw.hidden};
/* 只有「在等你」没有清单，和两节都在：卡片形态不同（tpa-only / both） */
bubble("m9",["1. 只有这一件做不做"]);
out.awonly=show({todo:null,act:null,dur:null,tokens:null,since:null});
out.both=show(running());
out.home=E.tpw.parentNode===c;  /* 挂在 #chat 里；顺序靠 CSS order:99，后加的回复排它前面 */
/* 清单默认收成一行：文案「待办 0/2 · 正在：正在报第 1 个」，点整行才露全部，再点收起 */
resetC();W=0;
var fold=show(running());
out.folded=fold;
E.tps.onclick({preventDefault:function(){}});
out.opened=show(running());
out.openedWrites=W;
E.tps.onclick({preventDefault:function(){}});
out.recollapsed=show(running());
/* 重画保持当前展开状态：展开着来一次同样的 plan，别又收回去 */
E.tps.onclick({preventDefault:function(){}});
out.keptOpen=show(running({act:{k:"正在读文件",v:"a.py"}}));
E.tps.onclick({preventDefault:function(){}});
/* 没有 in_progress 就只有「待办 3/3」，不写「正在：」 */
out.finishedSum=show({todo:{items:[{status:"completed",text:"a"},{status:"completed",text:"b"},{status:"completed",text:"c"}],done:3,total:3,cur:""},
  act:null,dur:null,tokens:null,since:null});
out.curEscaped=show({todo:{items:[{status:"in_progress",text:"x",activeForm:"<b>改样式</b>&"}],done:0,total:1,cur:"<b>改样式</b>&"},
  act:{k:"跑",v:""},dur:null,tokens:null,since:null});
/* 在等你默认只露前 2 件：3 件以上才出「还有 N 件 ›」，点开全显、再点收起；藏起来的件按钮照旧生效 */
resetC();
bubble("m20",["1. 甲做不做","2. 乙做不做","3. 丙做不做","4. 丁做不做"]);
fire();
var card=E.tpa.children[0],more=function(){return card.querySelector(".tpaw-more")};
out.awfold={cls:card.className,more:more()?more().textContent:null,rows:awItems(card).length,
  open:card.classList.contains("tpawopen")};
awRefresh();
var hiddenBtns=card.querySelectorAll("button").filter(function(x){return !x.classList.contains("awfold")&&!x.classList.contains("tpaw-more")});
out.awfold.buttons=hiddenBtns.length;
if(more())more().onclick({preventDefault:function(){}});
out.awfold.opened={cls:card.className,more:more().textContent,open:card.classList.contains("tpawopen")};
/* 展开着来一次重画也不收回 */
fire();
out.awfold.kept=card.classList.contains("tpawopen");
if(more())more().onclick({preventDefault:function(){}});
out.awfold.closed={open:card.classList.contains("tpawopen"),more:more().textContent};
/* 只有 2 件（或更少）不出那行 */
resetC();
bubble("m21",["1. 甲做不做","2. 乙做不做"]);
fire();
out.awfold.small={more:!!E.tpa.children[0].querySelector(".tpaw-more"),cls:E.tpa.children[0].className};
resetC();
SUF="";
bubble("choices",["1. 你拍 搜索：查/跳过","2. 你拍 风格：改/保留","3. 你拍 字号：大/小"]);
show({todo:null});
var answer=bubble("answer",null,"b me");
answer.dataset.sendText="〔等你〕第1条「你拍 搜索」：查";
fire();
out.partial=[E.tpa.querySelectorAll('.aw-answered').length,!!E.tpa.querySelector('.tpaw-more'),E.tpw.hidden];
answer.dataset.sendText+="\n〔等你〕第2条「你拍 风格」：改\n〔等你〕第3条「你拍 字号」：大";
fire();out.answered=E.tpw.hidden;
answer.remove();fire();out.restored=[E.tpw.hidden,!!E.tpa.querySelector('.tpaw-more')];
SUF="做不做";
/* 多条并行（每人一条 owner）：方案 A 的多数文案、方案 B 的 3 行上限 */
resetC();
out.multi=show({todo:{items:[{status:"in_progress",text:"甲",activeForm:"甲",owner:"todo-card"},
  {status:"in_progress",text:"乙",activeForm:"乙",owner:"todo-fix"},
  {status:"in_progress",text:"丙",activeForm:"丙"},{status:"in_progress",text:"丁",activeForm:"丁"},
  {status:"in_progress",text:"戊",activeForm:"戊"}],done:0,total:5,cur:""},owners:{}});
/* 转不转圈只看 owner：主会话在跑但两个 owner 都空闲/做完 → 都不转；主会话停了但 owner 在跑 → 照样转 */
var OWNERS={"todo-card":{name:"todo-card",agent:"pi",pane:"w3J:pRP",run:true},
  "todo-fix":{name:"todo-fix",agent:"pi",pane:"w3J:pRA",run:false}};
function owned(act,todo0){return {todo:todo0||{items:[{status:"in_progress",text:"甲",activeForm:"甲",owner:"todo-card"},
  {status:"in_progress",text:"乙",activeForm:"乙",owner:"todo-fix"}],done:0,total:2,cur:"甲"},
  owners:OWNERS,act:act,dur:null,tokens:null,since:null}}
resetC();
out.ownerMix=show(owned({k:"正在执行命令",v:"ls"}));  /* 主会话在跑：甲转、乙不转 */
resetC();
OWNERS["todo-card"].run=false;
out.ownerAllIdle=show(owned({k:"正在执行命令",v:"ls"}));  /* 主会话还在跑，两个 owner 都空闲 → 都不转 */
resetC();
OWNERS["todo-card"].run=true;
out.ownerBeatsMain=show({todo:{items:[{status:"in_progress",text:"甲",activeForm:"甲",owner:"todo-card"},
  {status:"in_progress",text:"丙",activeForm:"丙"}],done:0,total:2,cur:"甲"},
  owners:OWNERS,act:null,dur:null,tokens:null,since:null});  /* 主会话停了：甲（owner 在跑）照转，丙（无 owner）跟主会话不转 */
resetC();
out.ownerMissing=show({todo:{items:[{status:"in_progress",text:"丙",activeForm:"丙",owner:"nobody"}],done:0,total:1,cur:"丙"},
  owners:OWNERS,act:{k:"跑",v:""},dur:null,tokens:null,since:null});  /* 找不到这个人：不转 */
/* 卡片撑开后不贴底：贴底的得补一次，上翻看历史的不许被拽回去 */
resetC();GAP=0;DOWN=0;
E.tpw.hidden=true;
var noAw={todo:{items:[{status:"in_progress",text:"甲",activeForm:"甲"}],done:0,total:1,cur:"甲"},
  act:{k:"跑",v:""},dur:null,tokens:null,since:null};
show(noAw);
out.stick={firstShow:DOWN};  /* 卡片首显（之前是 hidden）→ 补一次 */
DOWN=0;show(noAw);
out.stick.sameH=DOWN;  /* 贴底但高矮没变 → 不折腾 */
DOWN=0;CH=600;show({todo:{items:[{status:"in_progress",text:"甲",activeForm:"甲".repeat(400)}],
done:0,total:1,cur:"甲"},act:{k:"跑",v:""},dur:null,tokens:null,since:null});
out.stick.grew=DOWN;  /* 贴底且变高 → 补一次 */
DOWN=0;GAP=300;show({todo:{items:[{status:"in_progress",text:"乙",activeForm:"乙"}],done:0,total:1,cur:"乙"},
  act:{k:"跑",v:""},dur:null,tokens:null,since:null});
out.stick.scrolledUp=DOWN;  /* 上翻时变高：一次也不拽 */
GAP=0;DOWN=0;
resetC();
E.goalbox=new Element("template");
out.taskPanelOnly=show(running());
bubble("m10",["1. 是否部署预览版"]);
out.taskPanelAwaiting=show(running());
console.log(JSON.stringify(out));
"""


def node(script, js, env_extra=None):
    """把假 DOM、awbtn 脚本、卡片脚本各写成文件，再跑 harness（避免多层转义）。"""
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d, "h.js")
        p.write_text(script.replace("__DOM__", DOM), encoding="utf-8")
        files = {}
        for key, body in (("AW_JS", awbtn.AWBTN_JS), ("PLAN_JS", js)):
            q = Path(d, key.lower() + ".js")
            q.write_text(body, encoding="utf-8")
            files[key] = str(q)
        env = dict(os.environ, **files, **(env_extra or {}))
        return subprocess.run(["node", str(p)], capture_output=True, text=True, timeout=60, env=env)


class TestPageGuards(unittest.TestCase):

    def test_no_undefined_bare_calls(self):
        """卡片脚本只准用页面闭包里已有的名字（$ / c / gap / down / hooks / mounts / tnCopy）。"""
        missing = set(jsguard.undefined_calls(ui.JS)) - PAGE_NAMES
        self.assertEqual(missing, set())

    def test_css_uses_only_existing_vars(self):
        import re
        tokens = set(re.findall(r"--[a-z0-9-]+", __import__("tower_app.features.web.core.ui_theme", fromlist=["TOKENS"]).TOKENS))
        used = set(re.findall(r"var\((--[a-z0-9-]+)", plan_ui.CSS))
        # --tp-w/--tp-fs 是卡片自个儿的宽度和字号（默认 100% / 16px，调宽工具仍可覆盖），不是配色。
        self.assertLessEqual(used, tokens | {"--fz", "--ui", "--tp-w", "--tp-fs"})

    def test_card_is_compact_and_quiet(self):
        """照 Claude 桌面端：紧凑列表（字号约 13px、行高 26px、行间不加间距）、14px 图标、
        细边框淡圆角、无标题；完成项变灰，进行中/未开始正常色且都不加粗。"""
        card = css_rule(r"\.tp\b")
        self.assertIn("border-radius:12px", card)
        self.assertIn("padding:12px 16px", card)
        self.assertNotIn("box-shadow", card)  # 卡片不再抬升，跟正文同层
        row = css_rule(r"\.tp \.ri\b")
        self.assertIn("font-size:var(--tp-fs)", row)
        # 默认跟对话中栏同宽、字号跟正文一样大（16px）；两个变量留着，调宽工具仍能覆盖
        box = plan_ui.CSS.split(".tpw{--tp-w")[1].split("}")[0]
        self.assertIn("100%", box)
        self.assertIn("--tp-fs:16px", box)
        self.assertIn("min-height:26px", row)  # 一行 26px；窄屏文字换行就往下长，不叠在一起
        self.assertNotIn("padding", row)  # 行间几乎没有额外间距
        self.assertIn("width:14px;height:14px", css_rule(r"\.tp \.ri \.mk\b"))
        self.assertIn("border-style:dashed", css_rule(r"\.tp \.ri\.pending \.mk"))
        self.assertIn("color:var(--faint)", css_rule(r"\.tp \.ri\.completed\b"))
        self.assertIn("background:var(--faint)", css_rule(r"\.tp \.ri\.completed \.mk"))
        self.assertIn("animation:tp-spin", css_rule(r"\.tp \.ri\.in_progress \.mk"))
        for sel in (r"\.tp \.ri\.in_progress\{", r"\.tp \.ri\.pending\{"):
            self.assertNotIn("font-weight", css_rule(sel))  # 都不加粗

    def test_card_has_no_action_line_of_its_own(self):
        """卡片下面不再挂动作行：在跑的动作在输入框上方 #act，收尾的「用时 · 完成」每条回复下面已有，不重复。"""
        css = re.sub(r"\s+", "", plan_ui.CSS)
        self.assertNotIn(".tpf", css)
        self.assertNotIn("tpf", plan_ui.JS)
        self.assertNotIn('id="tpf"', plan_ui.box(None))
        self.assertNotIn("TP.tokens", plan_ui.JS)  # token 前端不渲染（后端字段留着）
        self.assertNotIn("tpTail", plan_ui.JS)
        self.assertNotIn("tpTick", plan_ui.JS)  # 没有秒数要在前端跑计时器
        self.assertNotIn("setInterval", plan_ui.JS)
        self.assertNotIn("#act{display:none}", css)  # #act 任何宽度都不藏

    def test_card_keeps_middle_column_width_any_screen(self):
        """卡片永远在对话流里、跟中栏同宽：不 absolute 贴右栏、不动对话列宽度、不加容器查询。"""
        rule = css_rule(r"\.chat>\.tpw\b")
        self.assertIn("order:99", rule)  # 永远排在最后一块
        self.assertIn("align-self:stretch", rule)  # 拉伸到中栏宽
        self.assertNotIn(".cw.rw", plan_ui.CSS)  # 不再挪右栏
        self.assertNotIn(".cw>.tpw", plan_ui.CSS)
        css = re.sub(r"\s+", "", ui.CSS)
        self.assertIn(".cw{flex:1;min-height:0;position:relative;display:flex;flex-direction:column}", css)
        self.assertNotIn("@container", plan_ui.CSS)  # 卡片脚本不加容器查询

    def test_card_does_not_leave_dead_gap_above_action_row(self):
        """卡片下沿到 #act 的距离＝普通段间距：底部浮着的胶囊只在窄屏占位置，宽屏（.cw.lw，胶囊不显示）不留那条带。"""
        css = re.sub(r"\s+", "", plan_ui.CSS)
        self.assertIn(".chat:has(>.tpw:not([hidden])){padding-bottom:52px}", css)  # 窄屏给胶囊让位
        self.assertIn(".cw.lw>.chat:has(>.tpw:not([hidden])){padding-bottom:14px}", css)  # 宽屏只剩普通间距
        self.assertNotIn("#act{display:none}", css)  # 任何宽度都不藏动作行

    def test_reduced_motion_spinner_is_plain_accent_ring(self):
        """系统要求少动效时也不留半个圈：强调色实线圆，表示在跑但不动。"""
        block = plan_ui.CSS[plan_ui.CSS.index("prefers-reduced-motion"):]
        self.assertIn("border-color:var(--acc)", block)
        self.assertIn("animation:none", block)
        self.assertNotIn("transparent", block.split("}")[0])

    def test_page_hidden_still_pauses(self):
        """页面隐藏时照旧暂停动画（不影响观感，靠 .pause）。"""
        self.assertIn('b.classList.toggle("pause",!run||document.hidden)', plan_ui.JS)


PAGE_NAMES = {"$", "c", "gap", "down", "hooks", "mounts", "tnCopy"}


def css_rule(pattern):
    """取 CSS 里匹配 pattern 的选择器后面那段声明（只给断言用）。"""
    import re
    m = re.search(pattern + r"\s*\{([^}]*)\}", plan_ui.CSS)
    return m.group(1) if m else ""


class TestPanelBehavior(unittest.TestCase):
    """用 node 跑真实脚本：三态、原地刷新、不重复写 DOM、无清单不出卡片、转义。"""

    @classmethod
    def setUpClass(cls):
        run = node(HARNESS, plan_ui.JS)
        if run.returncode != 0:
            raise AssertionError(run.stderr[-1200:])
        cls.data = json.loads(run.stdout)

    def test_running_card_shows_active_form_and_spinner(self):
        card = self.data["running"]
        self.assertFalse(card["cardHidden"])
        self.assertIn("in_progress", card["card"])
        self.assertIn("正在报第 1 个", card["card"])
        self.assertIn("pending", card["card"])

    def test_finished_card_has_no_time_or_token_line(self):
        """本轮收尾后卡片下面也不出「用时 · tokens」：那行跟每条回复下面的「用时 X 秒 · HH:MM 完成」重复。"""
        done = self.data["done"]
        self.assertIn("completed", done["card"])
        self.assertNotIn("run", done["cardCls"])  # 收尾后停转圈

    def test_no_list_shows_nothing_at_all(self):
        """没清单：卡片整块不出（动作在上方 #act），轮末也不留一行空的。"""
        d = self.data["nolist"]
        self.assertTrue(d["cardHidden"])
        self.assertTrue(d["wrapHidden"])

    def test_absolutely_nothing_is_hidden(self):
        self.assertTrue(self.data["empty"]["wrapHidden"])

    def test_card_showing_up_sticks_to_bottom(self):
        """卡片撑开（首显 / 变高）后补一次贴底，不然「在等你」的按钮被顶到可视区外；高矮没变不折腾。"""
        s = self.data["stick"]
        self.assertEqual(s["firstShow"], 1, s)
        self.assertEqual(s["sameH"], 0, s)
        self.assertEqual(s["grew"], 1, s)

    def test_scrolled_up_reader_is_never_yanked_down(self):
        """上翻看历史（不贴底）时卡片变高也不拽回底部。"""
        self.assertEqual(self.data["stick"]["scrolledUp"], 0)

    def test_dom_rewritten_only_when_list_changes(self):
        r = self.data["rewrite"]
        self.assertEqual(r["otherAct"], r["same"])  # 只有动作文字变：不碰卡片 DOM
        self.assertEqual(r["newList"], r["same"] + 1)  # 清单变了才写一次

    def test_card_sits_at_end_of_chat_flow(self):
        """任何宽度都挂在 #chat 最后一块，跟着对话一起滚、一起清空，不另开右栏。"""
        self.assertTrue(self.data["home"])

    def test_html_is_escaped(self):
        self.assertIn("&lt;img", self.data["escaping"]["card"])
        self.assertNotIn("<img", self.data["escaping"]["card"])

    def test_stopped_list_puts_card_in_pause(self):
        """停下时卡片挂 pause：CSS 据此把进行中的半个圈换成实线暗色圆。"""
        d = self.data["paused"]
        self.assertIn("pause", d["cardCls"])
        self.assertIn("in_progress", d["card"])

    def test_latest_awaiting_moves_into_card(self):
        """最新一轮的「在等你」搬进卡片顶部（不再在回复下面单独一张），旧轮次那张留在原处不动。"""
        a = self.data["aw"]
        self.assertEqual(a["moved"], 1)
        self.assertEqual(a["inCardClass"], "aw")
        self.assertEqual(a["newLeft"], 0)  # 最新一轮原位没有第二张，不重复
        self.assertEqual(a["oldLeft"], 1)  # 旧轮次照旧
        self.assertIn("true", a["meta"])  # 记着原位（tpHome），换轮次能还回去

    def test_awaiting_buttons_keep_working_inside_card(self):
        """搬进卡片后按钮仍是原来那套：选项/回复… 都在，点一下照旧进待发列表。"""
        b = self.data["buttons"]
        self.assertEqual(b["labels"], ["做", "不做", "回复…"])
        self.assertEqual(self.data["picked"], ["1:做"])

    def test_moved_answers_update_panel_and_overflow(self):
        self.assertEqual(self.data['partial'], [1, False, False])
        self.assertTrue(self.data['answered'])
        self.assertEqual(self.data['restored'], [False, True])

    def test_new_round_replaces_only_the_new_card(self):
        """又一轮回复来了：上一轮那张还回原位，最新那张搬进来，卡片里始终只有一张。"""
        n = self.data["next"]
        self.assertEqual(n["moved"], 1)
        self.assertEqual(n["newLeft"], 0)
        self.assertEqual(n["oldLeft"], 1)
        self.assertTrue(n["backHome"])

    def test_detached_bubble_does_not_leave_dead_card(self):
        """最新回复被整体替换（旧气泡断开）：卡片里那张直接丢掉，换成现役最新一轮的那张，清单还在就照样出卡片。"""
        g = self.data["gone"]
        self.assertEqual(g["moved"], 1)
        self.assertEqual(g["owner"], "m2")  # 断开那张不留死引用，卡片里是最新那一轮
        self.assertFalse(g["cardHidden"])
        self.assertFalse(g["wrapHidden"])

    def test_folded_to_title_plus_doing_rows(self):
        """收起是「待办 0/2」一行标题 + 一条在做的行，点一下才露全部。"""
        f, o = self.data["folded"], self.data["opened"]
        self.assertFalse(f["sumHidden"])
        self.assertEqual(f["sum"], "待办 0/2")
        self.assertTrue(f["rowHidden"])  # 收起时整份清单不显示
        self.assertFalse(f["briefHidden"])  # 在做的单独一行
        self.assertIn("正在报第 1 个", f["brief"])
        self.assertNotIn("报第 2 个", f["brief"])  # 没在做的项不露
        self.assertFalse(f["sumOpen"])
        self.assertFalse(o["rowHidden"])  # 点开后露全部清单
        self.assertTrue(o["rowHidden"] is False and o["briefHidden"])
        self.assertTrue(o["sumOpen"])
        self.assertIn("in_progress", o["card"])
        self.assertIn("pending", o["card"])

    def test_caps_doing_rows_at_three(self):
        """在做的超过 3 条：露 3 行，折一句「还有 N 个在做」。"""
        d = self.data["multi"]
        self.assertEqual(d["sum"], "待办 0/5")
        self.assertEqual(d["brief"].count('class="ri'), 3)
        self.assertIn("还有 2 个在做", d["brief"])

    def test_without_doing_shows_title_only(self):
        """没有在做的项：只有标题行，不留在做的空壳。"""
        d = self.data["finishedSum"]
        self.assertEqual(d["sum"], "待办 3/3")
        self.assertTrue(d["briefHidden"])

    def test_list_folds_back_and_remembers_state_across_repaint(self):
        """再点收起；展开着来一次重画（长轮询）不把它收回去，内容没变不重写清单。"""
        self.assertTrue(self.data["recollapsed"]["rowHidden"])
        self.assertFalse(self.data["recollapsed"]["sumOpen"])
        self.assertTrue(self.data["keptOpen"]["sumOpen"])
        self.assertFalse(self.data["keptOpen"]["rowHidden"])
        self.assertEqual(self.data["openedWrites"], self.data["rewrite"]["same"])  # 展开/收起不重写清单 DOM

    def test_owner_ring_follows_owner_not_main(self):
        """主会话在跑：owner 在跑的那项转圈，owner 空闲/做完的那项不转。"""
        card = self.data["ownerMix"]
        self.assertIn("ow-run", card["card"])
        self.assertIn("ow-idle", card["card"])

    def test_main_running_but_owners_idle_keeps_rings_still(self):
        """主会话还在跑、两个 owner 都空闲/做完：两项都不转（这也正是手机上看到的那个 bug）。"""
        card = self.data["ownerAllIdle"]
        self.assertNotIn("ow-run", card["card"])
        self.assertEqual(card["card"].count("ow-idle"), 2)
        self.assertNotIn("pause", card["cardCls"])  # 主会话还在跑，卡片本身不是暂停态

    def test_owner_running_spins_even_when_main_is_idle(self):
        """主会话停了但 owner 在跑：那一项照转；不带 owner 的项才跟主会话停。"""
        card = self.data["ownerBeatsMain"]
        self.assertIn("pause", card["cardCls"])  # 主会话停着
        self.assertIn('class="ri in_progress ow-run"', card["card"])  # 带 owner 且在跑：转
        self.assertIn('class="ri in_progress"><span class="mk"></span><span class="tx">丙', card["card"])  # 无 owner：不挂 ow-，跟主会话
        self.assertNotIn("ow-idle", card["card"])

    def test_missing_owner_never_spins(self):
        """owner 名找不到这个人：灰标签、不转圈。"""
        card = self.data["ownerMissing"]
        self.assertIn("ow-none", card["card"])
        self.assertNotIn("ow-run", card["card"])

    def test_owner_name_shown_on_narrow_screen(self):
        """窄屏也显示 owner 名字，长名字靠 max-width + 省略号截断，不整段藏起来。"""
        on = css_rule(r"\.tp \.ri \.ow \.on")
        self.assertIn("text-overflow:ellipsis", on)
        narrow = plan_ui.CSS[plan_ui.CSS.index("@media (max-width:820px)"):]
        self.assertIn(".ow .on{max-width:8ch}", narrow)  # 窄屏截到 8 个字宽，不是藏起来
        self.assertNotIn("display:none", narrow.split("}")[0])

    def test_folded_line_has_no_cur_when_nothing_running(self):
        """没有进行中的项：只写「待办 3/3」，不拼在做的文案。"""
        d = self.data["finishedSum"]
        self.assertEqual(d["sum"], "待办 3/3")
        self.assertNotIn("正在", d["sum"])

    def test_folded_line_carries_raw_text_and_is_never_html(self):
        """汇总行走 textContent（不是 innerHTML），文字原样；服务端首屏那份走 html.escape，注入不了标签。"""
        self.assertEqual(self.data["curEscaped"]["sum"], "待办 0/1")
        self.assertNotIn("innerHTML", plan_ui.JS.split("function tpSum")[0].split("function tpRun")[-1])  # 汇总行不拼 HTML
        box = plan_ui.box({"todo": {"items": [{"status": "in_progress", "text": "x", "activeForm": "<b>&"}],
                                    "done": 0, "total": 1, "cur": "<b>改样式</b>&"}})
        self.assertIn("&lt;b&gt;&amp;", box)  # 行文字走 html.escape
        self.assertNotIn("<b>", box)

    def test_awaiting_folds_to_two_items_with_more_row(self):
        """在等你默认只露前 2 件，多的折成一行「还有 N 件 ›」；点开全显、再点收起，重画不丢。"""
        f, o = self.data["awfold"], self.data["awfold"]["opened"]
        self.assertIn("tpawfold", f["cls"])
        self.assertEqual(f["more"], "还有 2 件 ›")  # 4 件露 2 件
        self.assertEqual(f["rows"], 4)  # 行本身都在，只是 CSS 挡着显示
        self.assertFalse(f["open"])
        self.assertTrue(o["open"])
        self.assertEqual(o["more"], "收起 ›")
        self.assertTrue(self.data["awfold"]["kept"])  # 重画保持展开
        self.assertFalse(self.data["awfold"]["closed"]["open"])
        self.assertEqual(self.data["awfold"]["closed"]["more"], "还有 2 件 ›")
        self.assertGreaterEqual(f["buttons"], 8)  # 4 条 × 选项/回复… 仍在，藏起来的件按钮照旧生效

    def test_fold_hide_beats_row_display_important(self):
        """折叠靠 CSS 挡显示，但每行本身带 `.awbtn-row{display:block!important}`（窄屏/桌上都要），
        不带 !important 的话藏不住第三件起——这里钉住那条规则。"""
        self.assertIn(".tpawfold:not(.tpawopen) .tpaw-hide{display:none!important}", plan_ui.CSS)

    def test_awaiting_with_two_items_has_no_more_row(self):
        d = self.data["awfold"]["small"]
        self.assertFalse(d["more"])
        self.assertNotIn("tpawfold", d["cls"])

    def test_awaiting_only_shows_awaiting_section(self):
        """只有「在等你」没有清单：卡片照样出，只出那一节，不画清单框也不留空行。"""
        a = self.data["awonly"]
        self.assertFalse(a["wrapHidden"])
        self.assertEqual(a["card"], "")
        self.assertIn("tpa-only", a["cardCls"])
        self.assertEqual(a["awCards"], 1)

    def test_full_tower_places_checklist_only_in_task_panel(self):
        self.assertTrue(self.data["taskPanelOnly"]["wrapHidden"])
        both = self.data["taskPanelAwaiting"]
        self.assertEqual(both["awCards"], 1)
        self.assertFalse(both["wrapHidden"])
        self.assertTrue(both["sumHidden"] and both["briefHidden"] and both["rowHidden"])

    def test_both_sections_mark_card_as_both(self):
        """两节都在：卡片挂 both，CSS 据此压平橙卡外框、加一条分隔线。"""
        self.assertIn("both", self.data["both"]["cardCls"])


class TestTodoPanelData(unittest.TestCase):
    """镜像页那张卡片的数据来源：清单文件优先、无清单不出卡片、三态、转义。"""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patcher = patch.dict(os.environ, {"TOWER_TODOS_DIR": self.dir.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, todos, updated=1000, sid="sid1"):
        Path(self.dir.name, f"{sid}.json").write_text(
            json.dumps({"session": sid, "updated": updated, "todos": todos}, ensure_ascii=False), encoding="utf-8")

    def test_file_used_when_newer_than_transcript(self):
        self.write([{"content": "读代码", "status": "completed"}, {"content": "改样式", "status": "in_progress"}], 500)
        replayed = {"items": [{"content": "旧清单", "status": "pending", "activeForm": ""}], "partial": False}
        plan = tail.card("sid1", replayed, turn={"replay_at": 100, "dur": 71, "tokens": 289, "since": 0})
        self.assertEqual([i["text"] for i in plan["todo"]["items"]], ["读代码", "改样式"])
        self.assertEqual((plan["todo"]["done"], plan["todo"]["total"]), (1, 2))
        self.assertEqual(plan["todo"]["cur"], "改样式")
        self.assertEqual((plan["dur"], plan["tokens"]), (71, 289))

    def test_transcript_used_when_file_older(self):
        self.write([{"content": "文件里的", "status": "pending"}], 100)
        replayed = {"items": [{"content": "transcript 里的", "status": "pending", "activeForm": ""}], "partial": True}
        plan = tail.card("sid1", replayed, turn={"replay_at": 200})
        self.assertEqual([i["text"] for i in plan["todo"]["items"]], ["transcript 里的"])
        self.assertTrue(plan["todo"]["partial"])

    def test_transcript_used_when_no_file(self):
        plan = tail.card("nosuch", {"items": [{"content": "只有回放", "status": "pending", "activeForm": ""}]})
        self.assertEqual(plan["todo"]["items"][0]["text"], "只有回放")

    def write_transcript(self, rows):
        path = Path(self.dir.name) / "t.jsonl"
        path.write_text("\n".join(json.dumps(o, ensure_ascii=False) for o in rows) + "\n", encoding="utf-8")
        return path

    def test_turn_reads_duration_tokens_and_replay_time(self):
        path = self.write_transcript([
            {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": "做"}},
            {"type": "assistant", "timestamp": "2026-01-01T00:00:30Z",
             "message": {"usage": {"input_tokens": 200, "output_tokens": 89}}},
            {"type": "system", "subtype": "turn_duration", "timestamp": "2026-01-01T00:01:11Z", "durationMs": 71100},
        ])
        got = tail.turn(path)
        self.assertEqual((got["dur"], got["tokens"]), (71, 89))  # 只算输出，不叠 input
        self.assertEqual(got["since"], tail._ts(json.dumps({"timestamp": "2026-01-01T00:01:11Z"})))  # 下一轮从上一轮收尾起算
        self.assertEqual(got["replay_at"], 0)  # 没有清单工具调用
        self.assertEqual(tail.turn(path), got)  # 第二次走缓存

    def test_turn_while_running_counts_from_last_user_message(self):
        path = self.write_transcript([
            {"type": "system", "subtype": "turn_duration", "timestamp": "2026-01-01T00:00:00Z", "durationMs": 5000},
            {"type": "user", "timestamp": "2026-01-01T00:02:00Z", "message": {"content": "再做"}},
            {"type": "assistant", "timestamp": "2026-01-01T00:02:10Z", "message": {"usage": {"output_tokens": 12}}},
        ])
        got = tail.turn(path)
        self.assertEqual(got["since"], tail._ts(json.dumps({"timestamp": "2026-01-01T00:02:00Z"})))
        self.assertEqual(got["tokens"], 12)  # 只算本轮
        self.assertEqual(got["dur"], 5)  # 上一轮的时长

    def test_tokens_count_output_only_not_cache_read(self):
        """多条回复都带大 cache_read：合计只等于 output 之和（累加 input/cache 会虚高到百万级）。"""
        rows = [{"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "开始"}}]
        for i in range(3):
            rows.append({"type": "assistant", "timestamp": f"2026-01-01T00:0{i + 1}:00Z",
                         "message": {"role": "assistant", "content": [{"type": "text", "text": "x"}],
                                     "usage": {"input_tokens": 900000, "cache_read_input_tokens": 800000,
                                               "cache_creation_input_tokens": 7000, "output_tokens": 40}}})
        got = tail.turn(self.write_transcript(rows))
        self.assertEqual(got["tokens"], 120)  # 3 × 40

    def test_same_message_id_counted_once(self):
        """Claude 一条回复拆成 thinking/tool_use/text 多行，每行 usage 都是整条回复的累计值：
        逐行累加会虚高 1.5–2.4 倍（真实 transcript 实测），同 id 只取最大的一次。"""
        rows = [
            {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "做"}},
            {"type": "assistant", "timestamp": "2026-01-01T00:00:10Z",
             "message": {"id": "msg_a", "usage": {"output_tokens": 50}}},
            {"type": "assistant", "timestamp": "2026-01-01T00:00:11Z",
             "message": {"id": "msg_a", "usage": {"output_tokens": 120}}},
            {"type": "assistant", "timestamp": "2026-01-01T00:00:12Z",
             "message": {"id": "msg_b", "usage": {"output_tokens": 30}}},
        ]
        self.assertEqual(tail.turn(self.write_transcript(rows))["tokens"], 150)  # 120 + 30，不是 200

    def test_distinct_reply_without_id_is_kept(self):
        """pi 不带 message.id、codex 的 token_usage_record 每行一个响应：都不能被去重吃掉。"""
        rows = [{"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "做"}}]
        rows += [{"type": "assistant", "timestamp": f"2026-01-01T00:00:1{i}Z",
                  "message": {"usage": {"output_tokens": 10}}} for i in range(3)]
        self.assertEqual(tail.turn(self.write_transcript(rows))["tokens"], 30)

    def test_running_without_turn_start_hides_tokens(self):
        """认不出本轮起点时整段窗口的合计不代表本轮：token 不显示（用时那侧由页面隐藏）。"""
        rows = [{"type": "assistant", "timestamp": "2026-01-01T00:00:10Z",
                 "message": {"id": "msg_a", "usage": {"output_tokens": 99}}}]
        got = tail.turn(self.write_transcript(rows))
        self.assertIsNone(got["since"])
        self.assertIsNone(got["tokens"])

    def test_codex_rollout_gets_turn_start_from_last_user_message(self):
        """codex rollout 没有 turn_duration：本轮起点取最后一条真实用户消息，注入的环境块不算。"""
        rows = [
            {"type": "response_item", "timestamp": "2026-01-01T00:00:00Z",
             "payload": {"type": "message", "role": "user", "id": "msg_0",
                         "content": [{"type": "input_text", "text": "# AGENTS.md instructions\n\n<INSTRUCTIONS>"}]}},
            {"type": "response_item", "timestamp": "2026-01-01T00:00:05Z",
             "payload": {"type": "message", "role": "user", "id": "msg_1",
                         "content": [{"type": "input_text", "text": "先读任务书"}]}},
            {"type": "event_msg", "timestamp": "2026-01-01T00:00:09Z",
             "payload": {"type": "token_usage_record", "usage": {"output_tokens": 40}}},
            {"type": "event_msg", "timestamp": "2026-01-01T00:00:20Z",
             "payload": {"type": "token_usage_record", "usage": {"output_tokens": 25}}},
        ]
        got = tail.turn(self.write_transcript(rows))
        self.assertEqual(got["since"], int(tail._ts(json.dumps({"timestamp": "2026-01-01T00:00:05Z"}))))
        self.assertIsNone(got["dur"])
        self.assertEqual(got["tokens"], 65)

    def test_codex_tokens_count_only_the_last_turn(self):
        """窗口里有两轮 codex 输入：token 只算后一轮的响应，别把上一轮也算进来。"""
        def user(ts, txt, mid):
            return {"type": "response_item", "timestamp": ts,
                    "payload": {"type": "message", "role": "user", "id": mid,
                                "content": [{"type": "input_text", "text": txt}]}}
        def rec(ts, out):
            return {"type": "token_usage_record", "timestamp": ts,
                    "payload": {"type": "token_usage_record", "usage": {"output_tokens": out},
                                "turn_token_usage": {"output_tokens": 999}}}
        rows = [
            user("2026-01-01T00:00:00Z", "第一轮", "msg_1"),
            rec("2026-01-01T00:00:05Z", 100),
            rec("2026-01-01T00:00:06Z", 200),
            user("2026-01-01T00:01:00Z", "第二轮", "msg_2"),
            rec("2026-01-01T00:01:05Z", 7),
            rec("2026-01-01T00:01:06Z", 9),
        ]
        got = tail.turn(self.write_transcript(rows))
        self.assertEqual(got["tokens"], 16)  # 7 + 9，不是 316
        self.assertEqual(got["since"], int(tail._ts(json.dumps({"timestamp": "2026-01-01T00:01:00Z"}))))

    def test_codex_usage_field_is_the_increment_not_the_turn_total(self):
        """codex 一条记录里 usage=本次响应增量、turn_token_usage=本 turn 累计：
        取 usage 相加才对；取累计值相加会重复计数。"""
        row = {"type": "token_usage_record", "timestamp": "2026-01-01T00:00:05Z",
               "payload": {"type": "token_usage_record",
                           "usage": {"output_tokens": 75},
                           "turn_token_usage": {"output_tokens": 309},
                           "thread_token_usage": {"output_tokens": 4000}}}
        self.assertEqual(tail._tokens(json.dumps(row)), 75)

    def test_codex_without_any_user_message_hides_tokens(self):
        """认不出本轮起点（窗口里没有真人输入）时不能拿整段窗口充本轮。"""
        rows = [{"type": "token_usage_record", "timestamp": "2026-01-01T00:00:05Z",
                 "payload": {"type": "token_usage_record", "usage": {"output_tokens": 88}}}]
        got = tail.turn(self.write_transcript(rows))
        self.assertIsNone(got["tokens"])
        self.assertIsNone(got["since"])

    def test_huge_line_does_not_hide_the_turn(self):
        """一条超长行能把 512KB 窗口吃干净（实测某 transcript 只剩 14 行）；读大一级也要拿回本轮起点。"""
        rows = [
            {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "做"}},
            {"type": "assistant", "timestamp": "2026-01-01T00:00:10Z", "message": {"usage": {"output_tokens": 7}}},
            {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "粘一大段" * 200000}]}},
        ]
        got = tail.turn(self.write_transcript(rows))
        self.assertEqual(got["since"], tail._ts(json.dumps({"timestamp": "2026-01-01T00:00:00Z"})))
        self.assertEqual(got["tokens"], 7)

    def test_tool_result_is_not_turn_start(self):
        """Claude 的 tool_result 也是 type=user；认了会每跑一个工具就把计时归零。"""
        rows = [
            {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"role": "user", "content": "做"}},
            {"type": "assistant", "timestamp": "2026-01-01T00:00:10Z",
             "message": {"role": "assistant", "content": [
                 {"type": "tool_use", "id": "t1", "name": "Bash", "input": {}},
                 {"type": "tool_use", "id": "t2", "name": "Read", "input": {}}]}},
            {"type": "user", "timestamp": "2026-01-01T00:00:20Z",
             "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "out"}]}},
            {"type": "user", "timestamp": "2026-01-01T00:00:40Z", "isMeta": True,
             "message": {"role": "user", "content": "元信息"}},
            {"type": "user", "timestamp": "2026-01-01T00:00:50Z", "isSidechain": True,
             "message": {"role": "user", "content": "子代理"}},
            {"type": "user", "timestamp": "2026-01-01T00:01:00Z",
             "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t2", "content": "out"}]}},
        ]
        got = tail.turn(self.write_transcript(rows))
        self.assertEqual(got["since"], tail._ts(json.dumps({"timestamp": "2026-01-01T00:00:00Z"})))

    def test_turn_marks_last_todo_event_time(self):
        path = self.write_transcript([{"type": "assistant", "timestamp": "2026-01-01T00:00:05Z",
                                       "message": {"content": [{"type": "tool_use", "name": "TodoWrite"}]}}])
        self.assertEqual(tail.turn(path)["replay_at"], int(tail._ts(
            json.dumps({"timestamp": "2026-01-01T00:00:05Z"}))))

    def test_empty_file_beats_older_replay(self):
        """文件里是空清单（todo_write 清空了）：以文件为准，不回落 transcript 里的旧清单。"""
        self.write([], 500)
        replayed = {"items": [{"content": "旧清单", "status": "pending", "activeForm": ""}], "partial": False}
        self.assertIsNone(tail.card("sid1", replayed, turn={"replay_at": 100})["todo"])

    def test_finished_list_hidden_after_new_user_message(self):
        """上一轮清单已全部勾完、之后用户又发了新消息：那就不是这一轮的清单，不显示（cc-haha 的做法）。"""
        self.write([{"content": "读代码", "status": "completed"}, {"content": "改样式", "status": "completed"}], 800)
        gone = tail.card("sid1", None, turn={"replay_at": 700, "user_at": 900})
        self.assertIsNone(gone["todo"])  # 新消息在清单之后 -> 藏着
        kept = tail.card("sid1", None, turn={"replay_at": 700, "user_at": 800})
        self.assertEqual(kept["todo"]["total"], 2)  # 同一轮里勾完的清单照样显示
        later = tail.card("sid1", None, turn={"replay_at": 700})  # 认不出最后一条输入时不动它
        self.assertEqual(later["todo"]["total"], 2)

    def test_unfinished_list_shown_even_after_new_user_message(self):
        """没全勾完的清单还代表这一轮在做的事：新消息也照样显示。"""
        self.write([{"content": "读代码", "status": "completed"}, {"content": "改样式", "status": "in_progress"}], 800)
        plan = tail.card("sid1", None, turn={"replay_at": 700, "user_at": 900})
        self.assertEqual((plan["todo"]["done"], plan["todo"]["total"]), (1, 2))

    def test_turn_reports_last_user_message_time(self):
        path = self.write_transcript([
            {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": "先做"}},
            {"type": "assistant", "timestamp": "2026-01-01T00:00:05Z",
             "message": {"content": [{"type": "tool_use", "name": "TodoWrite"}]}},
            {"type": "user", "timestamp": "2026-01-01T00:01:00Z", "message": {"content": "再做"}},
        ])
        got = tail.turn(path)
        self.assertEqual(got["user_at"], int(tail._ts(json.dumps({"timestamp": "2026-01-01T00:01:00Z"}))))
        self.assertIsNone(tail._user_at([]))  # 窗口里没有真人输入 -> None，不硬猜

    def test_no_list_means_no_card(self):
        self.assertIsNone(tail.card("nosuch", None)["todo"])
        self.assertIsNone(tail.card("nosuch", {"items": []})["todo"])

    def test_illegal_session_id_ignored(self):
        self.write([{"content": "偷偷的", "status": "pending"}], 999, sid="ok")
        self.assertIsNone(tail.load("../ok"))
        self.assertEqual(tail.stamp("../ok"), "|todo:-")

    def test_stamp_tracks_file_mtime(self):
        self.assertEqual(tail.stamp("sid1"), "|todo:-")
        self.write([{"content": "x", "status": "pending"}])
        self.assertNotEqual(tail.stamp("sid1"), "|todo:-")

    def test_three_states_render_with_escape(self):
        import tower_app.features.web.chat.mirror_ui_todopanel as ui
        items = [{"status": "completed", "text": "报第 1 个", "activeForm": ""},
                 {"status": "in_progress", "text": "报第 2 个", "activeForm": "正在报第 2 个 <b>"},
                 {"status": "pending", "text": "报第 3 个 & more", "activeForm": ""}]
        rows = "".join(ui.row(i) for i in items)
        self.assertIn('class="ri completed"', rows)
        self.assertIn('class="ri in_progress"', rows)
        self.assertIn('class="ri pending"', rows)
        self.assertIn("正在报第 2 个 &lt;b&gt;", rows)  # 进行中优先 activeForm，且全部转义
        self.assertIn("报第 3 个 &amp; more", rows)
        self.assertNotIn("<b>", rows)

    def test_box_embeds_escaped_payload(self):
        import tower_app.features.web.chat.mirror_ui_todopanel as ui
        plan = {"todo": {"items": [{"status": "pending", "text": "</script>", "activeForm": ""}]}}
        markup = ui.box(plan)
        self.assertIn('id="tpw"', markup)
        self.assertNotIn('id="tpf"', markup)  # 卡片下面不再有动作行
        self.assertNotIn("</script>", markup)
        self.assertIn("&lt;/script&gt;", markup)


if __name__ == "__main__":
    unittest.main()
