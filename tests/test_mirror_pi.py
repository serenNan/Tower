"""pi 会话页补数：模型/档位/上下文用量/额度/工具行/「正在做什么」，全部用临时构造的 pi 记录，不碰 ~/.pi。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_activity as mirror_activity  # noqa: E402
import tower_app.features.web.chat.mirror_ctx as mirror_ctx  # noqa: E402
import tower_plugins.ai_pi.records as mirror_pi  # noqa: E402
import tower_app.features.web.chat.mirror_status_fill as mirror_status_fill  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as mirror_status_line  # noqa: E402
import tower_app.features.web.chat.mirror_tools as mirror_tools  # noqa: E402
from tower_app.features.web.core import message_rows  # noqa: E402

MODEL = "workbuddy/deepseek-v4.1-flash"
UNKNOWN = {"model": None, "effort": None, "five": None, "seven": None, "source": "unknown", "runtime": "pi"}


def rec(kind, **kw):
    return json.dumps(dict({"type": kind, "timestamp": 1794417698347}, **kw))


def assistant(tokens=74646, model=MODEL, effort="medium"):
    return rec("message", message={
        "role": "assistant", "provider": "wb-local", "model": model, "thinkingLevel": effort,
        "usage": {"input": 920, "output": 382, "cacheRead": 73344, "totalTokens": tokens},
        "content": [{"type": "text", "text": "好"}]})


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "s.jsonl")
        mirror_pi._C.clear()
        mirror_pi._M.clear()
        mirror_pi._MKEY = None
        # Magpie 的模型表是本机缓存（随机器、随缓存内容变），不能当真值读：给死一份声明，
        # 让每个用例都拿同一张表，包括没显式 mock 的 card/status 路径
        self.magpie = {MODEL: {"id": MODEL, "display_name": "DeepSeek-V4.1-Flash"}}
        patcher = mock.patch.object(mirror_pi, "_magpie", lambda mid: self.magpie.get(mid, {}))
        patcher.start()
        self.addCleanup(patcher.stop)
        # models() 默认读 ~/.pi/agent/models.json，换台机器就变（窗口/显示名跟着变）：
        # 指到本临时目录下一个不存在的文件，读不到即空表；要表就用 self.models() 或自己 patch。
        env = mock.patch.dict(os.environ, {"TOWER_PI_MODELS": os.path.join(self.tmp.name, "no-models.json")})
        env.start()
        self.addCleanup(env.stop)

    def write(self, *lines):
        Path(self.path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return self.path

    def models(self, doc):
        p = os.path.join(self.tmp.name, "models.json")
        Path(p).write_text(json.dumps(doc), encoding="utf-8")
        with mock.patch.dict(os.environ, {"TOWER_PI_MODELS": p}):
            return mirror_pi.models()


class TestLatest(Base):
    def test_last_assistant_wins(self):
        self.write(rec("session", cwd="/tmp"), rec("model_change", provider="wb-local", modelId=MODEL),
                   rec("thinking_level_change", thinkingLevel="high"),
                   assistant(1000, effort="low"), assistant(74646))
        got = mirror_pi.latest(self.path)
        self.assertEqual((got["model_id"], got["effort"], got["used"]), (MODEL, "medium", 74646))
        self.assertEqual(got["model"], mirror_pi.label(MODEL))
        self.assertAlmostEqual(got["at"], 1794417698.347, places=3)

    def test_change_records_alone_fill_model_and_effort(self):
        self.write(rec("session", cwd="/tmp"), rec("model_change", modelId=MODEL),
                   rec("thinking_level_change", thinkingLevel="low"))
        got = mirror_pi.latest(self.path)
        self.assertEqual((got["model_id"], got["effort"]), (MODEL, "low"))
        self.assertIsNone(got["used"])

    def test_empty_or_broken_file(self):
        self.assertIsNone(mirror_pi.latest(self.write(rec("session", cwd="/tmp"))))
        self.assertIsNone(mirror_pi.latest(os.path.join(self.tmp.name, "nope.jsonl")))
        Path(self.path).write_text("not json\n", encoding="utf-8")
        self.assertIsNone(mirror_pi.latest(self.path))

    def test_cached_until_file_changes(self):
        self.write(assistant(10))
        self.assertEqual(mirror_pi.latest(self.path)["used"], 10)
        self.write(assistant(20))
        self.assertEqual(mirror_pi.latest(self.path)["used"], 20)


class TestModelTable(Base):
    def test_home_model_config_is_not_read(self):
        # 隔离自检：本模块不读 ~/.pi/agent/models.json（本机那份有 contextWindow 1000000 等本机数据，
        # 换台机器就变）。这条一杠没隔离就红。
        self.assertEqual(mirror_pi.models(), {})

    def test_window_defaults_to_pi_default_and_prefers_config(self):
        with mock.patch.object(mirror_pi, "models", lambda path=None: {}):
            self.assertEqual(mirror_pi.window(MODEL), 128_000)
        table = self.models({"providers": {"wb-local": {"models": [
            {"id": MODEL, "name": "DeepSeek V4.1 Flash"}, {"id": "x/y", "contextWindow": 32_000}]}}})
        with mock.patch.object(mirror_pi, "models", lambda path=None: table):
            self.assertEqual(mirror_pi.window(MODEL), 128_000)
            self.assertEqual(mirror_pi.window("x/y"), 32_000)
            self.assertEqual(mirror_pi.window(""), 128_000)

    def test_label_prefers_magpie_then_config_then_bare_id(self):
        table = self.models({"providers": {"wb-local": {"models": [{"id": MODEL, "name": "配置名"},
                                                               {"id": "wb-local/other", "name": "配置名"}]}}})
        # Magpie 声明优先（表由 Base.setUp 固定），配置名是它的下游回落；这里显式传同一张表，
        # 让“优先级”在用例里看得见，而不是倚赖 Base 默认值的副作用
        magpie = {MODEL: {"id": MODEL, "display_name": "DeepSeek-V4.1-Flash"}}
        with mock.patch.object(mirror_pi, "models", lambda path=None: table), \
                mock.patch.object(mirror_pi, "_magpie", lambda mid: magpie.get(mid, {})):
            self.assertEqual(mirror_pi.label(MODEL), "DeepSeek-V4.1-Flash")  # Magpie 声明优先，与 OpenCode 同口径
            self.assertEqual(mirror_pi.label("wb-local/other"), "配置名")
            self.assertEqual(mirror_pi.label("wb-local/unknown"), "unknown")
            self.assertEqual(mirror_pi.label(""), "")
        with mock.patch.object(mirror_pi, "models", lambda path=None: {}), \
                mock.patch.object(mirror_pi, "_magpie", lambda mid: {}):
            self.assertEqual(mirror_pi.label(MODEL), "deepseek-v4.1-flash")


class TestCredits(Base):
    WB = {"available": True, "remaining": 1427.69, "total": 2000, "read_at": 1794417698.347}

    def test_reuses_workbuddy_pool(self):
        import tower_plugins.quota.mirror_quota as _mq
        with mock.patch.object(_mq, "snapshot", lambda: {"workbuddy": self.WB}):
            self.assertEqual(mirror_pi.credits(), {"remaining": 1427.69, "total": 2000, "read_at": 1794417698.347})

    def test_unavailable_is_none(self):
        import tower_plugins.quota.mirror_quota as _mq
        for wb in ({"available": None, "remaining": 1, "total": 2, "reason": "unknown"},
                   {"available": False, "remaining": 1, "total": 2},
                   {"available": True, "remaining": None, "total": 2},
                   {"available": True, "remaining": 1, "total": 0},
                   {"available": True, "remaining": "1", "total": 2},
                   {"available": True, "remaining": True, "total": 2}, {}):
            with self.subTest(wb=wb), mock.patch.object(_mq, "snapshot",
                                                       lambda wb=wb: {"workbuddy": wb}):
                self.assertIsNone(mirror_pi.credits())
        with mock.patch.object(_mq, "snapshot", lambda: {}):
            self.assertIsNone(mirror_pi.credits())


class TestCard(Base):
    def test_ring_uses_128k_window(self):
        self.write(rec("session", cwd="/tmp"), assistant(95421))
        with mock.patch.object(mirror_pi, "models", lambda path=None: {}), \
                mock.patch.object(mirror_pi, "credits", lambda: None), \
                mock.patch("tower_plugins.git_changes.mirror_git.info", lambda p, cwd="": {"branch": "b"}):
            card = mirror_ctx.card({"agent": "pi"}, self.path)
        self.assertEqual((card["pct"], card["used"], card["win"]), (75, 95421, 128_000))
        self.assertEqual((card["model"], card["effort"], card["git"]), ("DeepSeek-V4.1-Flash", "medium", {"branch": "b"}))
        self.assertIsNone(card["balance"])

    def test_balance_when_pool_available(self):
        self.write(assistant(1000))
        with mock.patch.object(mirror_pi, "credits", lambda: {"remaining": 1427.69, "total": 2000, "read_at": None}):
            self.assertEqual(mirror_pi.card({"agent": "pi"}, self.path)["balance"]["value"], "剩余 1427.69 / 2000 积分")

    def test_no_records_no_card(self):
        self.write(rec("session", cwd="/tmp"))
        self.assertIsNone(mirror_ctx.card({"agent": "pi"}, self.path))
        self.assertIsNone(mirror_ctx.card({"agent": "opencode"}, self.path))


class TestHeadCwd(Base):
    def test_cwd_from_first_line(self):
        self.write(rec("session", cwd="/Users/x/proj"), assistant())
        self.assertEqual(message_rows.head_cwd(self.path), "/Users/x/proj")

    def test_rejects_relative_or_missing(self):
        self.write(rec("session", cwd="relative"))
        self.assertIsNone(message_rows.head_cwd(self.path))
        self.write(assistant())
        self.assertIsNone(message_rows.head_cwd(self.path))
        self.assertIsNone(message_rows.head_cwd(None))


class TestStatusLine(Base):
    def test_pi_fills_model_effort_and_credits(self):
        self.write(rec("session", cwd="/tmp"), assistant())
        wb = {"available": True, "remaining": 1427.69, "total": 2000, "read_at": None}
        import tower_plugins.quota.mirror_quota as _mq
        with mock.patch.object(_mq, "snapshot", lambda: {"workbuddy": wb}):
            st = mirror_status_fill.fill(UNKNOWN, {"agent": "pi"}, self.path)
        self.assertEqual((st["model"], st["effort"], st["source"]), ("DeepSeek-V4.1-Flash", "medium", "record"))
        self.assertEqual([k for k, _ in mirror_status_line.display(st)],
                         ["模型", "思考", "积分"])
        self.assertIn("剩余 1427.69/2000", mirror_status_line.render(st))

    def test_stale_pool_keeps_unknown_credits(self):
        self.write(assistant())
        wb = {"available": None, "remaining": None, "total": None, "stale": True, "reason": "unknown"}
        import tower_plugins.quota.mirror_quota as _mq
        with mock.patch.object(_mq, "snapshot", lambda: {"workbuddy": wb}):
            st = mirror_status_fill.fill(UNKNOWN, {"agent": "pi"}, self.path)
        self.assertNotIn("credits", st)
        self.assertEqual([(k, v) for k, v in mirror_status_line.display(st)][-1], ("积分", "未知"))

    def test_other_runtimes_untouched(self):
        codex = dict(UNKNOWN, runtime="codex")
        self.assertEqual(mirror_status_fill.fill(codex, {"agent": "codex", "sid": "nope"}, None), codex)


class TestTools(Base):
    def acc(self, *lines, agent="pi"):
        objs = [json.loads(x) for x in lines]
        a = mirror_tools.Acc(objs)
        for o in objs:
            a.take(o)
        return a

    def test_edit_diff_from_arguments(self):
        a = self.acc(
            rec("message", message={"role": "assistant", "content": [
                {"type": "toolCall", "id": "c1", "name": "edit", "arguments": {
                    "path": "/tmp/a.py", "edits": [{"oldText": "a = 1", "newText": "a = 2"}]}}]}),
            rec("message", message={"role": "toolResult", "toolCallId": "c1", "toolName": "edit",
                                    "content": [{"type": "text", "text": "ok"}]}))
        t = a.shown[-1]
        self.assertEqual((t["kind"], t["arg"], t["status"]), ("edit", "/tmp/a.py", "ok"))
        self.assertEqual((t["diff"]["add"], t["diff"]["del"]), (1, 1))

    def test_codemode_named_after_called_tool(self):
        a = self.acc(rec("message", message={"role": "assistant", "content": [
            {"type": "toolCall", "id": "c2", "name": "codemode", "arguments": {
                "code": "const r = await tools.mcp__tower_messages__list_agents({});\nreturn text(r);"}}]}))
        self.assertEqual(a.shown[-1]["kind"], "codemode")
        self.assertIn("list_agents", a.shown[-1]["arg"])

    def test_plain_tools_map_to_existing_kinds(self):
        a = self.acc(rec("message", message={"role": "assistant", "content": [
            {"type": "toolCall", "id": "c3", "name": "bash", "arguments": {"command": "ls -1"}},
            {"type": "toolCall", "id": "c4", "name": "read", "arguments": {"path": "/tmp/b"}},
            {"type": "toolCall", "id": "c5", "name": "write", "arguments": {"path": "/tmp/c", "content": "hi"}}]}))
        self.assertEqual([(t["kind"], t["arg"]) for t in a.shown],
                         [("bash", "ls -1"), ("read", "/tmp/b"), ("write", "/tmp/c")])
        self.assertEqual(a.shown[-1]["diff"]["add"], 1)

    def test_error_result_marks_failure(self):
        a = self.acc(
            rec("message", message={"role": "assistant", "content": [
                {"type": "toolCall", "id": "c6", "name": "bash", "arguments": {"command": "false"}}]}),
            rec("message", message={"role": "toolResult", "toolCallId": "c6", "toolName": "bash",
                                    "isError": True, "content": [{"type": "text", "text": "boom"}]}))
        self.assertEqual((a.shown[-1]["status"], a.shown[-1]["kind"]), ("err", "bash"))


class TestActivity(Base):
    def step(self, *lines):
        return mirror_activity.last_step(list(lines))

    def test_running_tool(self):
        got = self.step(rec("message", message={"role": "assistant", "content": [
            {"type": "toolCall", "id": "c", "name": "bash", "arguments": {"command": "pytest -q"}}]}))
        self.assertEqual(got, {"k": "正在执行命令", "v": "pytest -q"})

    def test_codemode_and_thinking(self):
        got = self.step(rec("message", message={"role": "assistant", "content": [
            {"type": "toolCall", "id": "c", "name": "codemode", "arguments": {"code": "x"}}]}))
        self.assertEqual(got["k"], "正在调工具")
        self.assertEqual(self.step(rec("message", message={"role": "assistant", "content": [{"type": "text", "text": "想"}]})),
                         {"k": "思考中…", "v": ""})
        self.assertIsNone(self.step(rec("session", cwd="/tmp")))


if __name__ == "__main__":
    unittest.main()
