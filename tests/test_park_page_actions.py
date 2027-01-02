"""停放页的恢复 / 删除 / 确认并关闭：不用 window.confirm（Tower.app 的 WKWebView 没实现它，
恒返回 false，按钮点了请求都发不出去），改成页面内确认层；取消零请求、确定才 POST 一次、
发请求期间确定键禁用、失败原因带状态码。用真实页面 JS 跑点击，不以源码字符串代替行为。"""
import json
import re
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.parking.mirror_park_page as pkpage  # noqa: E402
from tests import jsguard  # noqa: E402
from tests.test_mirror_park_page_view import ROW, TestPageScript, UID  # noqa: E402

USER_ROW = dict(ROW, status="awaiting_close", approval_kind="user", can_confirm=True,
                generation="g", body_sha256="hash", approval_note="交接文档已定稿，等你确认关闭")
ACTS = ("resume", "delete", "confirm")


def tap_row(action):
    """点某一行的动作按钮（data-pk-<action>）。"""
    return ('''var b=mk({dataset:{generation:"g",bodySha256:"hash"},disabled:false});
b.dataset["pk%s"]="%s";b.closest=function(){return {querySelector:function(){return b}}};
handlers.click({target:{closest:function(s){return s==="[data-pk-%s]"?b:null}}});
''' % (action.title(), UID, action))


def tap_box(sel):
    """点确认层里的某个按钮。"""
    return ('''var hit=mk({});
handlers.click({target:{closest:function(s){return s==="%s"?hit:null}}});
''' % sel)


class PageActionTest(TestPageScript):
    def js_state(self, body):
        return self.js(body + '''
var box=cfmBox;
out.hidden=box.hidden;out.action=box.attrs["data-action"];
out.title=box.q["[data-pk-cfm-title]"].textContent;out.text=box.q["[data-pk-cfm-text]"].textContent;
out.okLabel=box.q[".pk-ok"].textContent;out.okDisabled=box.q[".pk-ok"].disabled;
out.err=box.q["[data-pk-cfm-err]"].textContent;
out.posts=calls2.filter(function(c){return c.o&&c.o.method==="POST"}).length;''')

    def test_each_action_opens_the_layer_and_posts_nothing(self):
        words = {"resume": ("恢复", "原模型", "编号"),
                 "delete": ("删除", "交接文档", "停放记录", "不删除会话原始记录", "worktree", "不可撤销"),
                 "confirm": ("交接文档", "确认并关闭")}
        labels = {"resume": "确认恢复", "delete": "确认删除", "confirm": "确认关闭"}
        for action in ACTS:
            out = self.js_state('await tick();calls2.length=0;' + tap_row(action))
            self.assertFalse(out["hidden"], action)  # 层起来了，不再静默吞点击
            self.assertEqual(out["action"], action, action)
            self.assertEqual(out["posts"], 0, action)  # 还没确定就零请求
            for word in words[action]:
                self.assertIn(word, out["text"], action)
            self.assertTrue(out["title"], action)
            self.assertEqual(out["okLabel"], labels[action], action)  # 确定键按动作说清干什么
            self.assertFalse(out["okDisabled"], action)

    def test_unknown_action_opens_nothing(self):
        out = self.js_state('await tick();calls2.length=0;' + tap_row("rollback"))
        self.assertTrue(out["hidden"])
        self.assertEqual(out["posts"], 0)

    def test_cancel_and_escape_send_nothing(self):
        out = self.js('''
await tick();calls2.length=0;''' + tap_row("delete") + tap_box("#pk-confirm-park .pk-cancel") + '''
out.afterCancel=cfmBox.hidden;
''' + tap_row("delete") + '''
handlers.keydown({key:"Escape",isComposing:false,preventDefault:function(){}});
out.afterEsc=cfmBox.hidden;
out.posts=calls2.filter(function(c){return c.o&&c.o.method==="POST"}).length;''')
        self.assertTrue(out["afterCancel"])
        self.assertTrue(out["afterEsc"])
        self.assertEqual(out["posts"], 0)

    def test_confirm_click_posts_once_and_closes(self):
        out = self.js_state('''
await tick();calls2.length=0;replies=[];''' + tap_row("delete") + tap_box("#pk-confirm-park .pk-ok") + '''
await tick();await tick();await tick();''')
        self.assertTrue(out["hidden"])  # 成功就收层
        self.assertEqual(out["posts"], 1)
        calls = self.js('''
await tick();calls2.length=0;''' + tap_row("delete") + tap_box("#pk-confirm-park .pk-ok") + '''
await tick();await tick();await tick();
var c=calls2.filter(function(c){return c.o&&c.o.method==="POST"})[0];
out.url=c.u;out.body=c.o.body;out.tok=c.o.headers["X-Board-Token"];''')
        self.assertTrue(calls["url"].endswith("/delete"))
        self.assertEqual(json.loads(calls["body"]), {"confirm": True})
        self.assertEqual(calls["tok"], "TOK")

    def test_confirm_posts_current_generation_and_hash(self):
        out = self.js('''
await tick();calls2.length=0;''' + tap_row("confirm") + tap_box("#pk-confirm-park .pk-ok") + '''
await tick();await tick();await tick();
var c=calls2.filter(function(c){return c.o&&c.o.method==="POST"})[0];
out.url=c.u;out.body=c.o.body;''')
        self.assertTrue(out["url"].endswith("/confirm"))
        self.assertEqual(json.loads(out["body"]),
                         {"confirm": True, "generation": "g", "body_sha256": "hash"})

    def test_busy_blocks_double_click(self):
        out = self.js_state('''
await tick();calls2.length=0;
var never=new Promise(function(){});replies=[{ok:true,status:202,json:function(){return never}}];
''' + tap_row("delete") + tap_box("#pk-confirm-park .pk-ok") + '''
await tick();out.mid=cfmBox.q[".pk-ok"].disabled;out.midLabel=cfmBox.q[".pk-ok"].textContent;
''' + tap_box("#pk-confirm-park .pk-ok") + '''
await tick();''')
        self.assertTrue(out["mid"])  # 发请求期间禁用，防连点
        self.assertEqual(out["posts"], 1)
        self.assertFalse(out["hidden"])  # 没回来就不收层

    def test_error_takes_status_code_when_body_is_not_json(self):
        # 403 纯文本 bad token：r.json() 会抛 JSON 解析错，页面只能看到「Unexpected token」
        out = self.js_state('''
await tick();calls2.length=0;replies=[{ok:false,status:403,
json:function(){return Promise.reject(new SyntaxError("Unexpected token b"))},text:function(){return Promise.resolve("bad token")}}];
''' + tap_row("delete") + tap_box("#pk-confirm-park .pk-ok") + '''
await tick();await tick();await tick();''')
        self.assertIn("403", out["err"])
        self.assertNotIn("Unexpected token", out["err"])
        self.assertFalse(out["hidden"])  # 失败留在层里，能改了主意
        self.assertFalse(out["okDisabled"])  # 能再点一次
        self.assertEqual(out["okLabel"], "确认删除")

    def test_reason_from_json_body_wins(self):
        out = self.js_state('''
await tick();calls2.length=0;replies=[bad(409,{reason:"这条停放还没释放编号"})];
''' + tap_row("delete") + tap_box("#pk-confirm-park .pk-ok") + '''
await tick();await tick();await tick();''')
        self.assertEqual(out["err"], "这条停放还没释放编号")

    def test_resume_success_marks_row_waiting_for_manager(self):
        out = self.js('''
await tick();calls2.length=0;replies=[okJson({ok:true,status:"awaiting_manager"})];
''' + tap_row("resume") + tap_box("#pk-confirm-park .pk-ok") + '''
await tick();await tick();await tick();
out.err=errs["%s"].textContent;out.hidden=cfmBox.hidden;''' % UID)
        self.assertIn("交给总管", out["err"])  # 不冒充已恢复
        self.assertTrue(out["hidden"])

    def test_layer_survives_a_repaint(self):
        out = self.js_state('''
await tick();calls2.length=0;''' + tap_row("delete") + '''
replies=[okJson({total:0,html:"<p>重绘后的列表</p>"})];
handlers["refresh"]();await tick();await tick();await tick();
out.afterPaint=cfmBox.hidden;''')
        self.assertFalse(out["afterPaint"])  # 15 秒轮询整块换 innerHTML 也关不掉层


class StaticGuardTest(unittest.TestCase):
    def test_no_window_confirm_anywhere_in_generated_js(self):
        js = jsguard.scripts(pkpage.page([dict(USER_ROW)], "TOK"))
        self.assertTrue(js)
        for block in js:
            self.assertNotIn("window.confirm", block)
            self.assertIsNone(re.search(r"(?<![.\w$])confirm\s*\(", jsguard.strip(block)))

    def test_page_has_layer_html_with_two_buttons(self):
        h = pkpage.page([dict(USER_ROW)], "TOK")
        self.assertIn('id="pk-confirm-park"', h)
        self.assertNotIn("pk-confirm-park", h.split("</main>")[0].split('<div id="pk-list">')[1])
        self.assertIn('id="pk-confirm-park"', h.split("</main>", 1)[1])
        self.assertNotIn("pk-confirm-park", pkpage.fragment([dict(USER_ROW)]))
        layer = h.split('id="pk-confirm-park"', 1)[1].split("</main>", 1)[0]
        tag = re.search(r'<div[^>]*id="pk-confirm-park"[^>]*>', h).group(0)
        self.assertIn("hidden", tag)  # 默认收起，hidden 时不占布局
        self.assertIn("pk-cfm-park", tag)
        self.assertIn("pk-cancel", layer)
        self.assertIn("pk-ok", layer)
        self.assertIn("data-pk-cfm-text", layer)
        self.assertIn('role="dialog"', layer)
        self.assertIn("取消", layer)

    def test_js_passes_node_check(self):
        if not shutil.which("node"):
            raise unittest.SkipTest("no node")
        self.assertEqual(jsguard.check_syntax(jsguard.scripts(pkpage.JS)[0]), "")

    def test_restored_numberless_has_no_fake_number(self):
        html = pkpage.fragment([{'park_id': UID, 'status': 'restored',
            'restored': {'task_id': None, 'pane': 'w3J:p9', 'new_url': '/s/w3J:p9'}}])
        self.assertIn('无编号', html)
        self.assertNotIn('#?', html)

    def test_failed_but_prepared_row_hides_delete(self):
        html = pkpage.fragment([{'park_id': UID, 'status': 'failed', 'can_delete': False}])
        self.assertNotIn('data-pk-delete', html)
