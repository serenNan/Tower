"""只将已关闭会话的整页 GET 重定向首页，子路由和非法 pane 保持 404。"""
from tests.test_mirror_server import Base


class TestMissingSession(Base):
    def test_missing_whole_page_redirects_home(self):
        for path in ("/s/w9:p9", "/s/w9%3Ap9", "/s/w9:p9?embed=1"):
            with self.subTest(path=path):
                code, body, response = self.req("GET", path)
                self.assertEqual((code, body, response.getheader("Location")), (302, "", "/"))

    def test_missing_subroutes_stay_404(self):
        for sub in ("m", "m?warm=1", "diff", "mode", "slash", "hist", "send", "img/abcdef012345/0"):
            with self.subTest(sub=sub):
                code, _, response = self.req("GET", "/s/w9:p9/" + sub)
                self.assertEqual(code, 404)
                self.assertIsNone(response.getheader("Location"))

    def test_invalid_pane_and_head_stay_404(self):
        for path in ("/s/..%2f", "/s/w9%3Ap9%0a", "/s/a/b"):
            with self.subTest(path=path):
                self.assertEqual(self.req("GET", path)[0], 404)
        self.assertEqual(self.req("HEAD", "/s/w9:p9")[0], 404)
