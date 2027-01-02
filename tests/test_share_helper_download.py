"""访客助手下载页：公开免登录、只发 dist 目录里最新的安装包、带校验值、错 Host 与乱路径都 404。"""
import hashlib
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.test_share_sandbox import FakeHandler
from tower_plugins.share import helper_download as hd, sandbox_http as sb


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: [p.unlink() for p in self.dir.iterdir()] and None)
        p = mock.patch.dict(os.environ, {"TOWER_HELPER_DIST": str(self.dir)})
        p.start()
        self.addCleanup(p.stop)
        (self.dir / "Tower 访客助手_0.1.0_x64-setup.exe").write_bytes(b"old")
        time.sleep(0.01)
        self.exe = self.dir / "Tower 访客助手_0.2.0_x64-setup.exe"
        self.exe.write_bytes(b"new-windows")
        (self.dir / "notes.txt").write_text("secret")

    def get(self, path, **kw):
        h = FakeHandler("GET", path, **kw)
        sb.handle_get(h, sess=object())
        return h

    def test_page_lists_latest_with_checksum(self):
        h = self.get("/share/_helper/download")
        body = h.wfile.getvalue().decode()
        self.assertEqual(h.code, 200)
        self.assertIn("0.2.0_x64-setup.exe", body)
        self.assertNotIn("0.1.0", body)
        self.assertIn(hashlib.sha256(b"new-windows").hexdigest(), body)
        self.assertIn("暂未提供", body)  # 没有 Mac 包
        self.assertIn("仍要运行", body)

    def test_download_streams_file(self):
        h = self.get("/share/_helper/download/windows")
        self.assertEqual((h.code, h.wfile.getvalue()), (200, b"new-windows"))
        self.assertIn("attachment", h.out_headers["Content-Disposition"])

    def test_portable_packages_listed_and_streamed(self):
        self.assertEqual(self.get("/share/_helper/download/mac-portable").code, 404)
        self.assertEqual(self.get("/share/_helper/download/windows-portable").code, 404)
        (self.dir / "Tower 访客助手_便携版_0.2.7_aarch64-portable.zip").write_bytes(b"mac-port")
        (self.dir / "Tower 访客助手_便携版_0.2.7_x64-portable.exe").write_bytes(b"win-port")
        h = self.get("/share/_helper/download")
        body = h.wfile.getvalue().decode()
        self.assertEqual(h.code, 200)
        self.assertIn("便携版", body)
        self.assertIn("0.2.7_aarch64-portable.zip", body)
        self.assertIn("0.2.7_x64-portable.exe", body)
        self.assertIn(hashlib.sha256(b"mac-port").hexdigest(), body)
        self.assertIn(hashlib.sha256(b"win-port").hexdigest(), body)
        hm = self.get("/share/_helper/download/mac-portable")
        hw = self.get("/share/_helper/download/windows-portable")
        self.assertEqual((hm.code, hm.wfile.getvalue()), (200, b"mac-port"))
        self.assertEqual((hw.code, hw.wfile.getvalue()), (200, b"win-port"))

    def test_huifang_update_file(self):
        """回访助手的签名更新文件：没放就 404，放了原样发出，不出现在访客助手下载页。"""
        url = "/share/_helper/download/huifang"
        self.assertEqual(self.get(url).code, 404)
        (self.dir / "huifang-update.json").write_text('{"payload":"x","sig":"y"}')
        h = self.get(url)
        self.assertEqual((h.code, h.wfile.getvalue()), (200, b'{"payload":"x","sig":"y"}'))
        self.assertEqual(h.out_headers["Cache-Control"], "no-store")
        self.assertNotIn("huifang", self.get("/share/_helper/download").wfile.getvalue().decode())

    def test_unknown_or_traversal_404(self):
        for path in ("/share/_helper/download/notes.txt", "/share/_helper/download/../../tower.env", "/share/_helper/download/mac"):
            self.assertEqual(self.get(path).code, 404, path)

    def test_wrong_host_404(self):
        h = self.get("/share/_helper/download", headers={"Host": "evil.example"})
        self.assertEqual(h.code, 404)


class UpdateTest(DownloadTest):
    def test_newer_signed_build_is_offered(self):
        (self.dir / (self.exe.name + ".sig")).write_text("SIG-WIN")
        (self.dir / "notes-0.2.0.txt").write_text("修好了连接问题", encoding="utf-8")
        h = self.get("/share/_helper/update/windows/x86_64/0.1.0")
        self.assertEqual(h.code, 200)
        d = __import__("json").loads(h.wfile.getvalue())
        self.assertEqual((d["version"], d["signature"], d["notes"]), ("0.2.0", "SIG-WIN", "修好了连接问题"))
        self.assertTrue(d["url"].startswith("https://") and d["url"].endswith("/share/_helper/download/windows"))

    def test_no_update_when_same_unsigned_or_unknown(self):
        self.assertEqual(self.get("/share/_helper/update/windows/x86_64/0.2.0").code, 204)  # 没签名
        (self.dir / (self.exe.name + ".sig")).write_text("SIG")
        for path in ("/share/_helper/update/windows/x86_64/0.2.0", "/share/_helper/update/windows/x86_64/0.3.1",
                     "/share/_helper/update/darwin/aarch64/0.1.0", "/share/_helper/update/linux/x86_64/0.1.0",
                     "/share/_helper/update/windows/x86_64/abc"):
            self.assertEqual(self.get(path).code, 204, path)

    def test_mac_update_package_served(self):
        tgz = self.dir / "Tower 访客助手_0.3.0_aarch64.app.tar.gz"
        tgz.write_bytes(b"tgz")
        (self.dir / (tgz.name + ".sig")).write_text("SIG-MAC")
        h = self.get("/share/_helper/update/darwin/aarch64/0.2.0")
        self.assertIn("mac-update", h.wfile.getvalue().decode())
        self.assertEqual(self.get("/share/_helper/download/mac-update").wfile.getvalue(), b"tgz")


if __name__ == "__main__":
    unittest.main()
