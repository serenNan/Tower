import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
from tower_app.features.web.core.mirror_mask import mask, raw_key  # noqa: E402


class TestMask(unittest.TestCase):
    def test_masked(self):
        cases = {
            "password=abc123": "password=***", "PASSWORD: 'a b'": "PASSWORD: ***", "passwd = x1": "passwd = ***",
            "pwd=zz": "pwd=***", "密码：hunter2 好": "密码：*** 好", "口令: abc": "口令: ***",
            "token=t0k3n": "token=***", "client_secret=zzz": "client_secret=***",
            '{"api_key": "k-123"}': '{"api_key": ***}', "access_key=AK": "access_key=***", "apikey: q": "apikey: ***",
            "Authorization: Bearer abcdefghijkl": "Authorization: Bearer ***",
            "sk-ant-api03-abcdefghij": "***", "key sk-abcdefghijklmnopqrstuv end": "key *** end",
            "ghp_" + "a" * 36: "***", "gho_" + "b" * 30: "***", "xoxb-1234567890-abc": "***", "xoxp-1234567890-abc": "***",
            "AKIA" + "ABCDEFGHIJKLMNOP": "***", "https://u:pw@host/x": "https://u:***@host/x",
        }
        for src, want in cases.items():
            self.assertEqual(mask(src), want, src)

    def test_not_masked(self):
        for s in ["password 字段为空", "token 数 1200", "git@github.com:a/b", "Bearer token", "sk-learn 库",
                  "http://localhost:8080/a@b", "密码策略很严", "tokens used", "", "普通文字 a=b"]:
            self.assertEqual(mask(s), s, s)

    def test_non_str(self):
        self.assertIsNone(mask(None))
        self.assertEqual(mask(""), "")


if __name__ == "__main__":
    unittest.main()


class TestRawKeyAttach(unittest.TestCase):
    def test_image_message_matches_sent_text(self):
        sent = "这个调用灰度化没改好啊\n\n[手机发来 1 个文件]\n/Users/x/.local/uploads/20261020/粘贴-181352.png"
        echoed = "[Image #38]这个调用灰度化没改好啊\n[手机发来 1 个文件]"
        self.assertEqual(raw_key(sent), "这个调用灰度化没改好啊")
        self.assertEqual(raw_key(echoed), raw_key(sent))
        self.assertEqual(raw_key("看图 [Image: source: /a/b.jpg]"), "看图")

    def test_new_label_recognized(self):
        sent = "看图\n\n[附 2 个文件]\n/a/1.png\n/a/2.png"
        self.assertEqual(raw_key(sent), "看图")
        self.assertEqual(raw_key("[Image #1]看图\n[附 2 个文件]"), "看图")
