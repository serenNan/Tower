"""分享链接可反复复制：库里存加密 token，主人列表能拿回链接；密文绑定分享、被改或缺密钥都解不开；访客侧和其他接口不外露。"""
import json
import os
import tempfile
import unittest
from unittest import mock

from tower_plugins.share import api, link_vault, store


class LinkCopyTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        p = mock.patch.dict(os.environ, {"TOWER_SHARE_DB": f"{d}/s.sqlite3", "TOWER_SHARE_LINK_KEY": f"{d}/k"})
        p.start()
        self.addCleanup(p.stop)
        self.key = f"{d}/k"

    def make(self):
        return store.create_share("w1:p1", "claude:sid-1", "t", "interactive", "approve")

    def test_owner_list_returns_link_again(self):
        s, tok = self.make()
        code, d = api.list_shares("w1:p1")
        self.assertEqual(code, 200)
        self.assertTrue(d["shares"][0]["link"].endswith(tok))
        self.assertNotIn("token_enc", json.dumps(d))
        self.assertNotIn('"token"', json.dumps(d))
        self.assertEqual(oct(os.stat(self.key).st_mode & 0o777), "0o600")

    def test_db_holds_no_plain_token(self):
        s, tok = self.make()
        raw = open(os.environ["TOWER_SHARE_DB"], "rb").read()
        self.assertNotIn(tok.encode(), raw)

    def test_bound_to_share_and_tamper_proof(self):
        enc = link_vault.seal("a1", "secret-token-xyz")
        self.assertEqual(link_vault.unseal("a1", enc), "secret-token-xyz")
        self.assertIsNone(link_vault.unseal("b2", enc))
        bad = enc[:-3] + ("A" if enc[-3] != "A" else "B") + enc[-2:]
        self.assertIsNone(link_vault.unseal("a1", bad))
        os.remove(self.key)
        self.assertIsNone(link_vault.unseal("a1", enc))

    def test_old_share_without_copy_gives_empty_link(self):
        s, _ = self.make()
        with store._tx() as con:
            con.execute("UPDATE shares SET token_enc='' WHERE id=?", (s["id"],))
        self.assertEqual(api.list_shares("w1:p1")[1]["shares"][0]["link"], "")

    def test_create_and_update_responses_hide_ciphertext(self):
        code, d = api.create({"pane": "w1:p1"}, find_pane=lambda p: {"id": p, "sid": "sid-1", "agent": "claude"})
        self.assertEqual(code, 201)
        self.assertNotIn("token_enc", d["share"])
        code, u = api.update({"id": d["share"]["id"], "paused": True})
        self.assertNotIn("token_enc", u["share"])


if __name__ == "__main__":
    unittest.main()
