"""桌面文本输入复用发送流程，但不恢复 Claude/终端控制能力。"""
import json
import shutil
import subprocess
import unittest
import tower_app.features.web.chat.mirror_panel as _docs_panel
from unittest import mock

from tests.test_mirror_codex_routes import PANE
from tests.test_mirror_esc_ui_state import DOM
import tower_app.features.web.chat.mirror_chat_view as chat
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
from tower_app.features.web.chat.mirror_ui_input import INP_JS
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS
from tower_app.features.web.chat.mirror_ui_rewind import REW_JS
from tower_app.features.web.chat.mirror_ui_mode import MODE_JS
from tests.test_mirror_git_ui import Tags


class TestDesktopComposer(unittest.TestCase):
    def render(self, ring=None, **kw):
        pane = dict(PANE, send_supported=True, can_send=True, can_stop=False, can_attach=True,
                    send_mode="start", send_reason="")
        pane.update(kw)
        data = dict(msgs=[], matdot=False, hasdoc=False, docbody="", ring=ring or {},
                    git=None, bgrun=None, subs=None, mat="", codex="")
        with mock.patch.object(chat, "transcript_path", return_value=None), \
                mock.patch.object(_docs_panel, "buttons", return_value=""), \
                mock.patch.object(_docs_panel, "sheet", return_value=""):
            return chat.render(pane, "token", data)

    def test_supported_desktop_reuses_shared_say_and_mounting_points(self):
        out = self.render()
        for part in ('id="say"', 'id="txt"', 'data-codex="1"', 'id="stbar"', 'id="plus"',
                     'id="fil"', 'id="appr"', 'id="gitbar"', 'id="ctxr"', 'id="cfm"'):
            self.assertIn(part, out)
        for part in ('Mac 上打开会话',):
            self.assertNotIn(part, out)
        self.assertIn("hidden", Tags(out).tags["stop"])
        self.assertIn("hidden", Tags(out).tags["bgrun"])

    def test_running_desktop_can_append_and_stop_with_native_help(self):
        out = self.render(can_send=True, can_stop=True, send_mode="append")
        tags = Tags(out).tags
        self.assertNotIn("hidden", tags["stop"])
        self.assertEqual(tags["say"]["data-send-mode"], "append")
        self.assertNotIn("发一个 Esc", out)
        self.assertIn("Codex", out)

    def test_codex_first_screen_serializes_ring_for_desktop_and_herdr(self):
        card = dict(pct=50, used=142000, win=272000, model="GPT-6.1-Sol", effort="high",
                    seven=dict(pct=37, left="2h"), git=dict(text="feature/current"))
        for source in ("desktop", "herdr"):
            out = self.render(ring=card, source=source, readonly=source == "desktop")
            self.assertEqual(json.loads(Tags(out).tags["ctxr"]["data-d"]), card)

    def test_busy_keeps_editable_composer_and_reason(self):
        out = self.render(can_send=False, send_reason="Codex 正在运行，请稍后发送")
        self.assertIn('data-can-send="0"', out)
        self.assertIn("正在运行", out)
        self.assertIn('type="submit" disabled', out)
        self.assertNotIn('<textarea disabled', out)

    def test_unsupported_desktop_stays_readonly(self):
        out = self.render(send_supported=False, can_send=False)
        self.assertNotIn('id="say"', out)
        self.assertIn("只读", out)
        self.assertIn('id="stbar"', out)

    def test_existing_terminal_composer_and_controls_unchanged(self):
        out = self.render(readonly=False, source="herdr", agent="claude")
        self.assertIn('id="say"', out)
        self.assertIn('id="stop"', out)
        self.assertIn('id="plus"', out)
        self.assertNotIn('data-codex="1"', out)


def send_headers(state):
    """真实契约：mirror_send_receipts 会在响应上带 X-Send-Id / X-Send-State。"""
    return ('{status:409,ok:false,headers:{get:k=>k==="X-Send-State"?"' + state
            + '":k==="X-Send-Id"?"request-00000001":null}}')


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestDesktopSendState(unittest.TestCase):
    def run_js(self, body):
        setup = DOM + '\nvar FEED="/s/pane/m",HREV="",HGEN=0,moreOld=true,loading=false,unseen=0;function sync(){}function keepK(){return P+"|"}form.dataset.codex="1";form.dataset.canSend="1";form.dataset.canAttach="1";form.dataset.sendReason="";'
        setup += '''
var originalEl=el;el=function(cls){var x=originalEl(cls);x.setAttribute=function(k,v){x[k]=v};x.insertBefore=function(a,b){x.children.splice(x.children.indexOf(b),0,a)};return x};
form.parentNode={insertBefore:function(){}};
var extraNodes={gitbar:el()},originalDollar=$;$=function(id){return extraNodes[id]||originalDollar(id)};
var originalFetch=fetch;fetch=function(url,opts){if(!opts||!opts.body){return Promise.resolve({ok:true,json:()=>Promise.resolve({items:[],h:[]})})}return originalFetch(url,opts)};
'''
        script = setup + EXT_JS + INP_JS + ESC_JS + REW_JS + MODE_JS
        script += '\nmounts.forEach(fn=>fn());\n(async function(){' + body + '})().catch(e=>{console.error(e);process.exit(1)});'
        got = subprocess.run(["node", "-e", script], text=True, capture_output=True, timeout=10)
        self.assertEqual(got.returncode, 0, got.stderr)
        return json.loads(got.stdout)

    def test_steward_topic_drafts_and_reference_stay_in_their_record(self):
        got = self.run_js('''type("普通草稿");var ordinary=dk();
window.frameElement={stTopic:{key:"bk:123",identity:"fixture-identity",reference:"餐饮 140 元"}};
type("有重复吗");var first=dk();window.frameElement.stTopic.key="bk:456";
var other=dk();window.frameElement.stTopic.key="bk:123";
window.frameElement.stTopic.identity="changed";form.requestSubmit();var blocked=calls.length;
window.frameElement.stTopic.identity="fixture-identity";form.requestSubmit();await flush();
console.log(JSON.stringify([saved[ordinary],first!==other,blocked,calls.length,calls[0].body.text]));''')
        self.assertEqual(got, ['普通草稿', True, 0, 1, '餐饮 140 元\n有重复吗'])

    def test_topic_rejection_restores_only_the_question_in_its_draft(self):
        got = self.run_js('''type("普通草稿");var ordinary=dk();
window.frameElement={stTopic:{key:"bk:123",identity:"fixture-identity",reference:"餐饮 140 元"}};
type("有重复吗");form.requestSubmit();window.frameElement.stTopic.reference="";
send.resolve(Object.assign(response(false,"正在运行"),{status:409}));await flush();
var restored=[saved[ordinary],saved[dk()],txt.value];form.requestSubmit();await flush();
console.log(JSON.stringify([restored,calls.at(-1).body.text]));''')
        self.assertEqual(got, [['普通草稿', '有重复吗', '有重复吗'], '有重复吗'])

    def test_pending_recovery_cannot_cross_topic_boundaries(self):
        got = self.run_js('''var ordinary=scReserve("普通",[]);
window.frameElement={stTopic:{key:"bk:1",identity:"fixture-identity",reference:""}};
var first=scReserve("第一笔",[]);first.state="rejected";scUpdate(first,{state:"rejected"});
window.frameElement.stTopic.key="bk:2";scFeed({});scRestore(first);scRestore(ordinary);
var second=[bubbles.length,txt.value];window.frameElement=null;scRestore(first);scFeed({});
console.log(JSON.stringify([second,txt.value,bubbles.length,bubbles[0]._sc.id===ordinary.id]));''')
        self.assertEqual(got, [[0, ''], '', 1, True])

    def test_full_topic_does_not_lock_the_ordinary_composer(self):
        got = self.run_js('''window.frameElement={stTopic:{key:"bk:1",identity:"fixture-identity"}};
for(var index=0;index<20;index++)scReserve("问题"+index,[]);
var full=!scReserve("超额",[]);window.frameElement=null;
var ordinary=!!scReserve("普通",[]);window.frameElement={stTopic:{key:"bk:2",identity:"fixture-identity"}};
console.log(JSON.stringify([full,ordinary,!!scReserve("第二笔",[]),scRead(scIdentity()).length]));''')
        self.assertEqual(got, [True, True, True, 22])

    def test_busy_draft_is_kept_and_idle_feed_enables_send(self):
        got = self.run_js('''type("保留草稿");cxSendState({can_send:false,send_supported:true,send_reason:"正在运行"});
form.requestSubmit();var busy=[txt.value,button.disabled,calls.length,say.textContent];
cxSendState({can_send:true,send_supported:true,send_reason:""});
console.log(JSON.stringify([busy,txt.value,button.disabled,saved[scDraftKey("pane")]]));''')
        self.assertEqual(got, [["保留草稿", True, 0, "正在运行"], "保留草稿", False, "保留草稿"])

    def test_rejected_send_restores_draft_without_overwriting_new_edits(self):
        got = self.run_js('''type("原句");form.requestSubmit();send.resolve(Object.assign(response(false,"正在运行"),{status:409}));await flush();
console.log(JSON.stringify([txt.value,saved[scDraftKey("pane")],say.textContent]));''')
        self.assertEqual(got[:2], ["原句", "原句"])
        self.assertNotIn("已提交", got[2])

    def test_known_rejection_has_one_resubmit_path_without_duplicate_bubble(self):
        got = self.run_js('''type("原句");form.requestSubmit();send.resolve(Object.assign(response(false,"正在运行"),{status:409}));await flush();
var rejected=[txt.value,bubbles.length];send=deferred();form.requestSubmit();send.resolve(response(true,"已提交"));await flush();
console.log(JSON.stringify([rejected,txt.value,saved[scDraftKey("pane")]||"",bubbles.length,calls.length,status()]));''')
        self.assertEqual(got[:5], [["原句", 0], "", "", 1, 2])
        self.assertEqual(got[5], "已投递终端·待确认（非终端提交回执）")

    def test_rejection_does_not_overwrite_new_edits(self):
        got = self.run_js('''type("原句");form.requestSubmit();type("新编辑");send.resolve(Object.assign(response(false,"正在运行"),{status:409}));await flush();
var st=bubbles[0]&&bubbles[0].querySelector(".pst");console.log(JSON.stringify([txt.value,saved[scDraftKey("pane")],
bubbles[0]&&bubbles[0].firstChild.textContent,st&&st.textContent,st&&st.children.length]));''')
        # 草稿位被新输入占用：新输入一字不动，原句留在待确认卡（有「恢复草稿」可手动取回）
        self.assertEqual(got[:3], ["新编辑", "新编辑", "原句"])
        self.assertIn("未发送", got[3])
        self.assertEqual(got[4], 1)

    def test_away_rejection_restores_only_original_pane_draft(self):
        got = self.run_js('''type("原句");form.requestSubmit();P="other";type("另一条草稿");say.textContent="另一会话状态";
send.resolve(Object.assign(response(false,"正在运行"),{status:409}));await flush();
var away=[txt.value,say.textContent,saved[scDraftKey("pane")],saved[scDraftKey("other")]];
P="pane";txt.value="";mounts[0]();console.log(JSON.stringify([away,txt.value,calls.length]));''')
        self.assertEqual(got, [["另一条草稿", "另一会话状态", "原句", "另一条草稿"], "原句", 1])

    def test_retained_rejected_text_does_not_capture_later_transcript_match(self):
        got = self.run_js('''type("原句");form.requestSubmit();type("新编辑");send.resolve(Object.assign(response(false,"正在运行"),{status:409}));await flush();
var originalQuery=c.querySelectorAll;c.querySelectorAll=function(q){return originalQuery(q).filter(x=>q.indexOf("[data-id]")<0||!!x.dataset.id)};
rwReconcile([]);
send=deferred();type("原句");form.requestSubmit();send.resolve(response(true,"已提交"));await flush();
swap({html:'<div data-id="real" data-raw="原句"></div>'});
rwReconcile([{id:"real"}]);
var rejected=bubbles.find(x=>x.classList.contains("err"));
console.log(JSON.stringify([rejected&&rejected.firstChild.textContent,rejected&&rejected.querySelector(".pst").textContent,
c.querySelectorAll(".pend").length,bubbles.filter(x=>x.dataset.id==="real").length]));''')
        # 被拒绝的原句既不并进 canonical 对话，也不被后来的同文消息收掉
        # 同文的新消息只收自己那条待确认；被拒的原文留着并仍写「未发送」，绝不并进对话
        self.assertEqual(got[0], "原句")
        self.assertIn("未发送", got[1])
        self.assertEqual(got[2], 2)

    def test_away_unknown_is_shown_when_returning_without_wrong_pane_notice(self):
        got = self.run_js('''type("原句");form.requestSubmit();P="other";type("另一条草稿");say.textContent="另一会话状态";
send.resolve(Object.assign(response(false,"无法确认"),{status:504}));await flush();var away=[txt.value,say.textContent];
P="pane";txt.value="";mounts[0]();console.log(JSON.stringify([away,say.textContent,calls.length]));''')
        self.assertEqual(got[0], ["另一条草稿", "另一会话状态"])
        self.assertIn("可能已送达", got[1])
        self.assertEqual(got[2], 1)

    def test_append_stop_and_idle_capabilities_keep_draft(self):
        got = self.run_js('''type("待补充草稿");cxSendState({can_send:true,can_stop:true,can_attach:true,send_mode:"append"});
var active=[form.dataset.canStop,form.dataset.sendMode,button.disabled,txt.value];
cxSendState({can_send:true,can_stop:false,can_attach:true,send_mode:"start"});
console.log(JSON.stringify([active,form.dataset.canStop,form.dataset.sendMode,txt.value]));''')
        self.assertEqual(got, [["1", "append", False, "待补充草稿"], "0", "start", "待补充草稿"])

    def test_uploaded_paths_use_typed_desktop_body(self):
        got = self.run_js('''up=()=>Promise.resolve(["/tmp/owned.png","/tmp/owned.pdf"]);type("看附件");form.requestSubmit();
send.resolve(response(true,"已提交"));await flush();console.log(JSON.stringify(calls));''')
        self.assertEqual(got, [{"url": "/s/pane/send", "body": {"text": "看附件", "files": ["/tmp/owned.png", "/tmp/owned.pdf"]}}])

    def test_owned_approval_token_is_preserved_without_changing_old_shape(self):
        got = self.run_js('''apprEl.dataset.k=JSON.stringify({q:"命令审批",approval_token:"exact-token"});choose(1);await flush();
console.log(JSON.stringify(calls));''')
        self.assertEqual(got, [{"url": "/s/pane/choose", "body": {"n": 1, "approval_token": "exact-token"}}])

    def test_legacy_approval_without_token_keeps_original_body(self):
        got = self.run_js('''apprEl.dataset.k=JSON.stringify({q:"确认"});choose(2);await flush();console.log(JSON.stringify(calls));''')
        self.assertEqual(got, [{"url": "/s/pane/choose", "body": {"n": 2}}])

    def test_desktop_history_uses_common_input_navigation(self):
        got = self.run_js('''inGet=()=>Promise.resolve({h:["历史消息"]});inNav(true);await flush();console.log(JSON.stringify([txt.value,calls]));''')
        self.assertEqual(got, ["历史消息", []])

    def test_upload_failure_restores_text_and_files_without_unknown_delivery(self):
        got = self.run_js('''URL={createObjectURL:()=>"blob:new",revokeObjectURL:()=>{}};cards=()=>{};
atts=[{f:{name:"图片.png",type:"image/png"},url:"blob:old"}];take=function(){var it=atts;atts=[];return it};
up=()=>Promise.reject(new Error("上传失败"));type("看图片");form.requestSubmit();await flush();
console.log(JSON.stringify([txt.value,atts.map(x=>x.f.name),calls.length,say.textContent,bubbles.length,cxUnknown(P)]));''')
        self.assertEqual(got[:3], ["看图片", ["图片.png"], 0])
        self.assertIn("未发送", got[3])
        self.assertEqual(got[4:], [0, False])

    def test_duplicate_409_with_unknown_state_is_not_treated_as_unsent(self):
        """服务端 409 带 X-Send-State=unknown：上一次结果不明，不得放回原文、不得说「未发送」。"""
        for hdr in ('unknown', 'requesting'):
            with self.subTest(state=hdr):
                got = self.run_js('type("原句");form.requestSubmit();'
                                  'send.resolve(Object.assign(response(false,"重复请求，未再次投递；请核对会话"),'
                                  + send_headers(hdr) + '));await flush();'
                                  'var r=scAll(P)[0]||{};'
                                  'console.log(JSON.stringify([txt.value,atts.length,say.textContent,r.state,calls.length,bubbles.length]));')
                self.assertEqual(got[:2], ['', 0])
                self.assertIn('可能已送达', got[2])
                self.assertNotIn('未发送', got[2])
                self.assertEqual(got[3:], ['unknown', 1, 1])

    def test_202_with_unknown_state_is_not_reported_as_delivered(self):
        """HTTP 202 但服务端说状态未确认：不能按 202 假成功。"""
        got = self.run_js('type("原句");form.requestSubmit();'
                          'send.resolve(Object.assign(response(true,"已提交"),' + send_headers('unknown') + '));await flush();'
                          'var r=scAll(P)[0]||{};console.log(JSON.stringify([r.state,say.textContent,txt.value,calls.length]));')
        self.assertEqual(got[0], 'unknown')
        self.assertIn('可能已送达', got[1])
        self.assertEqual(got[2:], ['', 1])

    def test_server_header_wins_over_http_status_both_ways(self):
        """头非空时以头为准：409+delivered 不恢复原文；头为空才按 HTTP 推断（4xx 仍是确定未发送）。"""
        got = self.run_js('type("原句");form.requestSubmit();'
                          'send.resolve(Object.assign(response(false,"重复请求"),' + send_headers('delivered') + '));await flush();'
                          'var ok=[txt.value,scAll(P).map(function(r){return r.state})];'
                          'send=deferred();type("第二句");form.requestSubmit();'
                          'send.resolve(Object.assign(response(false,"正在运行"),{status:409}));await flush();'
                          'console.log(JSON.stringify([ok,txt.value,say.textContent.includes("未发送"),scAll(P).map(function(r){return r.state})]));')
        self.assertEqual(got[0], ['', ['delivered']])
        self.assertEqual(got[1:3], ['第二句', True])
        self.assertEqual(got[3], ['delivered'])

    def test_rejected_send_restores_image_attachment_with_fresh_blob_url(self):
        """take() 已 revoke 旧 blob；明确未发送时恢复附件必须重建图片 url，否则缩略图为空。"""
        got = self.run_js('var made=0,revoked=0,ups=0;'
                          'URL={createObjectURL:function(){return "blob:fresh"+(++made)},revokeObjectURL:function(){revoked++}};'
                          'cards=function(){};atts=[{f:{name:"图片.png",type:"image/png"},url:"blob:old"}];'
                          'take=function(){var it=atts;atts=[];it.forEach(function(a){URL.revokeObjectURL(a.url)});return it};'
                          'up=function(){ups++;return Promise.resolve(["/tmp/owned.png"])};type("原句");form.requestSubmit();'
                          'send.resolve(Object.assign(response(false,"正在运行"),{status:409}));await flush();'
                          'var once=[txt.value,atts.length,atts[0]&&atts[0].url,made,revoked,bubbles.length,calls.length];'
                          'send=deferred();form.requestSubmit();send.resolve(response(true,"已提交"));await flush();'
                          'console.log(JSON.stringify([once,atts.length,calls.length,calls[1]&&calls[1].body]));')
        self.assertEqual(got[0][:2], ['原句', 1])
        self.assertEqual(got[0][2], 'blob:fresh1')  # 图片 url 由恢复时重建，不是已 revoke 的旧 blob
        self.assertEqual(got[0][3], 1)  # 只重建一次，不产生重复副本
        self.assertEqual(got[0][4], 1)
        self.assertEqual(got[0][5:], [0, 1])
        # 恢复后能原样重发：附件仍是同一份（不产生重复副本），重发沿用同一文件
        self.assertEqual(got[1], 0)  # 重发时附件已被 take() 取走，输入栏不留副本
        self.assertEqual(got[2], 2)
        self.assertEqual(got[3], {'text': '原句', 'files': ['/tmp/owned.png']})

    def test_rejected_attachment_can_restore_without_overwriting_new_draft(self):
        got = self.run_js('''URL={createObjectURL:()=>"blob:new",revokeObjectURL:()=>{}};cards=()=>{};
atts=[{f:{name:"图片.png",type:"image/png"},url:"blob:old"}];take=function(){var it=atts;atts=[];return it};
up=()=>Promise.resolve(["/tmp/owned.png"]);type("原句");form.requestSubmit();type("新编辑");
send.resolve(Object.assign(response(false,"正在切换状态"),{status:409}));await flush();
var pst=bubbles[0].querySelector(".pst");
var restore=Array.from(pst.children[0].children).find(x=>x.textContent==="恢复草稿");restore.onclick();var kept=[txt.value,atts.length];
type("");restore.onclick();console.log(JSON.stringify([kept,txt.value,atts.map(x=>x.f.name),bubbles.length,calls.length]));''')
        self.assertEqual(got, [["新编辑", 0], "原句", ["图片.png"], 0, 1])


if __name__ == "__main__":
    unittest.main()
