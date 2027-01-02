"""Esc 取消发送 / 停止正在发送的消息交互回归测试。

覆盖后端 2s 会话缓存绕过、前端发送在途/刚发完 202/poll 空窗期/焦点不在输入框的 Esc 打断，
以及 #cfm 停止确认框 Esc 关闭和打断成功后立即 poll 刷新状态。
"""
import json
import shutil
import subprocess
import unittest
from unittest import mock

from tests import test_mirror_ctl as C
import tower_app.features.web.chat.mirror_act as mirror_act
import mirror_server as srv
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
from tests.test_mirror_ui_esc import ESC_JS
from tower_app.features.web.chat.mirror_keys import JS as KEYS_JS
from tower_app.features.web.chat.mirror_sessions_ui import JS as SESSIONS_JS
from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS
from tower_app.features.web.chat.mirror_ui_input import INP_JS
from tower_app.features.web.chat.mirror_ui_rewind import REW_JS


class TestStopBypassesSessionCache(C.Ctl):
    """发消息后 2 秒内 _SESSION_CACHE 仍是旧状态（空闲），POST /stop 必须强制刷新而非误报 409。"""

    def test_stop_uses_fresh_status_despite_stale_cache(self):
        panes_idle = json.loads(self.fake("pane"))
        panes_idle["result"]["panes"][0]["agent_status"] = "idle"
        panes_work = json.loads(self.fake("pane"))
        panes_work["result"]["panes"][0]["agent_status"] = "working"
        spaces = self.fake("ws")
        state = {"working": False}

        def fake_herdr(*a):
            if a[0] == "pane":
                return json.dumps(panes_work if state["working"] else panes_idle)
            return spaces

        calls = []
        run_ok = lambda *a, **k: (calls.append(a[0]), mock.Mock(returncode=0, stdout="", stderr=""))[1]
        with mock.patch.object(srv.sess.pb, "_herdr", fake_herdr), \
             mock.patch.object(mirror_act.subprocess, "run", run_ok):
            # 1. 先让 2 秒缓存装入「空闲」
            srv.sess.sessions(force=True)
            # 2. 终端立刻进入「在跑」，缓存尚未过期（<2s）
            state["working"] = True
            code, body = self.post("/s/w1%3Ap1/stop")
        self.assertEqual((code, body), (202, "已发送停止"))
        self.assertEqual(calls, [["herdr", "pane", "send-keys", "w1:p1", "esc"]])


JS_ENV = r"""
var window=globalThis,self=window,top=window,navigator={userAgent:""},location={pathname:"/s/pane",search:"",origin:"http://localhost"};
URL.createObjectURL=function(){return "blob:test"};
var hooks=[],mounts=[],P="pane",FEED="/s/pane/m",bubbles=[],calls=[],saved={},polls=0,timers=[],now=10000;
Date.now=function(){return now};
var winEv={keydown:[]},docEv={keydown:[],click:[]};
function addEventListener(k,fn,cap){(winEv[k]=winEv[k]||[]).push({fn:fn,cap:!!cap})}
window.addEventListener=addEventListener;
function el(tag,cls){
  var x={tagName:(tag||"DIV").toUpperCase(),className:cls||"",id:"",dataset:{},style:{},children:[],textContent:"",value:"",hidden:false,disabled:false,parentNode:null,isConnected:true};
  x.classList={
    contains:function(k){return x.className.split(/\s+/).includes(k)},
    add:function(k){if(!this.contains(k))x.className=(x.className+" "+k).trim()},
    remove:function(k){x.className=x.className.split(/\s+/).filter(v=>v&&v!==k).join(" ")},
    toggle:function(k,on){if(on===undefined)on=!this.contains(k);if(on)this.add(k);else this.remove(k)}
  };
  x.appendChild=function(y){x.children.push(y);y.parentNode=x;return y};
  x.removeChild=function(y){x.children=x.children.filter(v=>v!==y);y.parentNode=null;return y};
  x.insertBefore=function(y,ref){x.children.unshift(y);y.parentNode=x;return y};
  x.remove=function(){bubbles=bubbles.filter(v=>v!==x)};
  x.setAttribute=function(){};
  x.closest=function(){return null};
  x.querySelector=function(q){
    if(q===".pst")return x.children.find(v=>v.className==="pst")||null;
    if(q==="button[type=submit]")return submitBtn;
    return null;
  };
  x.querySelectorAll=function(q){
    if(q===".ab")return x.children.filter(v=>v.classList.contains("ab"));
    return [];
  };
  x.setSelectionRange=function(){};
  x.focus=function(){document.activeElement=x};
  x.blur=function(){if(document.activeElement===x)document.activeElement=document.body};
  x.addEventListener=function(k,fn,cap){(x.ev||(x.ev={}))[k]=(x.ev[k]||[]).concat([{fn:fn,cap:!!cap}])};
  x.dispatchEvent=function(e){(x.ev&&x.ev[e.type]||[]).forEach(v=>v.fn(e))};
  Object.defineProperty(x,"innerHTML",{set:function(html){
    x.children=[el("div","in"),el("div","pst")];x.firstChild=x.children[0];x.lastChild=x.children[1];
  }});
  return x;
}
var root=el("div","main"),form=el("form","say"),txt=el("textarea",""),say=el("div","saymsg"),apprEl=el("div","appr");
var submitBtn=el("button",""),stopBtn=el("button","pill stop"),cfm=el("div","cfm"),cfmCancel=el("button","ab sec"),cfmOk=el("button","ab danger");
var wlBox=el("div","wl"),stgBox=el("div","stg"),tbCtx=el("div","tbctx"),tbCtxOpen=false;
wlBox.hidden=true;stgBox.hidden=true;
cfm.hidden=true;cfm.appendChild(cfmCancel);cfm.appendChild(cfmOk);
form.id="say";form.dataset.tok="token";form.dataset.sendIdentity="ident-1";form.dataset.sendPane="pane";form.dataset.sendSid="sid-1";form.dataset.sendRuntime="claude";
apprEl.dataset.tok="token";
root.appendChild(form);
form.requestSubmit=function(){
  var e={preventDefault:function(){},stopImmediatePropagation:function(){this.stop=true}};
  (form.ev&&form.ev.submit||[]).slice().sort((a,b)=>b.cap-a.cap).some(function(v){v.fn(e);return e.stop});
};
var document={
  body:el("body",""),
  activeElement:txt,
  createElement:function(t){return el(t)},
  getElementById:function(id){return {say:form,txt:txt,saymsg:say,appr:apprEl,stop:stopBtn,cfm:cfm}[id]||null},
  querySelector:function(q){
    if(q.indexOf("#cfm:not([hidden])")>=0&&!cfm.hidden)return cfm;
    if(q.indexOf("#wl:not([hidden])")>=0&&!wlBox.hidden)return wlBox;
    if(q.indexOf("#stg:not([hidden])")>=0&&!stgBox.hidden)return stgBox;
    if(q.indexOf(".tbctx")>=0&&tbCtxOpen)return tbCtx;
    return null;
  },
  querySelectorAll:function(){return []},
  addEventListener:function(k,fn,cap){(docEv[k]=docEv[k]||[]).push({fn:fn,cap:!!cap})}
};
var c={
  dataset:{sendIdentity:"ident-1",sendPane:"pane",sendSid:"sid-1",sendRuntime:"claude"},
  addEventListener:function(){},
  querySelector:function(){return null},
  querySelectorAll:function(q){
    return bubbles.filter(function(x){
      if(q===".pend")return x.classList.contains("pend");
      if(q.indexOf(":not(.pend)")>=0)return !x.classList.contains("pend")&&x.classList.contains("me");
      if(q===".b.ai")return x.classList.contains("ai");
      if(q===".me")return x.classList.contains("me");
      return true;
    });
  },
  appendChild:function(x){bubbles.push(x)}
};
var sessionStorage={getItem:k=>saved[k],setItem:(k,v)=>saved[k]=v,removeItem:k=>delete saved[k]};
var atts=[],pdU=0,LAST={status:"空闲"};
function $(id){return document.getElementById(id)}
function matchMedia(){return{matches:false}}
function down(){}
function gap(){return 0}
function take(){atts.length=0}
function cards(){}
function mark(){}
function sideSync(){}
function sideReveal(){}
function hubFilter(){}
function appr(){}
function deferred(){var d={};d.promise=new Promise(function(resolve,reject){d.resolve=resolve;d.reject=reject});return d}
var upDeferred=null,upQueue=[];
function up(){if(upQueue.length)return upQueue.shift().promise;return upDeferred?upDeferred.promise:Promise.resolve([])}
function poll(){polls++}
function inFire(){txt.dispatchEvent({type:"input"})}
function Event(type){this.type=type}
function setTimeout(fn,ms){timers.push({fn:fn,ms:ms});return timers.length}
function clearTimeout(){}
var sendDef=deferred(),stopDef=null;
function fetch(url,opts){
  var body=opts&&opts.body?JSON.parse(opts.body):null;
  calls.push({url:url,body:body});
  if(url.endsWith("/send"))return sendDef.promise;
  if(url.endsWith("/stop"))return stopDef?stopDef.promise:Promise.resolve({ok:true,status:202,text:()=>Promise.resolve("已发送停止")});
  return Promise.resolve({ok:true,status:200,text:()=>Promise.resolve("{}")});
}
function resp(ok,body,status){return{ok:ok,status:status||(ok?202:409),headers:{get:()=>null},text:()=>Promise.resolve(typeof body==="string"?body:JSON.stringify(body))}}
async function flush(){for(var i=0;i<25;i++)await Promise.resolve()}
function type(s){txt.value=s;txt.dispatchEvent({type:"input"})}
function pressEsc(target){
  target=target||document.activeElement;
  var e={
    key:"Escape",keyCode:27,target:target,isComposing:false,repeat:false,
    defaultPrevented:false,_stop:false,_stopImm:false,
    preventDefault:function(){this.defaultPrevented=true},
    stopPropagation:function(){this._stop=true},
    stopImmediatePropagation:function(){this._stop=true;this._stopImm=true}
  };
  function fire(list,cap){
    for(var i=0;i<list.length;i++){
      if(list[i].cap!==cap)continue;
      list[i].fn(e);
      if(e._stopImm)return;
    }
  }
  fire(winEv.keydown||[],true);
  if(!e._stop)fire(docEv.keydown||[],true);
  if(!e._stop)fire(docEv.keydown||[],false);
  if(!e._stop)fire(winEv.keydown||[],false);
  return e;
}
"""


@unittest.skipUnless(shutil.which("node"), "没有 node")
class TestEscCancelFrontend(unittest.TestCase):
    def run_js(self, body):
        script = JS_ENV + EXT_JS + CTL_JS + INP_JS + ESC_JS + REW_JS
        script += KEYS_JS.removeprefix("<script>").removesuffix("</script>")
        script += "\nmounts.forEach(function(m){m()});\n"
        script += "(async function(){" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(res.returncode, 0, res.stderr)
        return json.loads(res.stdout)

    def test_esc_while_send_in_flight_waits_and_stops(self):
        got = self.run_js("""
            LAST.status="空闲";
            type("刚发的话");form.requestSubmit();await flush();
            pressEsc(txt);await flush();
            var noteWhile=say.textContent, before=calls.map(x=>x.url);
            sendDef.resolve(resp(true,"已投递"));await flush();await flush();
            console.log(JSON.stringify({noteWhile:noteWhile,before:before,after:calls.map(x=>x.url),noteAfter:say.textContent}));
        """)
        self.assertIn("停止", got["noteWhile"], got)
        self.assertEqual(got["before"], ["/s/pane/send"], got)
        self.assertEqual(got["after"], ["/s/pane/send", "/s/pane/stop", "/s/pane/undo", "/s/pane/send-dismiss"], got)  # 停下、取回、再收口旧记录
        self.assertIn("已停止", got["noteAfter"], got)

    def test_esc_during_upload_cancels_before_send(self):
        got = self.run_js("""
            LAST.status="空闲";
            upDeferred=deferred();
            atts=[{f:{name:"a.png",type:"image/png"},url:""}];
            type("带图消息");form.requestSubmit();await flush();
            pressEsc(txt);await flush();
            upDeferred.resolve(["/tmp/a.png"]);await flush();await flush();
            console.log(JSON.stringify({calls:calls.map(x=>x.url),txt:txt.value,note:say.textContent}));
        """)
        self.assertEqual(got["calls"], [], got)
        self.assertEqual(got["txt"], "带图消息", got)
        self.assertIn("已取消发送", got["note"], got)

    def test_esc_right_after_send_202_before_feed_updates_still_stops(self):
        got = self.run_js("""
            LAST.status="空闲";
            type("刚发完");form.requestSubmit();
            sendDef.resolve(resp(true,"已投递"));await flush();
            now+=500;
            pressEsc(txt);await flush();
            console.log(JSON.stringify({calls:calls.map(x=>x.url),note:say.textContent}));
        """)
        self.assertEqual(got["calls"], ["/s/pane/send", "/s/pane/stop", "/s/pane/undo", "/s/pane/send-dismiss"], got)

    def test_esc_outside_textarea_interrupts_running_session(self):
        got = self.run_js("""
            LAST.status="在跑";
            document.activeElement=submitBtn;
            pressEsc(submitBtn);await flush();
            console.log(JSON.stringify({calls:calls.map(x=>x.url),note:say.textContent,polls:polls}));
        """)
        self.assertEqual(got["calls"], ["/s/pane/stop"], got)
        self.assertGreaterEqual(got["polls"], 1, got)

    def test_esc_outside_textarea_closes_cfm_first_without_stopping(self):
        got = self.run_js("""
            LAST.status="在跑";
            cfm.hidden=false;
            document.activeElement=cfmOk;
            pressEsc(cfmOk);await flush();
            console.log(JSON.stringify({hidden:cfm.hidden,calls:calls.map(x=>x.url)}));
        """)
        self.assertTrue(got["hidden"], got)
        self.assertEqual(got["calls"], [], got)

    def test_rwInterrupt_success_triggers_poll(self):
        got = self.run_js("""
            LAST.status="在跑";
            pressEsc(txt);await flush();
            console.log(JSON.stringify({calls:calls.map(x=>x.url),polls:polls}));
        """)
        self.assertEqual(got["calls"], ["/s/pane/stop"], got)
        self.assertGreaterEqual(got["polls"], 1, got)

    def test_poll_does_not_synchronously_wipe_last_status(self):
        """mirror_sessions_ui.py 的 poll() 发出全量请求期间保留 LAST.status，回包后全量替换。"""
        self.assertNotIn('function poll(){clearTimeout(timer);TOK="";LAST={};loop()}', SESSIONS_JS)
        # 抽真实 feedState/poll/loop 片段跑一次真实运行时序校验
        import re
        m = re.search(r'(var TOK="",LAST=\{\}[\s\S]*?function poll\(\)\{[^\n]+\})', SESSIONS_JS)
        self.assertIsNotNone(m)
        snippet = m.group(1)
        script = r"""
        var window={},document={hidden:false},c={},P="pane",FEED="/s/pane/m",hooks=[],pending=null;
        function setTimeout(){return 1}function clearTimeout(){}
        function fetch(u){return new Promise(function(res){pending=res})}
        """ + snippet + r"""
        LAST={status:"在跑",old_field:1};TOK="t1";
        poll();
        var during=LAST.status;
        pending({ok:true,json:function(){return Promise.resolve({tok:"t2",status:"空闲"})}});
        Promise.resolve().then(()=>Promise.resolve()).then(()=>Promise.resolve()).then(function(){
          console.log(JSON.stringify({during:during,after:LAST.status,hasOld:("old_field" in LAST)}));
        });
        """
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        self.assertEqual(got, {"during": "在跑", "after": "空闲", "hasOld": False})

    def test_esc_with_earlier_overlay_no_preventDefault_does_not_stop(self):
        """早于 REW_JS 的弹层（如 #wl / matopen）关弹层不调 preventDefault，同一 Esc 绝不误停运行中会话。"""
        got = self.run_js("""
            LAST.status="在跑";
            wlBox.hidden=false;
            docEv.keydown.unshift({fn:function(e){if(e.key==="Escape")wlBox.hidden=true},cap:false});
            document.activeElement=document.body;
            pressEsc(document.body);await flush();
            console.log(JSON.stringify({wlHidden:wlBox.hidden,calls:calls.map(x=>x.url)}));
        """)
        self.assertTrue(got["wlHidden"], got)
        self.assertEqual(got["calls"], [], got)

    def test_esc_with_later_overlays_stg_or_tbctx_does_not_stop(self):
        """晚于 REW_JS 的弹层（#stg / .tbctx / matopen）开着时，Esc 不误触发 /stop。"""
        got = self.run_js("""
            LAST.status="在跑";
            document.activeElement=document.body;
            stgBox.hidden=false;pressEsc(document.body);await flush();stgBox.hidden=true;
            tbCtxOpen=true;pressEsc(document.body);await flush();tbCtxOpen=false;
            document.body.classList.add("matopen");pressEsc(document.body);await flush();document.body.classList.remove("matopen");
            console.log(JSON.stringify({calls:calls.map(x=>x.url)}));
        """)
        self.assertEqual(got["calls"], [], got)

    def test_concurrent_sends_same_pane_and_cross_pane_not_clobbered(self):
        """同会话连发两条上传中，或切到 B 会话发后再切回 A 按 Esc，互不覆盖。"""
        got = self.run_js("""
            LAST.status="空闲";
            var u1=deferred(),u2=deferred();upQueue=[u1,u2];
            atts=[{f:{name:"a.png",type:"image/png"},url:""}];
            type("A消息");form.requestSubmit();await flush();
            // 切到 paneB 再发一条上传中
            P="paneB";c.dataset.sendPane="paneB";c.dataset.sendIdentity="ident-B";c.dataset.sendSid="sid-B";
            atts=[{f:{name:"b.png",type:"image/png"},url:""}];
            type("B消息");form.requestSubmit();await flush();
            // 切回 pane 取消 A 的上传，不影响 B
            P="pane";c.dataset.sendPane="pane";c.dataset.sendIdentity="ident-1";c.dataset.sendSid="sid-1";
            pressEsc(txt);await flush();
            u1.resolve(["/tmp/a.png"]);u2.resolve(["/tmp/b.png"]);await flush();await flush();
            console.log(JSON.stringify({calls:calls.map(x=>x.url),txt:txt.value}));
        """)
        self.assertEqual(got["calls"], ["/s/paneB/send"], got)
        self.assertEqual(got["txt"], "A消息", got)

    def test_double_esc_while_send_in_flight_stops_once_then_opens_rewind(self):
        """发送在途时 400ms 内双击 Esc：等 send 202 后只打断一次，再打开 rewind。"""
        got = self.run_js("""
            LAST.status="空闲";
            type("刚发的话");form.requestSubmit();await flush();
            pressEsc(txt);now+=150;pressEsc(txt);await flush();
            sendDef.resolve(resp(true,"已投递"));await flush();await flush();
            console.log(JSON.stringify({calls:calls.map(x=>({u:x.url,op:x.body&&x.body.op||null}))}));
        """)
        self.assertEqual(got["calls"], [
            {"u": "/s/pane/send", "op": None},
            {"u": "/s/pane/stop", "op": None},
            {"u": "/s/pane/undo", "op": None},
            {"u": "/s/pane/rewind", "op": "open"},
            {"u": "/s/pane/send-dismiss", "op": None},
        ], got)

    def test_double_esc_with_draft_clears_input_and_saves_to_history(self):
        """输入框有字时 400ms 内双击 Esc：清空输入框并存入网页历史（↑ 可取回），不开 rewind。"""
        got = self.run_js("""
            LAST.status="空闲";
            inH[P]=["之前的话"];
            type("未发草稿");
            pressEsc(txt);now+=150;pressEsc(txt);await flush();
            console.log(JSON.stringify({txt:txt.value,hist:inH[P],note:say.textContent,calls:calls.map(x=>x.url)}));
        """)
        self.assertEqual(got["txt"], "", got)
        self.assertEqual(got["hist"], ["之前的话", "未发草稿"], got)
        self.assertIn("已清空", got["note"], got)
        self.assertEqual(got["calls"], [], got)

    def test_double_esc_outside_textarea_opens_rewind_when_no_overlay(self):
        """焦点不在输入框且无弹层时，400ms 内双击 Esc 也能打开 rewind。"""
        got = self.run_js("""
            LAST.status="空闲";
            document.activeElement=document.body;
            pressEsc(document.body);now+=150;pressEsc(document.body);await flush();
            console.log(JSON.stringify({calls:calls.map(x=>({u:x.url,op:x.body&&x.body.op||null}))}));
        """)
        self.assertEqual(got["calls"], [{"u": "/s/pane/rewind", "op": "open"}], got)

    def test_esc_closing_overlay_then_quick_esc_does_not_trigger_double_esc(self):
        """第一下 Esc 关弹层、紧接着 150ms 内第二下 Esc 不应被误判为双击打开 rewind。"""
        got = self.run_js("""
            LAST.status="空闲";
            wlBox.hidden=false;
            docEv.keydown.unshift({fn:function(e){if(e.key==="Escape")wlBox.hidden=true},cap:false});
            document.activeElement=document.body;
            pressEsc(document.body);now+=150;pressEsc(document.body);await flush();
            console.log(JSON.stringify({calls:calls.map(x=>x.url)}));
        """)
        self.assertEqual(got["calls"], [], got)

    def test_real_post_then_esc_stops_and_reclaims_that_message(self):
        """真 POST_JS 联动：投递成功后按 Esc，停止 + 取回的都是刚发的这条，原文回输入框。"""
        got = self.run_js("""
            LAST.status="空闲";
            type("真链路的话");form.requestSubmit();await flush();
            sendDef.resolve(resp(true,"已投递"));await flush();await flush();
            var sentCalls=calls.map(x=>x.url).slice();
            LAST.status="在跑";
            pressEsc(txt);await flush();await flush();await flush();
            console.log(JSON.stringify({sentCalls:sentCalls,calls:calls.map(x=>({u:x.url,b:x.body})),
              txt:txt.value,note:say.textContent}));
        """)
        self.assertEqual(got["sentCalls"], ["/s/pane/send"], got)
        self.assertEqual([c["u"] for c in got["calls"]], ["/s/pane/send", "/s/pane/stop", "/s/pane/undo", "/s/pane/send-dismiss"], got)
        undo = [c for c in got["calls"] if c["u"].endswith("/undo")][0]
        self.assertEqual(undo["b"], {"text": "真链路的话", "claimed": True}, got)
        self.assertEqual(got["txt"], "真链路的话", got)

    def test_real_post_cancelled_upload_leaves_no_candidate(self):
        """上传阶段就被取消：终端没收到任何东西，不该再留「取回原话」入口，也不许打 undo。"""
        got = self.run_js("""
            LAST.status="空闲";
            upDeferred=deferred();
            atts=[{f:{name:"a.png",type:"image/png"},url:""}];
            type("带图消息");form.requestSubmit();await flush();
            pressEsc(txt);await flush();
            upDeferred.resolve(["/tmp/a.png"]);await flush();await flush();
            now+=600;  // 跳过 400ms 双按窗口，模拟「另一个任务」的独立一下 Esc
            LAST.status="在跑";pressEsc(txt);await flush();await flush();  // 上传被取消：终端没收到东西，再按也不许打 undo
            var btn=(document.body.children||[]).filter(function(b){return b.textContent==="取回原话"})[0]||null;
            console.log(JSON.stringify({calls:calls.map(x=>x.url),txt:txt.value,btn:!!btn,note:say.textContent}));
        """)
        # 上传阶段就取消：没有可取回的候选；后面独立的一下 Esc 只做正常打断，不许带 undo
        self.assertEqual(got["calls"], ["/s/pane/stop"], got)
        self.assertEqual(got["txt"], "带图消息", got)
        self.assertFalse(got["btn"], got)


if __name__ == "__main__":
    unittest.main()
