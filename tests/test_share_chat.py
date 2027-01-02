"""test_share_chat.py — 分享会话左侧「管理员 ↔ 访客」私聊功能的存储、接口、安全隔离与前端脚本单测。"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions_ui as sess_ui  # noqa: E402
from tower_plugins.share import api, chat_ui, sandbox_http as sb, store  # noqa: E402

PUB = "tower.example.com"
HOSTS = {"127.0.0.1:8792"}


class Headers(Message):
    def __init__(self, d):
        super().__init__()
        for k, v in d.items():
            self[k] = v


class FakeSess:
    def __init__(self, pane):
        self.pane = pane

    def sessions(self, stale_ok=False):
        return [("g", [self.pane])] if self.pane else []


class FakeHandler:
    def __init__(self, method, path, headers=None, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        self.command, self.path = method, path
        self.headers = Headers({"Host": PUB, "Cf-Ray": "r1", "Cf-Connecting-Ip": "1.2.3.4", "Content-Length": str(len(raw)), **(headers or {})})
        self.server = SimpleNamespace(hosts=HOSTS)
        self.client_address = ("127.0.0.1", 1)
        self.rfile, self.wfile = io.BytesIO(raw), io.BytesIO()
        self.code, self.out_headers = None, {}

    def send_response(self, code):
        self.code = code

    def send_header(self, k, v):
        self.out_headers[k] = v

    def end_headers(self):
        pass

    def json(self):
        return json.loads(self.wfile.getvalue().decode())


class ShareChatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {"TOWER_SHARE_DB": str(Path(self.tmp.name) / "s.sqlite3"),
                                                "TOWER_PUBLIC_HOSTS": PUB})
        self.env.start()
        self.addCleanup(self.env.stop)
        sb.reset_limits()
        self.pane = {"id": "w1:p1", "agent": "claude", "sid": "sid-1", "name": "#J 测试", "status": "空闲"}
        self.sess = FakeSess(self.pane)

    def make(self, mode="readonly", policy="approve"):
        return store.create_share("w1:p1", "claude:sid-1", "测试分享", mode, policy)

    def test_store_add_list_incremental_and_isolation(self):
        s1, _ = self.make()
        s2, _ = self.make()
        m1 = store.add_chat(s1["id"], "guest", "  你好管理员  ")
        m2 = store.add_chat(s1["id"], "owner", "你好，请说")
        store.add_chat(s2["id"], "guest", "另一条分享的消息")
        all_s1 = store.list_chat(s1["id"])
        self.assertEqual([(m["sender"], m["text"]) for m in all_s1], [("guest", "你好管理员"), ("owner", "你好，请说")])
        inc = store.list_chat(s1["id"], after_id=m1["id"])
        self.assertEqual([m["id"] for m in inc], [m2["id"]])
        self.assertEqual(store.chat_last_ids([s1["id"], s2["id"]])[s1["id"]], m2["id"])
        with self.assertRaises(ValueError):
            store.add_chat(s1["id"], "bot", "bad")
        with self.assertRaises(ValueError):
            store.add_chat(s1["id"], "guest", "   ")

    def test_guest_chat_works_even_in_readonly_mode_and_isolates_shares(self):
        s1, tok1 = self.make(mode="readonly")
        s2, tok2 = self.make(mode="readonly")
        csrf1 = sb.csrf_for(s1)
        h = FakeHandler("POST", f"/share/{tok1}/chat", {"Origin": f"https://{PUB}", "X-Share-Token": csrf1}, {"text": "老板在吗"})
        sb.handle_post(h, deliver=mock.Mock(), sess=self.sess)
        self.assertEqual(h.code, 201)
        self.assertEqual(h.json()["message"]["sender"], "guest")
        # 管理员端拉取并回复
        code, data = api.chat_list("w1:p1", s1["id"])
        self.assertEqual(code, 200)
        self.assertEqual([m["text"] for m in data["messages"]], ["老板在吗"])
        code2, sent = api.chat_send({"share_id": s1["id"], "text": "在的，刚看到"})
        self.assertEqual(code2, 201)
        self.assertEqual(sent["message"]["sender"], "owner")
        # 访客增量拉取
        hg = FakeHandler("GET", f"/share/{tok1}/chat?after={h.json()['message']['id']}")
        sb.handle_get(hg, sess=self.sess)
        self.assertEqual(hg.code, 200)
        self.assertEqual([m["text"] for m in hg.json()["messages"]], ["在的，刚看到"])
        # 另一条分享看不到 s1 的消息
        hg2 = FakeHandler("GET", f"/share/{tok2}/chat")
        sb.handle_get(hg2, sess=self.sess)
        self.assertEqual(hg2.code, 200)
        self.assertEqual(hg2.json()["messages"], [])

    def test_guest_chat_security_checks(self):
        s, tok = self.make(mode="interactive", policy="direct")
        csrf = sb.csrf_for(s)
        # 缺 CSRF 拒 403
        h = FakeHandler("POST", f"/share/{tok}/chat", {"Origin": f"https://{PUB}"}, {"text": "hi"})
        sb.handle_post(h, deliver=mock.Mock(), sess=self.sess)
        self.assertEqual(h.code, 403)
        # 控制字符拒 400
        h2 = FakeHandler("POST", f"/share/{tok}/chat", {"Origin": f"https://{PUB}", "X-Share-Token": csrf}, {"text": "hi\x1b[31m"})
        sb.handle_post(h2, deliver=mock.Mock(), sess=self.sess)
        self.assertEqual(h2.code, 400)
        # 撤销后 GET/POST 均 404，管理员发消息也 404
        store.revoke_share(s["id"])
        hg = FakeHandler("GET", f"/share/{tok}/chat")
        sb.handle_get(hg, sess=self.sess)
        self.assertEqual(hg.code, 404)
        self.assertEqual(api.chat_send({"share_id": s["id"], "text": "hi"})[0], 404)

    def test_owner_chat_list_hides_when_no_active_shares(self):
        code, data = api.chat_list("w1:p1")
        self.assertEqual(code, 200)
        self.assertEqual(data["shares"], [])
        self.assertEqual(data["messages"], [])

    def test_chat_image_upload_read_and_isolation(self):
        png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        s1, tok1 = self.make(mode="readonly")
        s2, tok2 = self.make(mode="readonly")
        csrf1 = sb.csrf_for(s1)
        # 访客在只读模式下也能私聊发图（支持顺带配文）
        h = FakeHandler("POST", f"/share/{tok1}/chat/img?text=%E7%9C%8B%E8%BF%99%E5%BC%A0", {"Origin": f"https://{PUB}", "X-Share-Token": csrf1, "Content-Type": "image/png"})
        h.rfile = io.BytesIO(png)
        h.headers.replace_header("Content-Length", str(len(png)))
        sb.handle_post(h, deliver=mock.Mock(), sess=self.sess)
        self.assertEqual(h.code, 201)
        self.assertEqual(h.json()["message"]["text"], "看这张")
        name = h.json()["message"]["img"]
        self.assertRegex(name, r"^[0-9a-f]{24}\.png$")
        # 访客与管理员都能读这张图，另一条分享读不到（404）
        hg = FakeHandler("GET", f"/share/{tok1}/chat/img/{name}")
        sb.handle_get(hg, sess=self.sess)
        self.assertEqual((hg.code, hg.wfile.getvalue()), (200, png))
        self.assertEqual(api.chat_read_img(s1["id"], name)[:2], (200, png))
        hg2 = FakeHandler("GET", f"/share/{tok2}/chat/img/{name}")
        sb.handle_get(hg2, sess=self.sess)
        self.assertEqual(hg2.code, 404)
        # 非图片魔数被拒 400
        self.assertEqual(api.chat_send_img(s1["id"], "owner", b"not an image")[0], 400)

    def test_mobile_private_chat_exits(self):
        from tower_plugins.share import guest_page

        mobile = chat_ui.CHAT_CSS.split('@media(max-width:899px)')[-1]
        self.assertIn('safe-area-inset-top', mobile)
        self.assertIn('.shc-x{width:44px;height:44px', mobile)
        self.assertIn('.shchat:not([hidden]) + .shc-mask', mobile)
        self.assertIn('mask.addEventListener(\'click\',collapse)', chat_ui.CHAT_JS)
        self.assertIn('type="button" class="shc-fold">收起', chat_ui.CHAT_JS)
        self.assertIn('safe-area-inset-top', guest_page.SHARE_SHELL_CSS)
        self.assertIn('body:has(#sw) #main .head{margin-top:0}', guest_page.SHARE_SHELL_CSS)

    def test_ui_mounted_and_valid_js_syntax(self):
        self.assertIn(".shchat{", sess_ui.page_css())
        self.assertIn("shchat-btn", sess_ui.page_js())
        node = shutil.which("node")
        if node:
            r = subprocess.run([node, "--check"], input=chat_ui.CHAT_JS, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
