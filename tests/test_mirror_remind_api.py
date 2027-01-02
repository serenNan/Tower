"""提醒HTTP门禁和全站注入；测试服务与待办均为临时实例。"""
import http.client, json, os, time
from unittest import mock

from tests import test_mirror_server as T
import tower_plugins.remind.mirror_remind as runtime


class TestHttp(T.Base):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"TOWER_TODO_FILE": str(self.tmp / "todo.md")})
        env.start()
        self.addCleanup(env.stop)
        runtime.publish()

    def post(self, path, data, **overrides):
        headers = {"Host": self.host, "Origin": "http://" + self.host, "X-Board-Token": T.srv.csrf(T.KEY), "Content-Type": "application/json", **overrides}
        conn = http.client.HTTPConnection(self.host, timeout=5)
        conn.request("POST", path, json.dumps(data), headers)
        result = conn.getresponse()
        code, body = result.status, result.read().decode()
        conn.close()
        return code, body

    def test_csrf_guards_and_no_get_writes(self):
        body = {"op": "set", "note": "提醒", "at": time.time() + 60}
        self.assertEqual(self.post("/reminders", body, **{"Host": "evil.local"})[0], 404)
        self.assertEqual(self.post("/reminders", body, **{"Origin": "http://evil.local"})[0], 403)
        self.assertEqual(self.post("/reminders", body, **{"X-Board-Token": "wrong"})[0], 403)
        self.assertFalse((self.tmp / "todo.md").exists())
        self.assertEqual(self.post("/reminders", body)[0], 200)
        code, text, _ = self.req("GET", "/reminders")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(text)["items"][0]["text"], "提醒")
