"""Tower 重启后小软件自动接回：钥匙落盘（只存摘要）；没有连接时轮询回 409 + reconnect，被别的连接顶掉回 410；管理员断开或撤销后钥匙作废。"""
import sqlite3

from tests.test_share_bridge_helper import INFO, HelperBase
from tower_plugins.share import api, bridge, bridge_api, bridge_helper as bh, store


class ReconnectTest(HelperBase):
    def test_key_survives_restart_and_poll_asks_reconnect(self):
        share, _, key, conn, _ = self.paired()
        bh._codes.clear()
        bridge.broker.reset()  # 模拟 Tower 重启：内存里的连接全没了
        r = self.hpost("poll", {"conn": conn}, key)
        self.assertEqual(r.code, 409, r.text)
        self.assertTrue(r.json()["reconnect"])
        c = self.hpost("connect", {**INFO}, key)
        self.assertEqual(c.code, 200, c.text)
        self.assertEqual(bridge.broker.status(share["id"])["kind"], "helper")

    def test_replaced_connection_is_final(self):
        share, _, key, conn, _ = self.paired()
        bridge.broker.connect(share["id"], "网页文件夹")  # 访客改用网页连接
        r = self.hpost("poll", {"conn": conn}, key)
        self.assertEqual(r.code, 410)
        self.assertNotIn("reconnect", r.json())

    def test_owner_disconnect_or_revoke_kills_key(self):
        share, _, key, conn, _ = self.paired()
        bridge_api.owner_action({"id": share["id"], "action": "disconnect"})
        self.assertEqual(self.hpost("connect", {**INFO}, key).code, 401)
        share2, _, key2, _, _ = self.paired_again()
        api.revoke({"id": share2["id"]})
        self.assertNotEqual(self.hpost("connect", {**INFO}, key2).code, 200)

    def paired_again(self):
        for s in store.list_for_pane("w1:p1"):
            store.revoke_share(s["id"])
        return self.paired()

    def test_db_holds_only_key_digest(self):
        _, _, key, _, _ = self.paired()
        con = sqlite3.connect(str(store.db_path()))
        rows = con.execute("SELECT key_hash FROM share_helper_keys").fetchall()
        self.assertTrue(rows)
        self.assertNotIn(key, str(rows))
