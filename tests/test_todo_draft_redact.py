"""送模型前脱敏：密钥、令牌、密码、Authorization、url 里的 token、长随机串换成占位；普通文字、路径、中文不动；脱敏在截断之前。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.live_progress import draft_digest as dd  # noqa: E402
from tower_app.features.sessions.todo import draft_redact as rd  # noqa: E402

SECRETS = [
    "sk-ant-api03-AbCdEf1234567890xyz",
    "Bearer eyJhbGciOiJIUzI1NiJ9.abc123def456",
    "ghp_AbCdEfGhIjKlMnOp1234567890",
    "AKIA" + "IOSFODNN7EXAMPLE",
    "a3f9c2e17b8d4056a1b2c3d4e5f60718293a4b5c",  # 40 位 hex
    "Zm9vYmFyMTIzNDU2Nzg5MGFiY2RlZmdoaWprbG1ub3A",  # 长 base64 式串
]


class TestRedact(unittest.TestCase):
    def test_each_secret_form_is_replaced(self):
        for s in SECRETS:
            with self.subTest(s=s):
                out = rd.redact(f"我的密钥是 {s} 帮我看看")
                self.assertNotIn(s, out)
                self.assertIn("***", out)
                self.assertIn("帮我看看", out)

    def test_key_value_forms(self):
        cases = ["password=hunter2abc", "token: abcdef123456", "api_key=XYZ987", "secret = s3cr3tvalue", "密码：abc123xyz", "密码是 abc123xyz", "令牌=tok_12345"]
        for c in cases:
            with self.subTest(c=c):
                out = rd.redact(f"登录用 {c} 然后")
                for leak in ("hunter2abc", "abcdef123456", "XYZ987", "s3cr3tvalue", "abc123xyz", "tok_12345"):
                    self.assertNotIn(leak, out)

    def test_authorization_header_in_curl(self):
        out = rd.redact('curl -H "Authorization: Bearer sk-live-9f8e7d6c5b4a3210" https://api.x.com/v1')
        self.assertNotIn("sk-live", out)
        self.assertIn("https://api.x.com/v1", out)

    def test_url_query_tokens(self):
        out = rd.redact("打开 https://x.com/a?id=7&token=abcdef123456&name=bob 看看")
        self.assertNotIn("abcdef123456", out)
        self.assertIn("id=7", out)
        self.assertIn("name=bob", out)

    def test_private_key_block(self):
        self.assertNotIn("MIIEvQIBADANBg", rd.redact("-----BEGIN " + "PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----"))

    def test_plain_text_paths_and_chinese_untouched(self):
        for s in ["把按钮改成蓝色，路径 /Users/x/Projects/Tower/tower_app/features/web/chat/mirror_todo_tail.py",
                  "commit 6a5cc35d 已合并", "端口 8792，会话 00000000-0000-4000-8000-000000000301", "token 数量统计页面", "密码框样式改成圆角",
                  "sk-learn 里的函数", "Bearer 是什么意思"]:
            with self.subTest(s=s):
                self.assertEqual(rd.redact(s), s)

    def test_none_and_empty(self):
        self.assertEqual(rd.redact(None), "")
        self.assertEqual(rd.redact(""), "")


class TestReviewMisses(unittest.TestCase):
    """复审 #11 列的漏网样本：JSON 引号键、带前缀的键、url 里的 user:pass@、JWT、sk_live_、Cookie 头、带空格带引号的值、passwd、口令。"""
    CASES = [
        ('{"password": "hunter2abc"}', "hunter2abc"),
        ('{"token":"abcdef123456"}', "abcdef123456"),
        ("ACCESS_TOKEN=abcdef123456", "abcdef123456"),
        ("DB_PASSWORD=hunter2abc", "hunter2abc"),
        ("GITHUB_TOKEN: abcdef123456", "abcdef123456"),
        ("mysql://root:hunter2abc@db.internal:3306/app", "hunter2abc"),
        ("postgres://u:p4ssw0rdX@host/db", "p4ssw0rdX"),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dBjftJeZ4CVPmB92K27uhbUJU1p1r", "dBjftJeZ4CVP"),
        ("sk_live_51HabcdEFGH1234567", "51HabcdEFGH1234567"),
        ("sk_test_4eC39HqLyjWDarjtT1zdp7dc", "4eC39HqLyjWDarjtT1zdp7dc"),
        ("Cookie: sessionid=abc123def456; csrftoken=zzz999yyy888", "abc123def456"),
        ("password = 'a b c secret'", "secret"),
        ('password = "two words"', "words"),
        ("passwd 'x y z9'", "z9"),
        ("我的口令 abc123xyz", "abc123xyz"),
    ]

    def test_each_review_sample_is_masked(self):
        for text, leak in self.CASES:
            with self.subTest(text=text):
                out = rd.redact(f"前面 {text} 后面")
                self.assertNotIn(leak, out)
                self.assertIn("***", out)
                self.assertTrue(out.startswith("前面"))

    def test_url_keeps_host_after_masking_credentials(self):
        out = rd.redact("连 mysql://root:hunter2abc@db.internal:3306/app 试试")
        self.assertIn("db.internal:3306/app", out)
        self.assertIn("root", out)

    def test_still_no_false_positives(self):
        for s in ["改 /Users/x/.claude/projects/-Users-x-Projects-Tower/00000000-0000-4000-8000-000000000301.jsonl", "commit 6a5cc35d 已合并",
                  "token 数量统计页面", "密码框样式改成圆角", "口令输入框加提示", "sk-learn 里的函数", "Bearer 是什么意思",
                  "访问 https://x.com/a/b?page=2&sort=asc", "cookie 设置页面改成中文", "password 字段改成必填", "用 jwt 库验证", "ssh://git@github.com/org/repo.git"]:
            with self.subTest(s=s):
                self.assertEqual(rd.redact(s), s)


class TestDigestRedacts(unittest.TestCase):
    def test_build_text_has_no_secret_even_near_truncation_edge(self):
        secret = "sk-ant-" + "api03-AbCdEf1234567890xyzQWERTY"
        user = "x" * 205 + " " + secret  # 密钥正好跨在 220 字截断边界附近
        turns = [{"user": user, "reply": f"收到 token={secret}", "await": f"你拍：password=hunter2abc", "tools": [f"Bash curl -H 'Authorization: Bearer {secret}'"], "ts": "t"}]
        text = dd.build(turns, 0, first=f"最初需求含 {secret}")
        for leak in (secret, secret[:20], "hunter2abc", "AbCdEf1234567890"):
            self.assertNotIn(leak, text)
        self.assertIn("***", text)

    def test_normal_digest_unchanged(self):
        turns = [{"user": "改个按钮", "reply": "改好了", "await": "", "tools": ["Edit b.py"], "ts": "t"}]
        text = dd.build(turns, 0)
        self.assertIn("改个按钮", text)
        self.assertIn("Edit b.py", text)


if __name__ == "__main__":
    unittest.main()
