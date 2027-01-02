"""讲解页「我指定的文件」专区单测：登记/取消/读最新内容/文件不存在友好提示/防路径穿越/不混入未指定文件。"""
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

WT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WT))
sys.path.insert(0, str(WT / "skills/central-hub/scripts"))

import mirror_server as srv
import tower_app.features.web.core.mirror_docs as docs
import tower_plugins.docs.mirror_docs_js as docs_js
import tower_plugins.docs.mirror_docs_pins as pins
import tower_plugins.docs.mirror_docs_view as view


class _FakeHandler(srv.Handler):
    """内存桩 Handler，直接测 _g_file / _p_docs_pins / do_GET / do_POST，不起真实端口。"""
    def __init__(self, method, path, body=b"", headers=None):
        self.command = method
        self.path = path
        self.client_address = ("127.0.0.1", 12345)
        self.headers = dict(headers or {})
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.server = type("S", (), {"hosts": {"127.0.0.1:8792"}})()
        self._resp = None

    def send_response(self, code, message=None):
        self._code = code
        self._hdrs = {}

    def send_header(self, k, v):
        self._hdrs[k] = v

    def end_headers(self):
        pass


class TestPinnedDocs(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.cfg = self.tmp / "pinned-docs.json"
        self.daily = self.tmp / "daily"
        self.daily.mkdir()
        self.ext_dir = self.tmp / "external_repo" / ".local" / "handoff"
        self.ext_dir.mkdir(parents=True)
        self.acct = self.ext_dir / "8090 账号.md"
        self.acct.write_text("<!-- 讲解页 -->\n# 8090 账号\n\n密码：v1-secret\n", encoding="utf-8")
        (self.daily / "11.25 日报.html").write_text("<h1>11.25 日报</h1>", encoding="utf-8")
        self.key = self.tmp / "ipad-mirror.key"
        self.key.write_text("test-secret-key", encoding="utf-8")
        p = mock.patch.dict(os.environ, {
            "TOWER_PINNED_DOCS_FILE": str(self.cfg),
            "TOWER_DAILY_DIR": str(self.daily),
            "TOWER_MIRROR_KEY_FILE": str(self.key),
        })
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("TOWER_MIRROR_ROOTS", None)

    def _get(self, path):
        h = _FakeHandler("GET", path, headers={"Host": "127.0.0.1:8792"})
        h.do_GET()
        return h._code, h._hdrs, h.wfile.getvalue()

    def _post(self, path, payload):
        raw = json.dumps(payload).encode("utf-8")
        tok = srv.csrf("test-secret-key")
        h = _FakeHandler("POST", path, body=raw, headers={
            "Host": "127.0.0.1:8792",
            "Origin": "http://127.0.0.1:8792",
            "X-Board-Token": tok,
            "Content-Length": str(len(raw)),
            "Content-Type": "application/json",
        })
        h.do_POST()
        return h._code, h._hdrs, h.wfile.getvalue()

    def test_add_list_remove_and_permissions(self):
        entry = pins.add(str(self.acct), "8090 全部公司账号")
        self.assertRegex(entry["id"], r"^[0-9a-f]{12}$")
        self.assertEqual(stat.S_IMODE(self.cfg.stat().st_mode), 0o600)
        # 重复登记幂等，不重复追加
        entry2 = pins.add(str(self.acct))
        self.assertEqual(entry2["id"], entry["id"])
        self.assertEqual(len(pins.load()), 1)
        # view_items 不摘取正文（防明文密码泄露进列表 JSON）
        items = pins.view_items()
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["exists"])
        self.assertEqual(items[0]["desc"], "")
        self.assertNotIn("v1-secret", json.dumps(items, ensure_ascii=False))
        # 按 id 取消
        self.assertTrue(pins.remove(entry["id"]))
        self.assertEqual(pins.load(), [])
        self.assertFalse(pins.remove(entry["id"]))

    def test_cli_add_list_remove(self):
        self.assertEqual(pins.main(["add", str(self.acct), "--title", "账号速查"]), 0)
        self.assertEqual(len(pins.load()), 1)
        self.assertEqual(pins.load()[0]["title"], "账号速查")
        self.assertEqual(pins.main(["list", "--json"]), 0)
        self.assertEqual(pins.main(["remove", str(self.acct)]), 0)
        self.assertEqual(pins.load(), [])

    def test_reads_latest_content_with_no_store(self):
        entry = pins.add(str(self.acct))
        code, hdrs, body = self._get(f"/f/pinned/{entry['id']}?embed=1")
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("Cache-Control"), "no-store")
        self.assertIn("v1-secret", body.decode("utf-8"))

        # 外部仓库重新生成文件内容后，无需重登记立刻读到新版
        self.acct.write_text("<!-- 讲解页 -->\n# 8090 账号\n\n密码：v2-updated\n", encoding="utf-8")
        code2, hdrs2, body2 = self._get(f"/f/pinned/{entry['id']}?embed=1")
        self.assertEqual(code2, 200)
        self.assertEqual(hdrs2.get("Cache-Control"), "no-store")
        text2 = body2.decode("utf-8")
        self.assertIn("v2-updated", text2)
        self.assertNotIn("v1-secret", text2)

        # /v/pinned/<id> 探针返回最新 mtime_ns
        vcode, vhdrs, vbody = self._get(f"/v/pinned/{entry['id']}")
        self.assertEqual(vcode, 200)
        self.assertEqual(vhdrs.get("Cache-Control"), "no-store")
        vjson = json.loads(vbody.decode("utf-8"))
        self.assertEqual(vjson["latest"], f"/f/pinned/{entry['id']}")
        self.assertEqual(vjson["m"], str(os.stat(self.acct).st_mtime_ns))

    def test_missing_file_friendly_hint_and_recovery(self):
        entry = pins.add(str(self.acct))
        self.acct.unlink()
        items = pins.view_items()
        self.assertFalse(items[0]["exists"])

        code, hdrs, body = self._get(f"/f/pinned/{entry['id']}?embed=1")
        self.assertEqual(code, 200)
        self.assertEqual(hdrs.get("Cache-Control"), "no-store")
        self.assertIn("文件当前不存在或尚未生成", body.decode("utf-8"))

        vcode, _, vbody = self._get(f"/v/pinned/{entry['id']}")
        self.assertEqual(vcode, 200)
        self.assertEqual(json.loads(vbody.decode("utf-8"))["m"], "missing")

        # 恢复文件后自动可读
        self.acct.write_text("# 恢复了\n", encoding="utf-8")
        code2, _, body2 = self._get(f"/f/pinned/{entry['id']}?embed=1")
        self.assertEqual(code2, 200)
        self.assertIn("恢复了", body2.decode("utf-8"))

    def test_whitelist_blocks_traversal_and_unregistered_ids(self):
        pins.add(str(self.acct))
        bad_paths = [
            "/f/pinned/deadbeef0000",
            "/f/pinned/../etc/passwd",
            "/f/pinned/%2e%2e/secret.md",
            "/f/pinned/../../etc/hosts",
            "/f/pinned/not-a-valid-id",
            "/v/pinned/deadbeef0000",
        ]
        for p in bad_paths:
            with self.subTest(path=p):
                code, _, _ = self._get(p)
                self.assertEqual(code, 404)
        self.assertIsNone(docs.locate("pinned", "../etc/passwd"))
        self.assertIsNone(docs.locate("pinned", "deadbeef0000"))

    def test_post_unpin_and_reject_arbitrary_actions(self):
        entry = pins.add(str(self.acct))
        # 非法动作/任意路径注册一律拒绝
        for bad in ({"action": "add", "path": "/etc/passwd"}, {"action": "remove", "id": "../bad"}, "not-dict"):
            code, _, _ = self._post("/docs/pins", bad)
            self.assertEqual(code, 400)
        # 合法取消
        code, _, body = self._post("/docs/pins", {"action": "remove", "id": entry["id"]})
        self.assertEqual(code, 200)
        res = json.loads(body.decode("utf-8"))
        self.assertTrue(res["ok"])
        self.assertTrue(res["removed"])
        self.assertEqual(res["pinned"], [])
        self.assertEqual(pins.load(), [])

    def test_docs_entry_only_shows_pinned_and_daily(self):
        entry = pins.add(str(self.acct), "8090 账号速查")
        # /docs/m 只返回指定文件 + 日报，不含会话讲解页/历史/归档/其他资料柜
        raw, ctype = view.get("/docs/m", "csrf-tok")
        self.assertEqual(ctype, "application/json")
        d = json.loads(raw)
        self.assertEqual(d["live"], [])
        self.assertEqual(d["done"], [])
        self.assertEqual(d["hist"], {"closed": [], "plain": []})
        self.assertEqual(d["arch"], [])
        self.assertEqual([c["col"] for c in d["cab"]], ["daily"])
        self.assertEqual([p["id"] for p in d["pinned"]], [entry["id"]])
        self.assertNotIn("v1-secret", raw)

    def test_docs_m_full_returns_full_data_for_reader_refresh(self):
        with mock.patch.object(view, "data", return_value={"live": [{"id": "w1:p1"}], "pinned": [], "cab": []}) as m_full:
            code, _, body = self._get("/docs/m?full=1")
        self.assertEqual(code, 200)
        m_full.assert_called_once()
        self.assertEqual(json.loads(body.decode("utf-8"))["live"], [{"id": "w1:p1"}])

    def test_pinned_mac_open_supports_plain_md(self):
        import tower_app.features.sessions.launch.mirror_open as mirror_open
        plain = self.ext_dir / "普通笔记.md"
        plain.write_text("# 没带讲解页标记\n", encoding="utf-8")
        entry = pins.add(str(plain))
        with mock.patch.object(mirror_open, "_spawn", return_value=(202, "ok")) as sp:
            code, _ = mirror_open.handle({"open": f"pinned/{entry['id']}"})
        self.assertEqual(code, 202)
        sp.assert_called_once()

    def test_probe_handles_toctou_stat_oserror(self):
        entry = pins.add(str(self.acct))
        with mock.patch("os.stat", side_effect=OSError("gone")):
            vcode, vhdrs, vbody = self._get(f"/v/pinned/{entry['id']}")
        self.assertEqual(vcode, 200)
        self.assertEqual(vhdrs.get("Cache-Control"), "no-store")
        self.assertEqual(json.loads(vbody.decode("utf-8"))["m"], "missing")

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_frontend_list_renders_pinned_and_daily_only(self):
        entry = pins.add(str(self.acct), "8090 账号速查")
        data = view.zone_data()
        src = "var D=" + docs_js.JS.split("var D=", 1)[1].split("function sheet(", 1)[0]
        setup = (
            'var location={search:""},document={getElementById:function(){return{textContent:'
            + json.dumps(json.dumps(data, ensure_ascii=False))
            + '}}},matchMedia=function(){return{matches:false}};'
        )
        r = subprocess.run(
            ["node", "-e", setup + src + 'console.log(JSON.stringify({html:list(),found:!!findDoc("pinned/' + entry["id"] + '")}))'],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertTrue(out["found"])
        self.assertIn("8090 账号速查", out["html"])
        self.assertIn("11.25 日报", out["html"])
        self.assertIn('data-a="unpin"', out["html"])
        self.assertNotIn("个会话在跑", out["html"])
        self.assertNotIn("资料柜", out["html"])

    def test_wide_screen_keeps_subview_back_button(self):
        import tower_plugins.docs.mirror_docs_ui as ui
        self.assertNotIn(".hh .bk{display:none}", ui.CSS)
        self.assertIn(".hh .bk{display:inline-flex", ui.CSS)

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_daily_shows_latest_one_by_default_and_supports_expand_search_and_arm(self):
        entry = pins.add(str(self.acct), "8090 账号速查")
        for name, mt in (("11.25 日报.html", 300), ("11.24 日报.html", 200), ("11.20 日报.html", 100)):
            f = self.daily / name
            f.write_text(f"<h1>{name}</h1>", encoding="utf-8")
            os.utime(f, (mt, mt))
        data = view.zone_data()
        src = "var D=" + docs_js.JS.split("var D=", 1)[1].split("function sheet(", 1)[0]
        setup = (
            'var location={search:""},document={getElementById:function(){return{textContent:'
            + json.dumps(json.dumps(data, ensure_ascii=False))
            + '}}},matchMedia=function(){return{matches:false}};'
        )
        expr = (
            '(function(){'
            'var h0=list();'
            'st.dyAll=true; var hAll=list();'
            'st.dyAll=false; st.lq="11.20"; var hSearch=list();'
            'st.lq=""; st.arm=' + json.dumps(entry["id"]) + '; var hArm=list();'
            'return {h0:h0,hAll:hAll,hSearch:hSearch,hArm:hArm};'
            '})()'
        )
        r = subprocess.run(["node", "-e", setup + src + "console.log(JSON.stringify(" + expr + "))"],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        # 默认只显示最新 1 天日报 + 原地展开按钮
        self.assertIn("11.25 日报", out["h0"])
        self.assertNotIn("11.24 日报", out["h0"])
        self.assertNotIn("11.20 日报", out["h0"])
        self.assertIn("展开全部 3 份", out["h0"])
        self.assertIn('id="lq"', out["h0"])
        # 原地展开后显示全部 3 份
        self.assertIn("11.24 日报", out["hAll"])
        self.assertIn("11.20 日报", out["hAll"])
        self.assertIn("只看最新", out["hAll"])
        # 搜索框能命中历史日报并过滤掉不匹配的指定文件
        self.assertIn("11.20 日报", out["hSearch"])
        self.assertNotIn("8090 账号速查", out["hSearch"])
        # 取消按钮防误触：二次确认态显示「确认移除」
        self.assertIn("确认移除", out["hArm"])

    def test_mdpage_injects_click_to_copy_with_http_fallback(self):
        import tower_app.features.web.core.mirror_mdpage as mdpage
        html_out = mdpage.render(b"# 8090\n\n| company | pass |\n|-|-|\n| A | `secret123` |\n").decode("utf-8")
        self.assertIn("cp-toast", html_out)
        self.assertIn('execCommand("copy")', html_out)
        self.assertIn('closest("code,pre,td")', html_out)


if __name__ == "__main__":
    unittest.main()
