"""对话表格导出 CSV 后端落盘、自动访达定位、重名序号、访达白名单与远程兼容回归测试。"""
import http.client
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.chat import mirror_table_export as te  # noqa: E402
from tests.test_mirror_server import Base  # noqa: E402


class TestTableExportUnit(unittest.TestCase):
    def test_local_export_writes_utf8_bom_auto_reveals_and_dedups_filename(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"TOWER_DOWNLOADS_DIR": td}):
                cmds = []
                code1, body1 = te.export_csv(
                    {"csv": "名称,数量\n苹果,3", "filename": "订单汇总.csv"},
                    is_local=True,
                    runner=cmds.append,
                )
                self.assertEqual(code1, 200)
                d1 = json.loads(body1)
                self.assertTrue(d1["ok"])
                self.assertEqual(d1["mode"], "saved")
                self.assertEqual(d1["name"], "订单汇总.csv")
                self.assertTrue(d1["revealed"])
                self.assertTrue(d1["display_path"])
                self.assertEqual(len(cmds), 1)
                self.assertEqual(cmds[0][:2], ["open", "-R"])
                p1 = Path(d1["path"])
                self.assertTrue(p1.is_file())
                raw = p1.read_bytes()
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "必须带 UTF-8 BOM 防 Excel 乱码")
                self.assertEqual(raw.decode("utf-8-sig"), "名称,数量\n苹果,3")

                # 同名第二次导出自动加 -2，不覆盖原文件
                code2, body2 = te.export_csv(
                    {"csv": "名称,数量\n香蕉,5", "filename": "订单汇总.csv"},
                    is_local=True,
                    runner=cmds.append,
                )
                self.assertEqual(code2, 200)
                d2 = json.loads(body2)
                self.assertEqual(d2["name"], "订单汇总-2.csv")
                self.assertEqual(p1.read_bytes().decode("utf-8-sig"), "名称,数量\n苹果,3")
                self.assertEqual(Path(d2["path"]).read_bytes().decode("utf-8-sig"), "名称,数量\n香蕉,5")

    def test_remote_export_returns_download_mode_without_writing_or_revealing(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"TOWER_DOWNLOADS_DIR": td}):
                cmds = []
                code, body = te.export_csv(
                    {"csv": "a,b\n1,2", "filename": "test.csv"},
                    is_local=False,
                    runner=cmds.append,
                )
                self.assertEqual(code, 200)
                d = json.loads(body)
                self.assertEqual(d["mode"], "download")
                self.assertEqual(list(Path(td).iterdir()), [])
                self.assertEqual(cmds, [], "远程访问绝不能触碰本机 Finder")

    def test_reveal_whitelist_and_traversal_defense(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"TOWER_DOWNLOADS_DIR": td}):
                code, body = te.export_csv(
                    {"csv": "a,b\n1,2", "filename": "safe.csv"},
                    is_local=True,
                    auto_reveal=False,
                )
                self.assertEqual(code, 200)
                fname = json.loads(body)["name"]

                # 合法白名单文件可调 open -R
                cmds = []
                rc, msg = te.reveal_csv({"name": fname}, runner=cmds.append)
                self.assertEqual((rc, msg), (200, "ok"))
                self.assertEqual(cmds[0][:2], ["open", "-R"])
                self.assertTrue(cmds[0][2].endswith(fname))

                # 路径穿越、非白名单与远程来源均拒绝
                self.assertEqual(te.reveal_csv({"name": "../etc/passwd"})[0], 400)
                self.assertEqual(te.reveal_csv({"name": "not-exported.csv"})[0], 403)
                self.assertEqual(te.reveal_csv({"name": "foo.txt"})[0], 400)
                self.assertEqual(te.reveal_csv({"name": fname}, is_local=False)[0], 403)

    def test_is_local_client_blocks_proxy_and_tunnel_headers(self):
        self.assertTrue(te.is_local_client("127.0.0.1", {}))
        self.assertTrue(te.is_local_client("192.168.2.50", {}, server_ip="192.168.2.50"))
        self.assertFalse(te.is_local_client("192.168.2.88", {}, server_ip="192.168.2.50"))
        self.assertFalse(te.is_local_client("127.0.0.1", {"X-Forwarded-For": "203.0.113.5"}))
        self.assertFalse(te.is_local_client("127.0.0.1", {"CF-Connecting-IP": "203.0.113.5"}))
        self.assertFalse(te.is_local_client("127.0.0.1", {"X-Real-IP": "203.0.113.5"}))

    def test_bad_inputs_rejected(self):
        self.assertEqual(te.export_csv({"csv": "   "}, is_local=True, auto_reveal=False)[0], 400)
        self.assertEqual(te.export_csv({}, is_local=True, auto_reveal=False)[0], 400)


class TestTableExportHTTP(Base):
    def test_http_post_table_export_and_reveal(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {"TOWER_DOWNLOADS_DIR": td, "TOWER_TABLE_NO_AUTO_REVEAL": "1"}):
                _, _, r = self.req("GET", "/s")
                tok = r.getheader("X-Tower-Csrf")
                self.assertTrue(tok)
                conn = http.client.HTTPConnection(self.host, timeout=5)
                payload = json.dumps({"csv": "列1,列2\n甲,乙"}).encode("utf-8")
                conn.request(
                    "POST",
                    "/table/export",
                    body=payload,
                    headers={
                        "Content-Type": "application/json",
                        "X-Board-Token": tok,
                        "Origin": f"http://{self.host}",
                    },
                )
                resp = conn.getresponse()
                body = resp.read().decode("utf-8")
                conn.close()
                self.assertEqual(resp.status, 200, body)
                d = json.loads(body)
                self.assertEqual(d["mode"], "saved")
                p = Path(d["path"])
                self.assertTrue(p.is_file())
                self.assertTrue(p.read_bytes().startswith(b"\xef\xbb\xbf"))


if __name__ == "__main__":
    unittest.main()
