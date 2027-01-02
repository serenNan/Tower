"""分享期限重设、剩余时间、对话风格：存储、接口、访客数据裁剪、访客页脚本。"""
import json
import re
import shutil
import subprocess
import unittest
from unittest import mock

from tests import jsguard
from tests.test_share_sandbox import Base, FakeHandler
from tower_plugins.share import api, guest_feed, guest_page, guest_status, sandbox_http as sb, store, ui_modal

T0 = 1_000_000.0
MSGS = [{"id": "u", "html": '<div class="b me" data-id="u">你好</div>'}, {"id": "a", "html": '<div class="b ai" data-id="a">核过了</div>'},
        {"id": "p", "html": '<div class="b peer pline c1" data-id="p">别的会话来信</div>'}, {"id": "d", "html": '<div class="b done" data-id="d">用时 40 秒</div>'},
        {"id": "k", "html": '<div class="b thk" data-id="k">先想一想</div>'}, {"id": "t", "html": '<div class="b tg" data-id="t"><details class="tool">ls -la</details></div>'}]


class Case(Base):
    def share(self, **kw):
        return store.create_share("w1:p1", "claude:sid-1", "报价", kw.pop("mode", "interactive"), "direct", **kw)

    def get(self, token, sub="/s/m", feed=None):
        h = FakeHandler("GET", f"/share/{token}{sub}")
        h.feed = {**self.feed, "msgs": MSGS, "todo": {"items": ["内部步骤"]}, "act": {"k": "正在执行命令", "v": "ls"},
                  "ring": {"m": "模型名"}, "status_line": {"model": "模型名"}, **(feed or {})}
        sb.handle_get(h, sess=self.sess)
        return h.code, h.wfile.getvalue().decode(errors="replace"), h.out_headers


class Store(Case):
    def test_old_shares_map_from_show_tools(self):
        for shown, want in ((False, "std"), (True, "dev")):
            share, _ = self.share(show_tools=shown)
            self.assertEqual(guest_status.style_of(share), want)

    def test_style_drives_show_tools_and_back(self):
        share, _ = self.share(style="dev")
        self.assertEqual((share["style"], share["show_tools"]), ("dev", 1))
        share = store.update_share(share["id"], style="chat")
        self.assertEqual((share["style"], share["show_tools"]), ("chat", 0))
        self.assertEqual(guest_status.style_of(store.update_share(share["id"], show_tools=True)), "dev")
        with self.assertRaises(ValueError):
            store.update_share(share["id"], style="other")

    def test_renew_counts_from_now_and_keeps_the_link(self):
        share, tok = self.share(expires_hours=1, now=T0)
        self.assertIsNone(store.get_by_token(tok, T0 + 7200))
        self.assertEqual(store.renew(share["id"], 24, now=T0 + 7200)["expires_at"], T0 + 7200 + 86400)
        self.assertEqual(store.get_by_token(tok, T0 + 7300)["id"], share["id"])
        self.assertEqual(store.renew(share["id"], 0, now=T0 + 7200)["expires_at"], 0)

    def test_renew_never_revives_revoked_or_dead_sandbox(self):
        gone, _ = self.share()
        store.revoke_share(gone["id"])
        self.assertIsNone(store.renew(gone["id"], 24))
        box, _ = self.share(access="session", expires_hours=1, now=T0)
        self.assertIsNone(store.renew(box["id"], 24, now=T0 + 7200))
        self.assertIsNotNone(store.renew(box["id"], 24, now=T0 + 60))

    def test_reviving_turns_off_the_visitor_computer_link(self):
        share, _ = self.share(expires_hours=1, now=T0)
        with store._tx() as con:
            con.execute("UPDATE shares SET bridge=1")
        self.assertEqual(store.renew(share["id"], 1, now=T0 + 60)["bridge"], 1)  # 没过期只是延长：不动
        self.assertEqual(store.renew(share["id"], 1, now=T0 + 9999)["bridge"], 0)

    def test_reviving_is_refused_while_another_share_holds_a_visitor_computer(self):
        old, _ = self.share(expires_hours=1, now=T0)
        new, _ = self.share()
        with store._tx() as con:
            con.execute("UPDATE shares SET bridge=1 WHERE id=?", (new["id"],))
        self.assertEqual(api.update({"id": old["id"], "expires_hours": 24})[0], 409)
        self.assertFalse(store.is_active(store.get_by_id(old["id"])))
        self.assertEqual(api.update({"id": new["id"], "expires_hours": 24})[0], 200)  # 自己延长不受影响


class Api(Case):
    def test_update_expiry_even_when_expired(self):
        share, tok = self.share(expires_hours=1, now=T0)
        code, got = api.update({"id": share["id"], "expires_hours": 168})
        self.assertEqual(code, 200)
        self.assertIsNotNone(store.get_by_token(tok))
        self.assertEqual(got["share"]["style"], "std")

    def test_expired_share_accepts_nothing_but_expiry(self):
        share, _ = self.share(expires_hours=1, now=T0)
        self.assertEqual(api.update({"id": share["id"], "style": "dev"})[0], 404)
        self.assertEqual(api.update({"id": share["id"], "expires_hours": 1, "mode": "interactive"})[0], 400)
        for bad in (-1, True, "24", 9999, float("nan")):
            self.assertEqual(api.update({"id": share["id"], "expires_hours": bad})[0], 400, bad)

    def test_dead_sandbox_says_make_a_new_one(self):
        share, _ = self.share(access="session", expires_hours=1, now=T0)
        code, got = api.update({"id": share["id"], "expires_hours": 24})
        self.assertEqual(code, 409)
        self.assertIn("新建", got["error"])

    def test_renew_refused_when_the_session_is_gone(self):
        share, _ = self.share(expires_hours=1, now=T0)
        for pane in (None, {**self.pane, "sid": "other"}):
            self.assertEqual(api.update({"id": share["id"], "expires_hours": 24}, find_pane=lambda _: pane)[0], 409)
        self.assertEqual(api.update({"id": share["id"], "expires_hours": 24}, find_pane=lambda _: self.pane)[0], 200)

    def test_new_share_defaults_to_chat(self):
        with mock.patch.object(api, "sandbox_not_ready", return_value="没装"):
            code, got = api.create({"pane": "w1:p1"}, find_pane=lambda _: self.pane)
            self.assertEqual((code, got["share"]["style"], got["share"]["show_tools"]), (201, "chat", False))
            self.assertEqual(api.create({"pane": "w1:p1", "show_tools": True}, find_pane=lambda _: self.pane)[1]["share"]["style"], "dev")
            self.assertEqual(api.create({"pane": "w1:p1", "style": "x"}, find_pane=lambda _: self.pane)[0], 400)


class Feed(Case):
    def test_each_style_sends_only_its_own_level(self):
        want = {"chat": "ua", "std": "uad", "dev": "uapdkt"}
        for style, ids in want.items():
            _, tok = self.share(style=style)
            data = json.loads(self.get(tok)[1])
            self.assertEqual("".join(m["id"] for m in data["msgs"]), ids, style)
            self.assertEqual(data["share"]["style"], style)

    def test_chat_carries_no_task_model_or_step(self):
        _, tok = self.share(style="chat")
        body = self.get(tok)[1]
        for word in ("内部步骤", "模型名", "feat/x", "任务 ", "正在执行命令", "别的会话来信"):
            self.assertNotIn(word, body, word)
        self.assertEqual(self.get(tok, "/s/todo")[0], 403)
        self.assertEqual(self.get(tok, "/s/a/a012345/m")[0], 403)

    def test_tightening_while_a_poll_hangs_applies_to_that_reply(self):
        share, tok = self.share(style="dev")
        real = FakeHandler._get_session

        def slow(h, path, t):
            store.update_share(share["id"], style="chat")
            return real(h, path, t)
        with mock.patch.object(FakeHandler, "_get_session", slow):
            body = self.get(tok)[1]
        self.assertNotIn("ls -la", body)
        self.assertNotIn("先想一想", body)

    def test_revoked_while_a_poll_hangs_sends_nothing(self):
        share, tok = self.share(style="dev")

        def slow(h, path, t):
            store.revoke_share(share["id"])
            return h.reply(200, json.dumps(h.feed), "application/json")
        with mock.patch.object(FakeHandler, "_get_session", slow):
            code, body, _ = self.get(tok)
        self.assertEqual(code, 410)
        self.assertNotIn("核过了", body)

    def test_seconds_left(self):
        _, tok = self.share(expires_hours=2)
        self.assertAlmostEqual(json.loads(self.get(tok)[1])["share"]["left"], 7200, delta=5)
        _, tok = self.share(expires_hours=0)
        self.assertIsNone(json.loads(self.get(tok)[1])["share"]["left"])


class Leaks(Case):
    def test_other_sessions_letter_cannot_be_fetched_by_its_id(self):
        for style, want in (("chat", 404), ("std", 404), ("dev", 200)):
            _, tok = self.share(style=style)
            self.get(tok)
            for sub in ("/s/content?kind=text&ref=0123456789ab", "/s/img/0123456789ab/0"):
                self.assertEqual(self.get(tok, sub)[0], want, (style, sub))
            seen = [{"id": "0123456789ab", "html": '<div class="b ai" data-id="0123456789ab">长回答</div>'}]
            self.get(tok, "/s/m?before=ffffffffffff", {"msgs": seen})  # 翻旧页给过的，就能看全文和图
            self.assertEqual(self.get(tok, "/s/content?kind=text&ref=0123456789ab")[0], 200, style)
            self.assertEqual(self.get(tok, "/s/img/0123456789ab/0")[0], 200, style)

    def test_ids_are_read_back_once_after_a_restart(self):
        _, tok = self.share(style="chat")
        guest_feed.reset()
        seen = [{"id": "0123456789ab", "html": '<div class="b ai">长回答</div>'}]
        self.assertEqual(self.get(tok, "/s/content?kind=text&ref=0123456789ab", {"msgs": seen})[0], 200)

    def test_unknown_fields_never_reach_a_quiet_style(self):
        secret = {"mat": "<b>worktree-x</b>", "goals": '<div class="gc">内部任务</div>', "git": {"branch": "feat/x"}, "ring": {"git": {"branch": "feat/x"}},
                  "brand_new": {"note": "worktree-x"}, "crons": ["内部任务"], "appr": {"cmd": "rm x"}}
        for style in ("chat", "std"):
            _, tok = self.share(style=style)
            body = self.get(tok, feed=secret)[1]
            for word in ("worktree-x", "内部任务", "feat/x"):
                self.assertNotIn(word, body, (style, word))
            self.assertEqual("rm x" in body, style == "std", style)  # 标准＋直接操作的访客要能替主人点确认；纯聊天不给
        _, tok = self.share(style="dev")
        self.assertIn("内部任务", self.get(tok, feed=secret)[1])


class Expired(Case):
    def test_says_so_in_chinese_and_never_locks_the_visitor_out(self):
        share, tok = self.share(expires_hours=1, now=T0)
        for _ in range(8):
            code, body, head = self.get(tok, "")
        self.assertEqual(code, 410)
        self.assertIn("这条分享已过期", body)
        self.assertNotIn("报价", body)  # 标题也不给
        self.assertIn("text/html", head["Content-Type"])
        self.assertEqual(self.get(tok)[0], 410)
        store.renew(share["id"], 24)
        self.assertEqual(self.get(tok)[0], 200)

    def test_dead_sandbox_is_not_promised_to_come_back(self):
        _, tok = self.share(access="session", expires_hours=1, now=T0)
        body = self.get(tok, "")[1]
        self.assertIn("这条分享已过期", body)
        self.assertNotIn("自动恢复", body)

    def test_revoked_and_unknown_still_look_the_same(self):
        share, tok = self.share(expires_hours=1, now=T0)
        store.revoke_share(share["id"])
        self.assertEqual(self.get(tok, "")[:2], self.get("x" * 43, "")[:2])
        self.assertEqual(self.get(tok, "")[0], 404)


class Page(unittest.TestCase):
    def test_owner_modal(self):
        js = ui_modal.JS
        for text in ("改期限", "重新启用", "从现在起重新算", "30 天", "对话风格", "纯聊天", "标准", "程序员详细"):
            self.assertIn(text, js, text)
        self.assertNotIn("隐藏工具详情", js)
        self.assertEqual(jsguard.check_syntax(js), "")

    def test_rail_only_in_dev(self):
        css = guest_page.SHARE_SHELL_CSS + guest_status.CSS
        self.assertRegex(css, r"body:not\(\.sh-dev\)[^{]*#rail[^{]*\{display:none!important\}")
        self.assertNotRegex(css.split("{", 1)[0], r"#rail")
        base = {"mode": "readonly", "exec_policy": "direct", "paused": 0}
        self.assertIn("sh-dev", guest_page._body_class({**base, "style": "dev"}))
        self.assertIn("sh-chat", guest_page._body_class({**base, "style": "chat"}))

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_countdown_words(self):
        fn = re.search(r"function words\(.*?\n", guest_status.JS)[0]
        out = subprocess.run(["node", "-e", fn + "console.log(JSON.stringify([60,3599,3600,86399,86400,604800].map(function(s){return words(s*1000)})))"],
                             capture_output=True, text=True, timeout=20)
        self.assertEqual(json.loads(out.stdout), ["还剩 1 分钟", "还剩 60 分钟", "还剩 1 小时", "还剩 23 小时", "还剩 1 天", "还剩 7 天"])

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_page_reloads_itself_when_an_expired_share_comes_back(self):
        prog = """
var on={},made={},reloads=0;global.window=global;global.location={pathname:'/share/T',reload:function(){reloads++}};global.sessionStorage={setItem(){},getItem(){return ''},removeItem(){}};
function E(){return {style:{},appendChild(){},setAttribute(){},remove(){delete made[this.id]},insertBefore(){}}}
global.document={createElement:E,getElementById:function(i){return made[i]||null},querySelector:function(){return null},addEventListener:function(n,f){on[n]=f},body:{appendChild:function(e){made[e.id]=e}}};
window.addEventListener=function(n,f){on[n]=f};global.setInterval=function(){};global.clearInterval=function(){};
global.fetch=function(){return Promise.resolve({ok:false,status:410})};
""" + guest_status.JS + """
on['sh-share']({detail:{style:'std',left:0}});
setTimeout(function(){var covered=!!made['sh-over'],before=reloads;on['sh-share']({detail:{style:'std',left:600}});console.log(JSON.stringify([covered,before,reloads]))},20);
"""
        r = subprocess.run(["node", "-e", prog], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "[true,0,1]", r.stderr[:500])


if __name__ == "__main__":
    unittest.main()
