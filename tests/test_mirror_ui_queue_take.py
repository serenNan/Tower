"""排队气泡的编辑 / 删除：跑真实前端函数，DOM 与 fetch 为本地假对象。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_esc_ui_state import DOM
from tower_app.features.web.chat.mirror_ui_chat import CSS_EXT, EXT_JS
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS

SETUP = r"""
var cards=function(){};
var asked=[],answer=null,sentAgain=[];
c.insertBefore=function(x,ref){bubbles.splice(bubbles.indexOf(ref),0,x)};
var el0=el;el=function(k){var x=el0(k);x.insertBefore=function(y,ref){var i=x.children.indexOf(ref);x.children.splice(i<0?x.children.length:i,0,y);return y};x.setAttribute=function(a,v){x[a]=v};return x};
document.createTextNode=function(v){return {nodeType:3,nodeValue:v}};
fetch=function(url,opts){asked.push({url:url,id:JSON.parse(opts.body).id,ident:opts.headers['X-Send-Identity']});var a=answer(asked.length);return a instanceof Error?Promise.reject(a):Promise.resolve(a)};
setTimeout=function(fn){fn&&fn();return 0};
function ok(d){return {ok:true,text:()=>Promise.resolve(JSON.stringify(d))}}
function card(text,take){var r=scReserve(text,[]);scUpdate(r,{state:'delivered',diagnostic:'queued',take:take!==false});r=scRead(scIdentity()).find(x=>x.id===r.id);
 var b=el('b me pend queued');b.dataset.sendId=r.id;b._sc=r;b.appendChild(el('pst'));bubbles.push(b);scSyncQueueHead();return b}
sendText=function(v,it){sentAgain.push([v,it.map(a=>a.path)]);return Promise.resolve(true)};
"""


@unittest.skipUnless(shutil.which("node"), "没有 node")
class QueueTakeUiTest(unittest.TestCase):
    def run_js(self, body):
        script = DOM + EXT_JS + ESC_JS + "\nmounts[0]();mounts[1]();\n" + SETUP + \
            "(async function(){" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return json.loads(r.stdout)

    def test_buttons_only_when_tool_can_and_message_waits(self):
        got = self.run_js("""var a=card('甲'),b=card('乙',false);var was=!!a._qw;
a._sc=Object.assign({},a._sc,{diagnostic:'read'});scSyncQueueHead();console.log(JSON.stringify([was,!!b._qw,!!a._qw]))""")
        self.assertEqual(got, [True, False, False])

    def test_edit_goes_before_draft_with_attachment_that_needs_no_upload(self):
        got = self.run_js("""var b=card('看图');type('草稿');answer=()=>ok({text:'看图',files:['/up/101112-a.png'],lost:[]});
await qwTake(b,false);console.log(JSON.stringify({v:txt.value,p:atts.map(a=>[a.path,a.f.name]),left:scAll(P).length,box:bubbles.includes(b),url:asked[0].url,ident:asked[0].ident}))""")
        self.assertEqual(got, {"v": "看图\n草稿", "p": [["/up/101112-a.png", "a.png"]], "left": 0, "box": False,
                               "url": "/s/pane/queue-take", "ident": "fixture-identity"})

    def test_too_late_keeps_card_and_draft(self):
        got = self.run_js("""var b=card('甲');type('草稿');answer=()=>({ok:false,text:()=>Promise.resolve('来不及改了')});
await qwTake(b,false);console.log(JSON.stringify([txt.value,say.textContent,scAll(P).length,qwBusy]))""")
        self.assertEqual(got, ["草稿", "来不及改了", 1, None])

    def test_network_drop_retries_once_with_same_id(self):
        got = self.run_js("""var b=card('甲');answer=n=>n===1?new TypeError('x'):ok({text:'甲',files:[],lost:[]});
await qwTake(b,false);console.log(JSON.stringify([txt.value,asked.length,asked[0].id===asked[1].id]))""")
        self.assertEqual(got, ["甲", 2, True])

    OFF = "send_identity:{key:scIdentity()},send_receipts:[]"

    def test_result_lost_twice_keeps_text_and_asks_again_with_same_id(self):
        """后台已经取走、两次回包都丢了：回执没了也不许收卡片，连上后同一编号再要一次。"""
        got = self.run_js("""var b=card('甲'),down=true;answer=()=>down?new TypeError('x'):ok({text:'甲',files:[],lost:[]});
await qwTake(b,false);scFeed({%s});var kept=scAll(P).length,said=say.textContent,n=asked.length;
down=false;qwNext=0;scFeed({%s});await flush();
console.log(JSON.stringify([kept,said,n,txt.value,scAll(P).length,new Set(asked.map(x=>x.id)).size]))""" % (self.OFF, self.OFF))
        self.assertEqual(got, [1, "网络不通，原文留在气泡上，连上后自动接着取", 2, "甲", 0, 1])

    def test_page_reload_in_the_middle_picks_up_again(self):
        got = self.run_js("""var b=card('甲');scUpdate(b._sc,{taking:'edit',takingAt:Date.now()});bubbles=[];answer=()=>ok({text:'甲',files:[],lost:[]});
scFeed({%s});await flush();console.log(JSON.stringify([txt.value,asked.length]))""" % self.OFF)
        self.assertEqual(got, ["甲", 1])

    def test_offline_too_long_still_keeps_original(self):
        got = self.run_js("""var b=card('甲');scUpdate(b._sc,{taking:'edit',takingAt:Date.now()-QW_KEEP-1});
scFeed({%s});scFeed({%s});console.log(JSON.stringify([scAll(P).map(r=>[r.text,r.state]),asked.length]))""" % (self.OFF, self.OFF))
        self.assertEqual(got, [[["甲", "unknown"]], 0])

    def test_no_result_after_reconnect_keeps_original_on_card(self):
        got = self.run_js("""var b=card('甲');scUpdate(b._sc,{taking:'edit',takingAt:Date.now()});answer=()=>({ok:false,text:()=>Promise.resolve('来不及改了')});
scFeed({%s});await flush();scFeed({%s});console.log(JSON.stringify([scAll(P).map(r=>[r.text,r.state,r.taking]),asked.length]))""" % (self.OFF, self.OFF))
        self.assertEqual(got, [[["甲", "unknown", ""]], 1])

    def test_delete_leaves_composer_alone_and_undo_queues_again(self):
        got = self.run_js("""var b=card('甲');type('草稿');answer=()=>ok({text:'甲',files:['/up/1.pdf'],lost:[]});
await qwTake(b,true);var u=say.children[say.children.length-1],before=[txt.value,atts.length,sentAgain.length];u.onclick();
console.log(JSON.stringify([before,sentAgain]))""")
        self.assertEqual(got, [["草稿", 0, 0], [["甲", ["/up/1.pdf"]]]])

    def test_switched_session_puts_text_in_its_own_draft(self):
        got = self.run_js("""var b=card('甲');type('');answer=()=>{P='other';txt.value='别的会话';return ok({text:'甲',files:[],lost:[]})};
await qwTake(b,false);console.log(JSON.stringify([txt.value,saved['mirror-draft:pane:fixture-identity']]))""")
        self.assertEqual(got, ["别的会话", "甲"])

    def test_function_names_are_not_taken_elsewhere_in_the_page(self):
        """页面脚本共用一个闭包：重名会悄悄把按钮换成别人的函数。"""
        from pathlib import Path
        import re
        from tower_app.features.web.chat import mirror_ui_queue_take as mod
        names = set(re.findall(r"(?:function |var )(qw[A-Z]\w*|QW_\w+)", mod.JS))
        self.assertIn("qwTake", names)
        root = Path(mod.__file__).resolve().parents[4]
        for path in [p for d in ("tower_app", "tower_plugins", "skills") for p in (root / d).rglob("*.py")]:
            if path != Path(mod.__file__).resolve():
                hit = names & set(re.findall(r"(?:function |var )(\w+)", path.read_text(encoding="utf-8", errors="ignore")))
                self.assertFalse(hit, path)

    def test_touch_targets(self):
        self.assertIn(".qw-ops button{width:40px;height:40px}", CSS_EXT)


if __name__ == "__main__":
    unittest.main()
