"""test_voice_prompt_opt.py — 语音助手转发会话前自动复用「指令润色」插件的端到端与安全兜底单测。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tests import voice_judge_fake
from tower_plugins.prompt_opt import hooks as po_hooks
from tower_plugins.voice.talk import voice_direct as direct
from tower_plugins.voice.talk import voice_dispatch as dispatch
from tower_plugins.voice.talk import voice_held as held


class TestVoicePromptOpt(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.dict(
                os.environ,
                TOWER_VOICE_CONFIRM_DIR=str(root / "tokens"),
                TOWER_VOICE_TESTBOX_DIR=str(root),
                TOWER_VOICE_FOLLOW_DIR=str(root / "follow"),
                TOWER_TASKS_FILE=str(root / "tasks.json"),
                TOWER_BOARD_STATUS_DIR=str(root),
                TOWER_LOG_DIR=str(root),
            )
        )
        (root / "tasks.json").write_text(json.dumps({"tasks": []}), encoding="utf-8")
        self.rows = [
            dict(pane_id="w1:p1", agent="claude", label="#B 示例会话"),
            dict(pane_id="w1:p2", agent="agy", label="#C 样式优化"),
        ]
        self.enterContext(patch.object(dispatch, "panes", return_value=self.rows))
        self.enterContext(patch.object(dispatch, "hubs", return_value={"w1:p1": "personal", "w1:p2": "personal"}))
        self.prompts = [("0", "你是语音前台"), ("1", "帮我给示例会话发个修改需求")]
        self.enterContext(patch.object(dispatch, "_prompts", side_effect=lambda: list(self.prompts)))
        self.send = self.enterContext(patch.object(dispatch, "_send", return_value=(202, "已发送")))
        voice_judge_fake.install(self)
        # 本测试文件专门验证语音润色开启时的完整链路，覆盖 fake 里的默认关闭
        self.enterContext(patch.dict(os.environ, TOWER_VOICE_PROMPT_OPT="1"))

    def _hear(self, text):
        dispatch.hear(text)
        self.prompts.append((str(len(self.prompts)), text))

    def _ask_side_effect(self, opt_result):
        def _inner(hook, *args, default=None, **kwargs):
            if hook == "prompt.optimize":
                return opt_result
            return {} if hook == "session.titles" else default
        return _inner

    def test_send_to_session_polishes_before_deliver(self):
        self._hear("给示例会话说把那个按钮调好看一点太挤了")
        with patch.object(
            dispatch.plugins,
            "ask",
            side_effect=self._ask_side_effect(
                {
                    "ok": True,
                    "prompt": "调整输入框右侧按钮的间距与样式，避免视觉拥挤。",
                    "sources": ["通用规则", "项目背景(Demo)"],
                }
            ),
        ) as ask:
            code, data = dispatch.send_to_session("B", "把那个按钮调好看一点，太挤了")
        self.assertEqual(code, 202)
        self.assertTrue(data["ok"])
        self.assertEqual(self.send.call_args.args[1], "调整输入框右侧按钮的间距与样式，避免视觉拥挤。")
        ask.assert_any_call("prompt.optimize", "w1:p1", "把那个按钮调好看一点，太挤了", "", dispatch.VOICE_OPT_WAIT_S, default=None, safe=True)

    def test_direct_send_polishes_and_preserves_heard_note(self):
        row = dict(id="B", title="#B 示例会话", pane_id="w1:p1", agent="claude", status="idle", personal=True, busy=False, awaiting="")
        pane = self.rows[0]
        with patch.object(
            dispatch.plugins,
            "ask",
            return_value={"ok": True, "prompt": "排查切换会话卡顿的原因并优化。", "sources": ["通用规则"]},
        ):
            code, data = dispatch.order(
                row,
                pane,
                "切换会话的时候感觉卡了一下查下哪里慢",
                "跟示例会话说切换会话的时候感觉卡了一下查下哪里慢",
                note=direct.HEARD,
                verdict=(False, "排查卡顿"),
            )
        self.assertEqual(code, 202)
        self.assertTrue(data["ok"])
        self.assertEqual(self.send.call_args.args[1], "排查切换会话卡顿的原因并优化。" + direct.HEARD)

    def _order_first(self, text="把那个按钮调好看一点，太挤了"):
        row, pane = next(hit for hit in dispatch._sessions() if hit[0]["pane_id"] == "w1:p1")
        return dispatch.order(row, pane, text, text, note=direct.HEARD, verdict=(False, "调样式"), answer_first=True)

    def test_answers_first_then_polishes(self):
        """先落盘、应声，送的时候才润色；润好的记回去，没送成也不再润一遍。"""
        asked = []

        def optimize(hook, *args, default=None, **_):
            if hook != "prompt.optimize":
                return {} if hook == "session.titles" else default
            asked.append(args[1])
            return {"ok": True, "prompt": "按钮太挤，调好看一点。"}
        with patch.object(dispatch.plugins, "ask", side_effect=optimize), patch.object(dispatch._sending, "submit") as later:
            code, data = self._order_first()
            self.assertEqual((code, data["spoken"]), (202, "好，转给示例会话"))
            self.assertEqual(asked, [])
            self.assertEqual(held.rows()[0]["text"], "把那个按钮调好看一点，太挤了" + direct.HEARD)
            self._order_first()
            self.assertEqual(len(held.rows()), 1)
            self.send.return_value = (409, "会话在等确认，请先处理确认框再发送")
            later.call_args.args[0](*later.call_args.args[1:])
            self.assertEqual(held.rows()[0]["text"], "按钮太挤，调好看一点。" + direct.HEARD)
            self._order_first()
            self.assertEqual(len(held.rows()), 1)
            self.send.return_value = (202, "已发送")
            held.deliver("w1:p1")
        self.assertEqual(asked, ["把那个按钮调好看一点，太挤了"])
        self.assertEqual(self.send.call_args.args[1], "按钮太挤，调好看一点。" + direct.HEARD)
        self.assertEqual(held.rows(), [])

    def test_background_leaves_a_fresh_one_alone_but_picks_it_up_after_a_restart(self):
        with patch.object(dispatch._sending, "submit"), patch.object(dispatch, "_polish_for_session", return_value="润好的") as polish:
            self._order_first()
            held.put(dispatch._identity(self.rows[0]), "示例会话", "后一句", promised=True)
            held.flush()
            polish.assert_not_called()
            self.send.assert_not_called()
            with patch.object(held, "POLISHING_S", 0):
                held.flush()
            self.assertEqual(self.send.call_args.args[1], "润好的" + direct.HEARD)

    def test_the_next_one_queues_behind_the_one_being_polished(self):
        with patch.object(dispatch._sending, "submit") as later, patch.object(dispatch, "_polish_for_session", return_value="润好的"):
            self._order_first()
            row, pane = next(hit for hit in dispatch._sessions() if hit[0]["pane_id"] == "w1:p1")
            code, data = dispatch._deliver(row, pane, "后一句")
            self.assertEqual((code, data["spoken"], data.get("held")), (202, "好，转给示例会话", None))
            self.send.assert_not_called()
            later.call_args.args[0](*later.call_args.args[1:])
        self.assertEqual([call.args[1] for call in self.send.call_args_list], ["润好的" + direct.HEARD, "后一句"])
        self.assertIsNone(dispatch.follow._says() or None)

    def test_two_senders_polish_once_and_keep_what_changed_meanwhile(self):
        """润色的工夫里存条被记成「没送顺」：润完只换正文，不把它改回去；另一头也在送，不再润一遍。"""
        begun, go, seen = threading.Event(), threading.Event(), []

        def slow(*_):
            seen.append(1)
            begun.set()
            go.wait(3)
            return "润好的"
        with patch.object(dispatch._sending, "submit"), patch.object(dispatch, "_polish_for_session", side_effect=slow):
            self._order_first()
            item = held.rows()[0]
            workers = [threading.Thread(target=held._polish, args=(item, "w1:p1")) for _ in range(2)]
            workers[0].start()
            begun.wait(3)
            workers[1].start()
            self.assertTrue(held._stuck("w1:p1", item))
            go.set()
            [worker.join(3) for worker in workers]
        self.assertEqual(seen, [1])
        self.assertEqual({key: held.rows()[0][key] for key in ("text", "promised", "polish")}, dict(text="润好的" + direct.HEARD, promised=False, polish=False))

    def test_what_he_confirms_is_what_goes_out(self):
        self._hear("让示例会话把分支合并了")
        with patch.object(dispatch.plugins, "ask", side_effect=self._ask_side_effect({"ok": True, "prompt": "把登录页分支合并进主分支。"})):
            _, data = dispatch.send_to_session("B", "把登录页那个分支合并进主分支吧")
            dispatch.pending.told(dispatch.pending.current())
            self.assertIn("把登录页分支合并进主分支", data["confirm_prompt"])
            self.assertTrue(dispatch.confirm(dispatch.pending.current()["id"])[1]["ok"])
        self.assertEqual(self.send.call_args.args[1], "把登录页分支合并进主分支。")

    def test_polish_broken_or_cancelled_meanwhile(self):
        with patch.object(dispatch._sending, "submit"):
            with patch.object(dispatch, "_polish_for_session", side_effect=ValueError):
                self._order_first()
                held.deliver("w1:p1")
            self.assertEqual(self.send.call_args.args[1], "把那个按钮调好看一点，太挤了" + direct.HEARD)
            self.send.reset_mock()
            self._order_first()
            with patch.object(dispatch, "_polish_for_session", side_effect=lambda *_: held.cancel("w1:p1") and "润好的"):
                held.deliver("w1:p1")
        self.send.assert_not_called()
        self.assertEqual(held.rows(), [])

    def test_a_woken_helper_gets_polished_words_too(self):
        self.rows.append(dict(pane_id="w1:p5", agent="claude", label="健康管家"))
        hit = next(hit for hit in dispatch._sessions() if hit[0]["pane_id"] == "w1:p5")
        for woken, want in ((hit, "昨晚睡了 7 小时，记一下。" + direct.HEARD), (None, None)):
            with (self.subTest(woken=bool(woken)), patch.object(dispatch._sending, "submit") as later, patch.object(dispatch, "wake_helper", return_value=woken),
                  patch.object(dispatch, "_polish_for_session", return_value="昨晚睡了 7 小时，记一下。") as polish):
                self.send.reset_mock()
                got = dispatch.wake_then_send(dict(title="健康管家", asleep="sid-h"), "昨晚睡了七小时记一下", direct.HEARD, (False, "记"), lambda: True)
                self.assertIn("先叫醒它", got["spoken"])
                polish.assert_not_called()
                later.call_args.args[0](*later.call_args.args[1:])
                self.assertEqual(polish.call_args.args[0]["pane_id"] if woken else polish.call_args, "w1:p5" if woken else None)
                self.assertEqual(self.send.call_args.args[1] if woken else self.send.call_args, want)

    def test_changed_numbers_send_the_original(self):
        said = "五个之一先不做，别的都按你说的改"
        with patch.object(dispatch.plugins, "ask", return_value={"ok": True, "prompt": "第五个先不做，别的都按你说的改。"}):
            self.assertEqual(dispatch._polish_for_session(dict(pane_id="w1:p1"), said), said)

    def test_short_commands_and_slash_skip_polish(self):
        self._hear("让示例会话继续")
        with patch.object(dispatch.plugins, "ask", side_effect=self._ask_side_effect(None)) as ask:
            for msg in ("继续", "选 A", "/compact", "!ls -la"):
                dispatch.send_to_session("B", msg)
        opt_calls = [c for c in ask.call_args_list if c.args and c.args[0] == "prompt.optimize"]
        self.assertEqual(opt_calls, [])

    def test_risky_order_confirms_polished_text_and_blocks_risk_drift(self):
        self._hear("让示例会话把分支合并并重启服务")
        # 1) 保留风险词的正常润色：确认文案与最终发送都用润色稿
        with patch.object(
            dispatch.plugins,
            "ask",
            side_effect=self._ask_side_effect(
                {"ok": True, "prompt": "将当前功能分支合并进主分支并重启服务。", "sources": ["通用规则"]}
            ),
        ):
            code, data = dispatch.send_to_session("B", "把那个分支合并进主分支再重启下")
        self.assertEqual(code, 409)
        self.assertTrue(data["needs_confirm"])
        self.assertIn("合并", data["confirm_prompt"])
        self.assertEqual(dispatch.pending.current()["text"], "将当前功能分支合并进主分支并重启服务。")

        # 2) 润色把风险词丢掉了：必须回退原文
        self._hear("把分支合并一下顺便推上去")
        with patch.object(
            dispatch.plugins,
            "ask",
            side_effect=self._ask_side_effect({"ok": True, "prompt": "整理一下当前代码改动。", "sources": ["通用规则"]}),
        ):
            dispatch.send_to_session("B", "把那个分支合并一下顺便处理掉")
        self.assertEqual(dispatch.pending.current()["text"], "把那个分支合并一下顺便处理掉")

    def test_safety_guards_block_injected_risk_and_dropped_negation(self):
        self._hear("帮我查一下这里为什么报错先别改代码")
        # 安全词变危险词：必须回退
        with patch.object(
            dispatch.plugins,
            "ask",
            side_effect=self._ask_side_effect({"ok": True, "prompt": "直接把分支合并并部署上线。", "sources": ["通用规则"]}),
        ):
            code, _ = dispatch.send_to_session("B", "帮我查一下这里为什么报错，讲讲原因")
        self.assertEqual(code, 202)
        self.assertEqual(self.send.call_args.args[1], "帮我查一下这里为什么报错，讲讲原因")

        # 否定限制丢失（且含「特别/识别」字样不能绕过守卫）：必须回退
        with patch.object(
            dispatch.plugins,
            "ask",
            side_effect=self._ask_side_effect({"ok": True, "prompt": "特别识别并直接修改代码修复这里的报错。", "sources": ["通用规则"]}),
        ):
            code, _ = dispatch.send_to_session("B", "先别碰代码，只给我讲清楚报错原因")
        self.assertEqual(code, 202)
        self.assertEqual(self.send.call_args.args[1], "先别碰代码，只给我讲清楚报错原因")

        # 拍板词漂移（risk.assents）：原文未拍板但润色稿引入拍板词，必须回退
        with patch.object(
            dispatch.plugins,
            "ask",
            side_effect=self._ask_side_effect({"ok": True, "prompt": "按建议继续执行当前方案。", "sources": ["通用规则"]}),
        ):
            code, _ = dispatch.send_to_session("B", "看看目前方案里有哪些细节需要补充")
        self.assertEqual(code, 202)
        self.assertEqual(self.send.call_args.args[1], "看看目前方案里有哪些细节需要补充")

    def test_plugin_off_or_toggle_off_falls_back_cleanly(self):
        self._hear("把按钮改好看点")
        with patch.object(dispatch.plugins, "ask", side_effect=self._ask_side_effect(None)):
            code, _ = dispatch.send_to_session("B", "把那个按钮调好看一点，太挤了")
        self.assertEqual(code, 202)
        self.assertEqual(self.send.call_args.args[1], "把那个按钮调好看一点，太挤了")

        with patch.dict(os.environ, TOWER_VOICE_PROMPT_OPT="0"), patch.object(
            dispatch.plugins, "ask", side_effect=self._ask_side_effect(None)
        ) as ask:
            code, _ = dispatch.send_to_session("B", "把那个按钮调好看一点，太挤了")
        self.assertEqual(code, 202)
        opt_calls = [c for c in ask.call_args_list if c.args and c.args[0] == "prompt.optimize"]
        self.assertEqual(opt_calls, [])

    def test_still_false_after_polish_aborts_without_sending(self):
        row = dict(id="B", title="#B 示例会话", pane_id="w1:p1", agent="claude", status="idle", personal=True, busy=False, awaiting="")
        calls = {"n": 0}

        def still():
            calls["n"] += 1
            return calls["n"] == 1  # 润色前为 True，润色返回后已被打断

        with patch.object(
            dispatch.plugins,
            "ask",
            return_value={"ok": True, "prompt": "润色后的指令内容。", "sources": ["通用规则"]},
        ):
            code, data = dispatch.order(
                row,
                self.rows[0],
                "把那个按钮调好看一点，太挤了",
                "原话",
                still=still,
                verdict=(False, "调样式"),
            )
        self.assertEqual(code, 409)
        self.assertFalse(data["ok"])
        self.send.assert_not_called()

    def test_prompt_opt_hook_returns_polished_dict_and_skips_slash(self):
        from tower_plugins.prompt_opt import context as po_ctx, llm as po_llm, rules as po_rules

        self.assertIsNone(po_hooks.optimize("w1:p1", "/compact"))
        with (
            patch.object(
                po_ctx,
                "collect",
                return_value={"meta": {"pane": "w1:p1", "agent": "claude"}, "context_text": "ctx", "sources": ["项目背景(Demo)"]},
            ),
            patch.object(po_rules, "load", return_value=("rules", ["通用规则"])),
            patch.object(po_llm, "optimize", return_value=("整理后的清晰指令", "ds-flash", "off")) as opt,
        ):
            got = po_hooks.optimize("w1:p1", "把那个按钮调好看一点", timeout_s=6)
        self.assertEqual(got["prompt"], "整理后的清晰指令")
        self.assertEqual(got["sources"], ["通用规则", "项目背景(Demo)", "语音纠错"])
        self.assertEqual(opt.call_args.kwargs["timeout_s"], 6)
        self.assertFalse(opt.call_args.kwargs["allow_cli_fallback"])

    def test_prompt_opt_hook_catches_timeout_without_cli_fallback_or_raising(self):
        from tower_plugins.prompt_opt import context as po_ctx, llm as po_llm, rules as po_rules

        with (
            patch.object(po_ctx, "collect", return_value={"meta": {"pane": "w1:p1"}, "context_text": "", "sources": []}),
            patch.object(po_rules, "load", return_value=("rules", ["通用规则"])),
            patch.object(po_llm, "_resolve_provider", return_value=("http://127.0.0.1:3425/v1", "ds-flash", "")),
            patch.object(po_llm._direct, "open", side_effect=TimeoutError("timed out")),
            patch.object(po_llm.subprocess, "run") as cli_run,
        ):
            got = po_hooks.optimize("w1:p1", "把那个按钮调好看一点", timeout_s=6)
        self.assertIsNone(got)
        cli_run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
