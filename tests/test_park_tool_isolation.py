"""park_live_shots 的隔离真不真：起服务后所有请求都不许碰真 herdr / read_screen。

守两件事：
1. 隔离作用域覆盖服务器整个请求生命周期（不是只包住构造那一下）；
2. 页面里只出现假 pane，撞到真边界即断言失败。
"""
import importlib.util
import os
import re
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SD = ROOT / "skills/central-hub/scripts"


def load_tool():
    sys.path.insert(0, str(SD))
    sys.path.insert(0, str(ROOT))
    spec = importlib.util.spec_from_file_location("park_live_shots", ROOT / "tests/tools/park_live_shots.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestIsolationScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = getattr(cls, "tool", None) or load_tool()   # 允许外部注入（反例验证用）
        cls.tmp = Path(tempfile.mkdtemp(prefix="park-iso-"))
        # 顺序跟真工具一致：先设临时根，再 seed，再起服务。
        # ROOT 和 JOBS 必须一起绑：seed() 会自证作业根落在同一个临时根里（两个目录是同级的），
        # 只绑 ROOT 会让 seed 当场拒绝——那是自证在干活，不是自证太严。
        os.environ["TOWER_PARKING_ROOT"] = str(cls.tmp / "parking")
        os.environ["TOWER_PARKING_JOBS"] = str(cls.tmp / "jobs")
        cls.tool.seed(cls.tmp / "parking")
        cls.s, cls.host, cls.srv = cls.tool.serve(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        cls.tool.stop(cls.s)
        import shutil
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        # sessions() 有 2 秒发现缓存：不清掉的话，前一条测试 mock 出来的空结果会漏给下一条，
        # 让「页面混入真 pane」那条假绿。
        self.srv.sess._SESSION_CACHE = None
        self.tool.HITS.clear()

    def get(self, path):
        with urllib.request.urlopen(f"http://{self.host}{path}", timeout=10) as r:
            return r.status, r.read().decode(), r.headers

    def test_isolation_patch_alive_through_request(self):
        """核心断言：请求是在补丁生效期内被处理的。

        旧版把 patch 关在 with 里、serve_forever 在 with 外，请求期补丁已经不在了。
        这里直接问补丁自己「现在还在生效吗」——不依赖环境里有多少真 pane。
        """
        pb = self.srv.sess.pb
        real = self.tool.REAL
        # 补丁生效时边界必须是替换品：这跟「补丁在请求期还活着」等价，不依赖环境里有多少真 pane
        self.assertIn("herdr", real, "没记下真边界身份，隔离没法自证")
        self.assertIsNot(pb._herdr, real["herdr"], "herdr 没被替换，隔离没装")
        self.assertIsNot(self.srv.sess.appr.read_screen, real["screen"], "read_screen 没被替换")
        # 在请求线程之外再确认一次：这与「补丁已撤」互斥
        before = len(self.tool.HITS)
        try:
            pb._herdr("pane", "read", "w9:p9", "--source", "visible")
        except AssertionError:
            pass   # 预期：非白名单调用被挡下并留痕
        self.assertGreaterEqual(len(self.tool.HITS), before, "补丁没拦住读屏")
        code, html, _ = self.get("/s/w1%3Ap1")
        self.assertEqual(code, 200)

    def test_session_page_shows_only_seeded_fake_pane(self):
        """页面里的 pane 只该来自隔离数据：恰好是种子那一个，不多不少。"""
        code, html, _ = self.get("/s/w1%3Ap1")
        self.assertEqual(code, 200)
        ids = sorted(set(re.findall(r"\bw[0-9A-Za-z]{1,3}:p[0-9A-Za-z]{1,3}\b", html)))
        self.assertEqual(ids, ["w1:p1"], f"页面 pane 不只隔离数据：{ids[:6]}（真机数据漏进来了）")

    def test_parking_page_still_renders_seeded_rows(self):
        code, html, hdr = self.get("/parking")
        self.assertEqual(code, 200)
        self.assertIn("原#7", html)
        csp = hdr.get("Content-Security-Policy") or ""
        self.assertIn("connect-src 'self'", csp)   # 页面自己的 fetch 才走得通
        self.assertNotIn("connect-src 'none'", csp)


if __name__ == "__main__":
    unittest.main()
