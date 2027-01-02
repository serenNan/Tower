"""回归测试：
1. 终端正在显示确认框（如 Dangerous rm / Switch model）时，mirror_send.send() 必须 409 拒发，
   绝不把文字灌进确认框后返回 202 造成永久「结果未确认」。
2. scCard(r) 在 feed 多次刷新（s.textContent 重写）后必须保留操作按钮，
   且 unknown 状态仍保留「清除此副本」按钮，避免僵尸卡片卡死 24 小时。
"""
import json
import shutil
import subprocess
import unittest
from unittest import mock

from tests.test_mirror_esc_ui_state import DOM
import tower_app.features.web.chat.mirror_send as mirror_send
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS

DANGEROUS_RM_SCREEN = """ │ Dangerous rm operation on possibly-empty variable path: $S/$bl/pcopy in `rm -rf $S/$bl/pcopy`

 Do you want to proceed?
 ❯ 1. Yes
   2. No

 Esc to cancel · Tab to amend · ctrl+x ctrl+k twice to stop background agents
───────────────────────────────────────── #4 乙方 · 问题单修复 ─"""

SWITCH_MODEL_SCREEN = """  Switch model?
  Your next response will be slower and use more tokens

  ❯ 1. Yes, switch to Opus 5.5
    2. No, go back

  Enter to confirm · Esc to cancel"""

NORMAL_LIST_SCREEN = """⏺ 接下来做两件事：
  1. 先查日志
  2. 再补测试
  (界面重绘瞬间没有横线输入框)"""


class TestSendBlockedByConfirmPrompt(unittest.TestCase):
    def test_rejects_send_when_screen_shows_confirmation_prompt(self):
        pane = {"id": "w2M:pQ4", "name": "#4 乙方 · 问题单修复", "agent": "claude", "status": "空闲"}
        for name, screen in (("dangerous_rm", DANGEROUS_RM_SCREEN), ("switch_model", SWITCH_MODEL_SCREEN)):
            with self.subTest(name=name):
                with mock.patch.object(mirror_send.pb, "_herdr", return_value=screen), \
                     mock.patch.object(mirror_send.time, "sleep"), \
                     mock.patch.object(mirror_send, "_send", return_value=(202, "已发送")) as mock_send:
                    code, msg = mirror_send.send(pane, "agent完成了吧")
                self.assertEqual(code, 409, msg)
                self.assertIn("等确认", msg)
                mock_send.assert_not_called()

    def test_normal_numbered_list_without_cursor_is_not_blocked(self):
        pane = {"id": "w2M:pQ4", "name": "#4 乙方 · 问题单修复", "agent": "claude", "status": "空闲"}
        with mock.patch.object(mirror_send.pb, "_herdr", return_value=NORMAL_LIST_SCREEN), \
             mock.patch.object(mirror_send.time, "sleep"), \
             mock.patch.object(mirror_send, "_send", return_value=(202, "已发送")) as mock_send:
            code, _ = mirror_send.send(pane, "继续")
        self.assertEqual(code, 202)
        mock_send.assert_called_once()


@unittest.skipUnless(shutil.which("node"), "没有 node")
class TestSendCardActionsSurviveRefresh(unittest.TestCase):
    def run_js(self, body):
        # 补真浏览器 DOM 语义：给元素赋 textContent 时必须清空 children（原 DOM 夹具是普通字符串属性，会掩盖重绘丢按钮 bug）
        real_tc = r"""
        var _origEl = el;
        el = function(cls){
          var x = _origEl(cls), _t = "";
          Object.defineProperty(x, "textContent", {
            get: function(){ return _t },
            set: function(v){ _t = String(v); x.children = [] }
          });
          return x;
        };
        """
        script = DOM + real_tc + EXT_JS + ESC_JS + "\nmounts[0]();mounts[1]();\n"
        script += "(async function(){" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_delivered_card_keeps_actions_across_feed_refreshes_and_can_clear(self):
        got = self.run_js("""
            var r=scReserve("agent完成了吧",[]);
            scUpdate(r,{state:"delivered",at:Date.now()-120000});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            var card=bubbles.find(b=>b.dataset.sendId===r.id);
            var st=card&&card.querySelector(".pst");
            var acts=st&&st.children.find(x=>x.className==="send-actions");
            var labels=acts?acts.children.map(x=>x.textContent):[];
            var clr=acts&&acts.children.find(x=>x.textContent==="清除此副本");
            if(clr)clr.onclick();
            console.log(JSON.stringify({labels:labels,left:scAll(P).length,bubbles:bubbles.length}));
        """)
        self.assertEqual(got["labels"], ["恢复草稿", "复制原文", "清除此副本"], got)
        self.assertEqual(got["left"], 0, got)
        self.assertEqual(got["bubbles"], 0, got)

    def test_unknown_card_offers_only_clear_button_across_refreshes(self):
        got = self.run_js("""
            var r=scReserve("未知状态消息",[]);
            scUpdate(r,{state:"unknown",at:Date.now()-120000});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            var card=bubbles.find(b=>b.dataset.sendId===r.id);
            var st=card&&card.querySelector(".pst");
            var acts=st&&st.children.find(x=>x.className==="send-actions");
            var labels=acts?acts.children.map(x=>x.textContent):[];
            var clr=acts&&acts.children.find(x=>x.textContent==="清除此副本");
            if(clr)clr.onclick();
            console.log(JSON.stringify({labels:labels,left:scAll(P).length,bubbles:bubbles.length}));
        """)
        self.assertEqual(got["labels"], ["清除此副本"], got)
        self.assertEqual(got["left"], 0, got)
        self.assertEqual(got["bubbles"], 0, got)

    def test_multiple_ambiguous_cards_clear_individually_and_notify_server(self):
        """多张歧义卡可逐个清除、同步通知后端 /send-dismiss、清空后从 sessionStorage 移除且刷新不复现。"""
        got = self.run_js("""
            sessionStorage.key=i=>Object.keys(saved)[i];
            Object.defineProperty(sessionStorage,"length",{get:()=>Object.keys(saved).length});
            var r1=scReserve("",[{name:"粘贴-143058.png"}]);
            var r2=scReserve("",[{name:"粘贴-144039.png"}]);
            var r3=scReserve("",[{name:"粘贴-163333.png"}]);
            scUpdate(r1,{state:"delivered",ambiguous:true});
            scUpdate(r2,{state:"delivered",ambiguous:true});
            scUpdate(r3,{state:"delivered",ambiguous:true});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            var cards=bubbles.filter(b=>b.classList.contains("pend"));
            var beforeCount=cards.length;
            // 逐个清除
            var afterEach=[];
            cards.forEach(function(card){
              var st=card.querySelector(".pst");
              var acts=st&&st.children.find(x=>x.className==="send-actions");
              var clr=acts&&acts.children.find(x=>x.textContent==="清除此副本");
              if(clr)clr.onclick();
              afterEach.push(scAll(P).length);
            });
            // 模拟刷新：清空内存态与 DOM，仅保留 sessionStorage，重新 scFeed
            scMemory={};bubbles=[];
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            console.log(JSON.stringify({
              beforeCount:beforeCount,
              afterEach:afterEach,
              afterReload:bubbles.length,
              storageKeys:Object.keys(saved).filter(k=>k.startsWith(SC_PREFIX)),
              dismissCalls:calls.filter(x=>x.url.endsWith("/send-dismiss")).map(x=>x.body.id)
            }));
        """)
        self.assertEqual(got["beforeCount"], 3, got)
        self.assertEqual(got["afterEach"], [2, 1, 0], got)
        self.assertEqual(got["afterReload"], 0, got)
        self.assertEqual(got["storageKeys"], [], got)
        self.assertEqual(len(got["dismissCalls"]), 3, got)

    def test_different_attachment_only_sends_are_not_marked_ambiguous_and_correlate(self):
        """不同附件的纯图发送不互标 ambiguous；单条纯图拆出多空 key 气泡时 scTryMatch 能正常收口。"""
        got = self.run_js("""
            var r1=scReserve("",[{name:"粘贴-143058.png"}]);
            var r2=scReserve("",[{name:"粘贴-144039.png"}]);
            var rows=scRead(scIdentity());
            var amb=[rows[0].ambiguous, rows[1].ambiguous];
            // 清掉 r2，测试 r1 对多空 key 气泡的收口
            scDrop(r2);
            scCard(r1);
            var ek="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";
            var b1=el("b me");b1.dataset={id:"img1",sendKey:ek};bubbles.push(b1);
            var b2=el("b me");b2.dataset={id:"txt1",sendKey:ek};bubbles.push(b2);
            var ok=scTryMatch(r1,{state:"correlated",key:ek,before:[],cursor:null,match:"img1"});
            console.log(JSON.stringify({amb:amb,ok:ok,left:scRead(scIdentity()).length}));
        """)
        self.assertEqual(got["amb"], [False, False], got)
        self.assertTrue(got["ok"], got)
        self.assertEqual(got["left"], 0, got)

    def test_pasted_pictures_sharing_a_name_are_cleared_once_read(self):
        """连着贴的截图都叫 image.png，页面当成同一条；看板分得清哪条已读到，就该收掉。"""
        got = self.run_js("""
            var r1=scReserve("",[{name:"image.png"}]),r2=scReserve("",[{name:"image.png"}]),left=[];
            var id=scIdentity(),row=(r,amb)=>({id:r.id,identity:id,state:"delivered",ambiguous:amb,diagnostic:"read",before:[],cursor:null});
            scFeed({send_identity:{key:id},send_receipts:[row(r1,true),row(r2,true)]});left.push(scRead(id).length);
            scFeed({send_identity:{key:id},send_receipts:[row(r1,false),row(r2,false)]});left.push(scRead(id).length);
            console.log(JSON.stringify({left:left,cards:bubbles.length}));
        """)
        self.assertEqual(got["left"], [2, 0], got)

    def test_poll_refresh_does_not_detach_actions_when_status_unchanged(self):
        """轮询刷新文案未变时，不应清空/重建 .pst 下的 .send-actions（避免吞掉清除点击）。"""
        got = self.run_js("""
            var r=scReserve("测试",[]);
            scUpdate(r,{state:"delivered",ambiguous:true});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            var card=bubbles.find(b=>b.dataset.sendId===r.id);
            var st=card.querySelector(".pst");
            var appendCount=0, origAppend=st.appendChild;
            st.appendChild=function(y){appendCount++;return origAppend.call(this,y)};
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            console.log(JSON.stringify({appendCount:appendCount}));
        """)
        self.assertEqual(got["appendCount"], 0, got)

    def test_textnode_mode_reuses_upload_progress_text_and_keeps_actions_attached(self):
        """真实浏览器 TextNode 路径：先有上传进度文本时复用原文本节点不拼串，文案变化时也不拆装按钮。"""
        got = self.run_js("""
            document.createTextNode=function(v){return {nodeType:3,nodeValue:String(v),parentNode:null}};
            var r=scReserve("测试",[]);
            var card=scCard(r);
            var st=card.querySelector(".pst");
            // 模拟真实浏览器 insertBefore / firstChild / parentNode
            var nodes=[{nodeType:3,nodeValue:"上传中 1/1…",parentNode:st}];
            st.children=[];
            Object.defineProperty(st,"firstChild",{get:()=>nodes[0]||null});
            st.insertBefore=function(n,ref){n.parentNode=st;var i=ref?nodes.indexOf(ref):-1;if(i<0)nodes.push(n);else nodes.splice(i,0,n);return n};
            var origAppend=st.appendChild, appendCount=0;
            st.appendChild=function(n){appendCount++;n.parentNode=st;nodes.push(n);return origAppend.call(this,n)};
            st._tx=null;st._mode=null;
            scUpdate(r,{state:"delivered",ambiguous:true});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            var afterFirst=appendCount;
            scUpdate(r,{at:Date.now()-86400001});
            scFeed({send_identity:{key:scIdentity()},send_receipts:[]});
            console.log(JSON.stringify({
              textNodes:nodes.filter(n=>n.nodeType===3).map(n=>n.nodeValue),
              extraAppends:appendCount-afterFirst
            }));
        """)
        self.assertEqual(len(got["textNodes"]), 1, got)
        self.assertIn("过期未确认", got["textNodes"][0], got)
        self.assertEqual(got["extraAppends"], 0, got)


if __name__ == "__main__":
    unittest.main()
