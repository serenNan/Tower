"""Esc 自动回框后原样重发不许留同文歧义。

锁住的口径：
1. Esc 打断成功、原文回到输入框后，按「同身份 + 精确请求 id」先请服务端撤掉这条回执，成功才清本地记录和它的待确认卡，
   之后原样重发只有一条记录、不标歧义（真实 undo 是空框 restored:false/stopped:true，以 HTTP 200 为准）。
2. 服务端没确认（失败/身份变了）就一个字都不删，重发照旧标歧义——宁可多提示也不误删保护副本。
3. 回框前手打同文照旧算真重复，不清新记录。
4. 手动「取回原话」纯本地，不发任何请求。
5. 已经关联到对话里真实气泡的记录只清记录和待确认卡，不删气泡。
"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_esc_ui_state import DOM
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS
from tower_app.features.web.chat.mirror_ui_rewind import REW_JS

TEXT = "同一句话"

# 真 DOM 语义（按 class 与 :not 过滤）+ 可控 fetch：DOM 夹具的 querySelectorAll 不认 class，会把 pend 气泡当助手回复
MOCK = """
var FEED="/s/pane/m",inC={hidden:true};
function inOpen(){return false}
document.body=el();
c.querySelectorAll=function(q){var neg=(/:not\\(([^)]*)\\)/.exec(q)||[])[1],rest=q.replace(/:not\\(([^)]*)\\)/g,"");
var attrs=(rest.match(/\\[[^\\]]*\\]/g)||[]).map(function(a){var kv=a.slice(1,-1).split("=");return [kv[0].replace(/^data-/,""),kv.length>1?kv[1].replace(/^"|"$/g,""):null]});
var cls=rest.replace(/\\[[^\\]]*\\]/g,"");
return bubbles.filter(function(x){var ok=cls.split(".").filter(Boolean).every(function(k){return x.classList.contains(k)});
ok=ok&&attrs.every(function(a){var v=x.dataset[a[0]];return a[1]===null?v!==undefined:String(v||"")===a[1]});
return ok&&!(neg&&x.classList.contains(neg))})};
function escBtn(){return (document.body.children||[]).filter(function(b){return b.textContent==="取回原话"})[0]||null}
var undoReply={ok:true,status:200,txt:JSON.stringify({text:"同一句话",restored:false,stopped:true})};
var dismissReply={ok:true,status:200,txt:"已清除"};
function reply(x){return{ok:x.ok,status:x.status,headers:{get:function(){return null}},
text:function(){return Promise.resolve(typeof x.txt==="string"?x.txt:JSON.stringify(x.txt))}}}
fetch=function(url,opts){var body=opts&&opts.body?JSON.parse(opts.body):null;
calls.push({url:url,body:body,headers:(opts&&opts.headers)||{}});
if(/\\/undo$/.test(url))return Promise.resolve(reply(undoReply));
if(/\\/send-dismiss$/.test(url))return Promise.resolve(reply(dismissReply));
return Promise.resolve(reply({ok:true,status:202,txt:"ok"}))};
"""


@unittest.skipUnless(shutil.which("node"), "没有 node")
class TestEscReclaimResend(unittest.TestCase):
    def run_js(self, body):
        script = DOM + MOCK + EXT_JS + ESC_JS + REW_JS + "\nmounts[0]();mounts[1]();mounts[2]();\n"
        script += "(async function(){" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def send(self):
        return 'type("同一句话");form.requestSubmit();await flush();'

    def esc_back(self):
        return 'LAST.status="在跑";esc();await flush();await flush();'

    def rows(self):
        return """var rows=scRead(scIdentity()).filter(function(r){return r.text==="同一句话"});"""

    def test_resend_after_esc_is_not_ambiguous(self):
        got = self.run_js(self.send() + self.esc_back() + """
var draft=txt.value;form.requestSubmit();await flush();""" + self.rows() + """
console.log(JSON.stringify({draft:draft,note:say.textContent,rows:rows.length,
amb:rows.map(function(r){return !!r.ambiguous}),
dismiss:calls.filter(function(x){return /send-dismiss$/.test(x.url)}).map(function(x){return x.body}),
pend:bubbles.filter(function(b){return b.classList.contains("pend")}).length}))""")
        self.assertEqual(got["draft"], TEXT, got)  # 空框 restored:false 也要回框
        self.assertEqual(len(got["dismiss"]), 1, got)  # 回框时请服务端撤掉这条回执
        self.assertEqual(got["rows"], 1, got)  # 重发只有一条记录
        self.assertEqual(got["amb"], [False], got)  # 不再标同文歧义
        self.assertEqual(got["pend"], 1, got)  # 只剩重发那一张卡

    def test_dismiss_carries_exact_id_and_identity(self):
        got = self.run_js(self.send() + 'var id=scAll(P)[0].id,key=scIdentity();' + self.esc_back() + """
var d=calls.filter(function(x){return /send-dismiss$/.test(x.url)})[0]||{};
console.log(JSON.stringify({body:d.body,head:(d.headers||{})["X-Send-Identity"],id:id,key:key}))""")
        self.assertEqual(got["body"], {"id": got["id"]}, got)
        self.assertEqual(got["head"], got["key"], got)

    def test_dismiss_failure_keeps_record_and_still_restores_draft(self):
        got = self.run_js('dismissReply={ok:false,status:409,txt:"会话身份已变化"};' + self.send() + self.esc_back() + """
var draft=txt.value;form.requestSubmit();await flush();""" + self.rows() + """
console.log(JSON.stringify({draft:draft,rows:rows.length,amb:rows.map(function(r){return !!r.ambiguous}),
dismiss:calls.filter(function(x){return /send-dismiss$/.test(x.url)}).length}))""")
        self.assertEqual(got["draft"], TEXT, got)  # 原文照旧回框
        self.assertEqual(got["dismiss"], 1, got)
        self.assertEqual(got["rows"], 2, got)  # 没确认就不删本地记录
        self.assertEqual(got["amb"], [True, True], got)

    def test_typed_same_text_without_esc_is_still_ambiguous(self):
        got = self.run_js(self.send() + self.send() + self.rows() + """
console.log(JSON.stringify({rows:rows.length,amb:rows.map(function(r){return !!r.ambiguous}),
dismiss:calls.filter(function(x){return /send-dismiss$/.test(x.url)}).length}))""")
        self.assertEqual(got["rows"], 2, got)
        self.assertEqual(got["amb"], [True, True], got)  # 真重复照旧提示
        self.assertEqual(got["dismiss"], 0, got)

    def test_manual_take_back_stays_local_without_requests(self):
        got = self.run_js('undoReply={ok:false,status:409,txt:"读不到终端输入框"};' + self.send() + self.esc_back() + """
var before=calls.length,btn=escBtn();btn.onclick();await flush();
console.log(JSON.stringify({btn:!!btn,tv:txt.value,extra:calls.length-before,
dismiss:calls.filter(function(x){return /send-dismiss$/.test(x.url)}).length}))""")
        self.assertTrue(got["btn"], got)
        self.assertEqual(got["tv"], TEXT, got)
        self.assertEqual(got["extra"], 0, got)  # 手动取回不打后端
        self.assertEqual(got["dismiss"], 0, got)

    def test_correlated_bubble_survives_dismiss(self):
        got = self.run_js(self.send() + """
var r=scAll(P)[0],real=el("b me");real.dataset={id:"uuid",raw:"同一句话",sendKey:"k"};bubbles.push(real);
scFeed({send_identity:{key:scIdentity()},send_receipts:[{id:r.id,identity:r.identity,state:"correlated",key:"k",
before:r.before,cursor:r.cursor,match:"uuid"}]});""" + self.esc_back() + """
console.log(JSON.stringify({draft:txt.value,real:bubbles.indexOf(real)>=0,left:scAll(P).length,
pend:bubbles.filter(function(b){return b.classList.contains("pend")}).length}))""")
        self.assertEqual(got["draft"], TEXT, got)
        self.assertTrue(got["real"], got)  # 真实气泡不删
        self.assertEqual(got["left"], 0, got)  # 本地记录清掉
        self.assertEqual(got["pend"], 0, got)

    def test_identity_change_during_dismiss_keeps_old_record(self):
        """等待期间会话身份变了，保留旧记录，不把旧消息填进新会话。"""
        got = self.run_js(self.send() + '''
var original=fetch,key=scIdentity();fetch=function(url,opts){
if(url.endsWith('/send-dismiss'))c.dataset.sendIdentity='new-session';return original(url,opts)};
''' + self.esc_back() + 'console.log(JSON.stringify([txt.value,scRead(key).length]))')
        self.assertEqual(got, ["", 1], got)

    def test_switch_pane_during_dismiss_leaves_new_pane_alone(self):
        got = self.run_js(self.send() + """
var old=calls.length;
fetch=function(url,opts){var body=opts&&opts.body?JSON.parse(opts.body):null;
calls.push({url:url,body:body,headers:(opts&&opts.headers)||{}});
if(/\\/undo$/.test(url)){P="other";return Promise.resolve(reply(undoReply))}
return Promise.resolve(reply(dismissReply))};""" + self.esc_back() + """
console.log(JSON.stringify({draft:txt.value,sent:calls.slice(old).map(function(x){return x.url})}))""")
        self.assertEqual(got["draft"], "", got)  # 切了会话：不往新页塞旧话
        self.assertFalse(any(u.endswith("/send-dismiss") for u in got["sent"]), got)


if __name__ == "__main__":
    unittest.main()
