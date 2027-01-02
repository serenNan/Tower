"""Codex 高级入口复用现有弹层，但使用本线程真实协议和审批 token。"""
import shutil
import unittest
import json

from tests import test_mirror_codex_compose as compose_tests
from tower_app.features.web.chat.mirror_ui_appr import APPR_JS


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestNativeFeatureUi(unittest.TestCase):
    run_js = compose_tests.TestDesktopSendState.run_js

    def test_permission_selection_is_explicit_and_current_stays_unknown(self):
        got = self.run_js('''mdSet({kind:"codex",mode:null,label:"权限配置（当前未知）",profiles:[{id:"safe",label:"安全配置"}]});
mdCycle();var label=mdB.textContent;mdBox.children.find(x=>x.className==="row").children[0].onclick();
undo.resolve(response(true,"已设置后续轮次"));await flush();console.log(JSON.stringify([label,calls]));''')
        self.assertIn("未知", got[0])
        self.assertEqual(got[1], [{"url": "/s/pane/mode", "body": {"profile_id": "safe"}}])

    def test_plan_selection_does_not_cycle_claude_permissions(self):
        got = self.run_js('''mdSet({kind:"codex",mode:null,label:"权限配置（当前未知）",profiles:[]});mdCycle();
var row=mdBox.children.find(x=>x.className==="row");row.children.find(x=>x.textContent.indexOf("计划模式")===0).onclick();
undo.resolve(response(true,"已设置"));await flush();console.log(JSON.stringify(calls));''')
        self.assertEqual(got, [{"url": "/s/pane/mode", "body": {"collaboration_mode": "plan"}}])

    def test_mode_response_after_navigation_does_not_touch_new_page(self):
        got = self.run_js('''mdSet({kind:"codex",mode:null,label:"未知",profiles:[{id:"safe",label:"安全"}]});mdCycle();
var oldBox=mdBox;mdBox.children.find(x=>x.className==="row").children[0].onclick();P="other";mdBox=null;say.textContent="另一会话";
undo.resolve(response(true,"已设置"));await flush();console.log(JSON.stringify([say.textContent,oldBox.hidden]));''')
        self.assertEqual(got, ["另一会话", True])

    def test_revert_picks_exact_turn_and_preserves_draft(self):
        # 现行流程：列表头已写明「不恢复文件」，点哪条就按该条 turn id 发 pick（后端直接回退），不再二次确认。
        done = json.dumps({"done": True, "label": "Restore conversation", "id": "owned-turn", "text": "目标轮"})
        got = self.run_js('''type("现有草稿");rwList({kind:"codex",items:[{id:"owned-turn",text:"目标轮",cur:false}],up:false});
var explanation=rwC.children.map(x=>x.textContent).join(" ");rwC.children.find(x=>x.className==="rwlist").children[0].onclick();
undo.resolve(response(true,''' + json.dumps(done) + '''));await flush();console.log(JSON.stringify([explanation,calls,txt.value,say.textContent]));''')
        self.assertIn("不恢复文件", got[0])
        self.assertEqual(got[1], [{"url": "/s/pane/rewind", "body": {"op": "pick", "id": "owned-turn"}}])
        self.assertEqual(got[2], "现有草稿")
        self.assertIn("已回退", got[3])

    def test_escape_calls_native_stop_without_claude_undo(self):
        got = self.run_js('''form.dataset.canStop="1";esc();
console.log(JSON.stringify(calls));''')
        self.assertEqual(got, [{"url": "/s/pane/stop", "body": {}}])  # 单 Esc 由 rewind 层打断走 /stop，不发 /undo

    def test_new_owned_token_is_not_hidden_by_old_answered_card_id(self):
        got = self.run_js('''var lastCard=null;appr=x=>{lastCard=x};apprEl.dataset.k=JSON.stringify({id:"reused-id",q:"旧审批",approval_token:"old"});
pick({answers:[[1]]});undo.resolve(response(true,"已回应"));await flush();
hooks[1]({appr:{id:"reused-id",q:"新审批",approval_token:"new"}});
console.log(JSON.stringify([lastCard,calls[0].body]));''')
        self.assertEqual(got[0]["approval_token"], "new")
        self.assertEqual(got[1], {"answers": [[1]], "approval_token": "old"})

    def test_owned_single_choice_clears_real_approval_renderer(self):
        got = self.run_js('eval(' + json.dumps(APPR_JS) + ''');globalThis.appr=appr;
apprEl.textContent="OLD APPROVAL";apprEl.dataset.k=JSON.stringify({id:"req",q:"命令审批",approval_token:"owned"});
choose(1);undo.resolve(response(true,"已回应"));await flush();var immediate=apprEl.textContent;
hooks[1]({appr:null});console.log(JSON.stringify([immediate,apprEl.textContent]));''')
        self.assertEqual(got, ["", ""])


if __name__ == "__main__":
    unittest.main()
