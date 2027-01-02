"""POST /ledger/title：三元身份核验、非法输入拒绝、写台账走加锁入口、herdr 同步诚实回报、预览不产生真实副作用。"""
import json
import os
import tempfile
import unittest
from unittest import mock

import tower_plugins.hub.web_ledger.mirror_ledger_title_api as api

LEDGER = {"next_id": 6, "id_schema_version": 2, "tasks": [
    {"id": 3, "title": "旧标题", "state": "running", "pane": "w3J:pT3", "created": "2026-11-15T10:00",
     "updated": "2026-11-15T11:00", "hub": "work", "space": "w3J", "session": "sess-1", "agent": "a"},
]}
LEGACY = {"id": 3, "title": "关掉的", "state": "closed", "pane": "w3J:pOld", "created": "2026-09-01T10:00",
          "updated": "2026-09-02T10:00", "hub": "work", "space": "w3J"}
GOOD = {"id": "3", "pane": "w3J:pT3", "created": "2026-11-15T10:00", "title": "新标题"}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "tasks.json")
        self._write(LEDGER)
        env = {"TOWER_TASKS_FILE": self.path, "TOWER_SESSION_META_FILE": os.path.join(self.dir.name, "session-meta.json"),
               "TOWER_PREVIEW": "1", "TOWER_TG_CHAT": "", "TOWER_PIN_CMD": ""}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)

    def _write(self, payload):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)

    def ledger(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def post(self, body):
        return api.post(body)


class TestValidation(Base):
    def test_rejects_extra_field(self):
        code, _ = self.post(dict(GOOD, session="hacked"))
        self.assertEqual(code, 400)
        self.assertEqual(self.ledger()["tasks"][0]["title"], "旧标题")

    def test_rejects_empty_and_too_long(self):
        for title in ("", "   ", "x" * 201):
            with self.subTest(title=title[:5]):
                code, _ = self.post(dict(GOOD, title=title))
                self.assertEqual(code, 400)
        self.assertEqual(self.ledger()["tasks"][0]["title"], "旧标题")

    def test_rejects_non_string_and_missing(self):
        for body in (dict(GOOD, title=5), {k: v for k, v in GOOD.items() if k != "created"}, "notdict", None):
            with self.subTest(body=body):
                code, _ = self.post(body)
                self.assertEqual(code, 400)

    def test_rejects_identity_mismatch(self):
        for key, value in (("pane", "w3J:other"), ("created", "2026-11-14T10:00"), ("id", "4")):
            with self.subTest(key=key):
                code, _ = self.post(dict(GOOD, **{key: value}))
                self.assertEqual(code, 409)
        self.assertEqual(self.ledger()["tasks"][0]["title"], "旧标题")

    def test_identity_check_happens_inside_ledger_lock(self):
        """核对必须发生在 _with_lock 的 mutate 里，不是锁外读完再写。"""
        import tower_app.tasks as tasks
        seen = []
        real = tasks._with_lock

        def spy(mutate, *a, **kw):
            def wrapped(data):
                seen.append([t.get("title") for t in data["tasks"]])
                return mutate(data)
            return real(wrapped, *a, **kw)

        with mock.patch.object(tasks, "_with_lock", side_effect=spy):
            code, _ = self.post(GOOD)
        self.assertEqual(code, 200)
        self.assertTrue(seen, "身份核对没有在台账锁内执行")

    def test_same_id_closed_record_not_hijacked(self):
        """同号既有已关记录、也有在用的新记录：旧页面带来的身份必须拒，改的是 _find 选中的那条。"""
        payload = json.loads(json.dumps(LEDGER))
        payload["tasks"].insert(0, LEGACY)
        self._write(payload)
        code, _ = self.post(dict(GOOD, created=LEGACY["created"], pane=LEGACY["pane"], title="串线标题"))
        self.assertEqual(code, 409)
        titles = [t["title"] for t in self.ledger()["tasks"]]
        self.assertEqual(titles, ["关掉的", "旧标题"])

    def test_closed_record_editable_with_matching_identity(self):
        payload = json.loads(json.dumps(LEDGER))
        payload["tasks"] = [dict(LEGACY)]
        self._write(payload)
        code, _ = self.post({"id": "3", "pane": LEGACY["pane"], "created": LEGACY["created"], "title": "关闭线改名"})
        self.assertEqual(code, 200)
        self.assertIn("关闭线改名", [t["title"] for t in self.ledger()["tasks"]])


class TestWrite(Base):
    def test_updates_title_only(self):
        code, body = self.post(GOOD)
        self.assertEqual(code, 200)
        task = self.ledger()["tasks"][0]
        self.assertEqual(task["title"], "新标题")
        self.assertEqual((task["pane"], task["created"], task["session"], task["id"]), ("w3J:pT3", "2026-11-15T10:00", "sess-1", 3))

    def test_preview_refuses_without_isolated_env(self):
        for env_patch, why in (({"TOWER_TASKS_FILE": ""}, "台账"),
                               ({"TOWER_TG_CHAT": "12345"}, "TG"),
                               ({"TOWER_PIN_CMD": None}, "置顶")):
            values = {key: value for key, value in env_patch.items() if value is not None}
            with self.subTest(why=why), mock.patch.dict(os.environ, values, clear=False):
                if env_patch.get("TOWER_PIN_CMD", "keep") is None:
                    os.environ.pop("TOWER_PIN_CMD", None)
                code, body = self.post(GOOD)
                self.assertEqual(code, 503)
                self.assertIn("拒绝写入", body)
        self.assertEqual(self.ledger()["tasks"][0]["title"], "旧标题")

    def test_non_object_body_is_400(self):
        """空 body / null / 坏 JSON 在路由层就被转成 None，这里也要 400 而不是抛栈。"""
        import tower_plugins.hub.web_ledger.mirror_ledger_title_api as api
        for body in (None, [], "x", 3):
            with self.subTest(body=body):
                code, text = api.post(body)
                self.assertEqual(code, 400)
                self.assertFalse(json.loads(text)["ok"])
                self.assertIn("JSON 对象", json.loads(text)["error"])

    def test_preview_skips_herdr(self):
        with mock.patch("subprocess.run") as run:
            code, body = self.post(GOOD)
        self.assertEqual(code, 200)
        self.assertFalse(run.called, "预览模式不许起 herdr 子进程")
        self.assertEqual(json.loads(body)["sync"]["state"], "skipped")

    def test_no_tg_topic_touch_in_preview(self):
        with mock.patch("tower_plugins.telegram.tg_api.tg_api") as tg:
            self.post(GOOD)
        self.assertFalse(tg.called)


class TestHerdrSync(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"TOWER_PREVIEW": "", "TOWER_HERDR_BIN": "herdr"})
        p.start()
        self.addCleanup(p.stop)

    def test_failed_sync_reported_not_hidden(self):
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="boom")):
            got = api.sync_title("3", "新标题", "w3J:pT3")
        self.assertEqual(got["state"], "failed")
        self.assertIn("boom", got["detail"])

    def test_pane_and_tab_renamed_with_number(self):
        calls = []

        def fake(argv, **kw):
            calls.append(argv)
            if argv[:3] == ["herdr", "pane", "get"]:
                return mock.Mock(returncode=0, stdout=json.dumps({"result": {"pane": {"tab_id": "w3J:t8R"}}}), stderr="")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch("subprocess.run", side_effect=fake):
            got = api.sync_title("3", "新标题", "w3J:pT3")
        self.assertEqual(got["state"], "synced")
        self.assertIn(["herdr", "pane", "rename", "w3J:pT3", "#3 新标题"], calls)
        self.assertIn(["herdr", "tab", "rename", "w3J:t8R", "#3 新标题"], calls)
        self.assertFalse([c for c in calls if c[:2] == ["herdr", "agent"]], "不许改 agent 寻址名")

    def test_pane_gone_is_skipped_not_faked(self):
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="no such pane")):
            got = api.sync_title("3", "新标题", "w3J:gone")
        self.assertEqual(got["state"], "skipped")
        self.assertIn("no such pane", got["detail"])

    def test_no_pane_is_skipped(self):
        with mock.patch("subprocess.run") as run:
            got = api.sync_title("3", "新标题", "")
        self.assertEqual(got["state"], "skipped")
        self.assertFalse(run.called)

    def test_offline_and_timeout_are_failed(self):
        for error in (OSError("offline"), api.subprocess.TimeoutExpired("herdr", 5)):
            with self.subTest(error=str(error)), mock.patch("subprocess.run", side_effect=error) as run:
                got = api.sync_title("3", "新标题", "w3J:pT3")
                self.assertEqual(got["state"], "failed")
                self.assertTrue(got["detail"])
                run.assert_called_once()

    def test_invalid_query_response_is_failed_without_rename(self):
        for text in ("not-json", "[]", "{}", '{"result": []}', '{"result": {"pane": {}}}',
                     '{"result": {"pane": {"tab_id": 3}}}'):
            with self.subTest(text=text), mock.patch("subprocess.run", return_value=mock.Mock(
                    returncode=0, stdout=text, stderr="")) as run:
                got = api.sync_title("3", "新标题", "w3J:pT3")
                self.assertEqual(got["state"], "failed")
                self.assertTrue(got["detail"])
                run.assert_called_once()

    def test_rename_failures_are_failed(self):
        query = mock.Mock(returncode=0, stdout=json.dumps({"result": {"pane": {"tab_id": "w3J:t8R"}}}))
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        failed = mock.Mock(returncode=1, stdout="", stderr="rename failed")
        for results in ((query, failed, ok), (query, ok, failed)):
            with self.subTest(results=results), mock.patch("subprocess.run", side_effect=results) as run:
                got = api.sync_title("3", "新标题", "w3J:pT3")
                self.assertEqual(got["state"], "failed")
                self.assertIn("rename failed", got["detail"])
                self.assertEqual(run.call_count, 3)

    def test_herdr_path_is_read_at_each_call(self):
        query = mock.Mock(returncode=0, stdout=json.dumps({"result": {"pane": {"tab_id": "w3J:t8R"}}}))
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        for path in ("/first/herdr", "/second/herdr"):
            with self.subTest(path=path), mock.patch.dict(os.environ, {"TOWER_HERDR_BIN": path}), \
                    mock.patch("subprocess.run", side_effect=(query, ok, ok)) as run:
                self.assertEqual(api.sync_title("3", "新标题", "w3J:pT3")["state"], "synced")
                self.assertEqual([call.args[0][0] for call in run.call_args_list], [path] * 3)


if __name__ == "__main__":
    unittest.main()
