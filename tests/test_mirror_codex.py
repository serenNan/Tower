"""Codex 子 pane 的归属、只读展示与长轮询；herdr 和文件 IO 全 mock。"""
import json
import sys
import unittest
import tower_app.features.web.chat.mirror_panel as _docs_panel
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as ms
import tower_app.features.web.home.mirror_list as mirror_list
import tower_app.features.web.core.mirror_wait as mirror_wait


def pane(n, agent="claude", tab="w:t1", **kw):
    return dict(pane_id=f"w:p{n}", workspace_id="w", tab_id=tab, agent=agent,
                agent_session={"value": f"sid-{n}"}, agent_status="idle", label=f"会话{n}", **kw)


def groups(panes):
    def herdr(*args):
        return json.dumps({"result": {"panes": panes, "workspaces": []}})
    import tower_plugins.ai_codex.desktop as codex_desktop
    with mock.patch.object(ms, "_SESSION_CACHE", None), mock.patch.object(ms.pb, "_herdr", herdr), mock.patch.object(codex_desktop, "merge"):
        return ms.sessions()


class TestCodexOwnership(unittest.TestCase):
    def test_codex_without_parent_evidence_is_listed_independently(self):
        g = groups([pane("C", "codex"), pane("B"), pane("2"), pane("3", "codex"),
                    pane("D", "codex", tab="other"), pane("4", "codex", tab=None),
                    pane("1", agent="shell"), pane("6", "codex"), pane("A", "codex")])
        parents = {p["id"]: p for _, ps in g for p in ps}
        self.assertEqual(set(parents), {"w:pB", "w:p2", "w:p1", "w:pC", "w:p3", "w:pD", "w:p4", "w:p6", "w:pA"})
        self.assertFalse(parents["w:p2"].get("codex"))
        self.assertFalse(parents["w:pB"].get("codex"))
        self.assertFalse(parents["w:p1"].get("codex"))

    def test_explicit_parent_is_used_instead_of_pane_distance(self):
        a, b = pane("1"), pane("3")
        outsider = pane("2", "codex")
        outsider["pane_id"] = "other:p2"
        outsider["workspace_id"] = "other"
        g = groups([b, pane("2", "codex", parent_thread_id="sid-1"), a, outsider])
        self.assertEqual([p["id"] for p in g[0][1][1].get("codex", [])], ["w:p2"])

    def test_no_session_still_has_status_and_cannot_send(self):
        child = pane("2", "codex", parent_thread_id="sid-1")
        child.pop("agent_session")
        g = groups([pane("1"), child])
        self.assertEqual(g[0][1][0].get("codex", [{}])[0].get("status"), "空闲")
        with mock.patch.object(ms, "sessions", return_value=g), mock.patch.object(ms.subprocess, "run") as run:
            self.assertEqual(ms.send("w:p2", "不要发")[0], 404)
            run.assert_not_called()


def record(kind, payload):
    return json.dumps(dict(type=kind, payload=payload)).encode()


def answer(text, phase="final_answer", role="assistant"):
    return record("response_item", dict(type="message", role=role, phase=phase,
                                       content=[dict(type="output_text", text=text)]))


class TestCodexReplies(unittest.TestCase):
    def setUp(self):
        import tower_app.features.sessions.runtimes.mirror_codex as cx
        self.cx = cx
        self.child = dict(id="w:p2", sid="s2", agent="codex", name="执行 <x>", status="在跑")
        self.enterContext(mock.patch.object(cx, "transcript_path", return_value="/mock/codex.jsonl"))
        self.enterContext(mock.patch.object(cx.os, "stat", return_value=mock.Mock(st_mtime=1800000000, st_mtime_ns=1, st_size=3)))
        self.enterContext(mock.patch.dict(cx.mc._MC, {}, clear=True))

    def read(self, lines, whole=True):
        with mock.patch.object(self.cx, "_tail_lines", return_value=(lines, whole)):
            return self.cx.details(self.child)

    def test_latest_final_only_not_commands_reasoning_or_commentary(self):
        lines = [answer("旧答案", "final"), answer("最终 **完成**"), answer("正在读文件", "commentary"),
                 answer("无标记消息", None), answer("用户", "final", "user"),
                 record("response_item", dict(type="function_call", arguments="执行命令")),
                 record("response_item", dict(type="reasoning", content="推理")), b'{bad', b'[]',
                 record("event_msg", dict(type="agent_message", message="过程"))]
        got = self.read(lines)
        self.assertEqual(got["reply"], "最终 **完成**")
        self.assertEqual(got["mt"], 1800000000)
        cards = self.cx.render(dict(codex=[self.child]))  # 缓存命中
        self.assertIn("最终", cards)
        self.assertIn("执行 &lt;x&gt;", cards)
        self.assertNotIn("读文件", cards)
        self.assertNotIn("<input", cards)
        self.assertNotIn("<textarea", cards)
        self.assertNotIn("<button", cards)

    def test_task_complete_and_explicit_final_event(self):
        got = self.read([answer("重复"), record("event_msg", dict(type="task_complete", last_agent_message="完成结果"))])
        self.assertEqual(got["reply"], "完成结果")

    def test_final_reply_uses_message_links(self):
        self.read([answer("地址：http://127.0.0.1:8097。 [站](https://example.com) [排查报告](/tmp/报告.html) `http://localhost`")])
        cards = self.cx.render(dict(codex=[self.child]))
        self.assertIn('<a href="http://127.0.0.1:8097" target="_blank" rel="noopener noreferrer">http://127.0.0.1:8097</a>。', cards)
        self.assertIn('<a href="https://example.com" target="_blank" rel="noopener noreferrer">站</a>', cards)
        self.assertIn("排查报告", cards)
        self.assertNotIn("/tmp/报告.html", cards)
        self.assertIn("<code>http://localhost</code>", cards)

    def test_no_final_does_not_show_process(self):
        self.assertEqual(self.read([answer("读文件", "commentary")])["reply"], "")

    def test_explicit_final_event_and_malformed_content(self):
        lines = [answer("旧答案"), record("event_msg", dict(type="agent_message", phase="final", message="最终事件")),
                 record("response_item", dict(type="message", role="assistant", phase="final", content="坏内容")),
                 record("event_msg", dict(type="task_complete", last_agent_message=None))]
        self.assertEqual(self.read(lines)["reply"], "最终事件")

    def test_no_final_stops_at_tail_limit(self):
        with mock.patch.object(self.cx, "TAIL", 2), mock.patch.object(self.cx, "TAIL_MAX", 8), \
                mock.patch.object(self.cx, "_tail_lines", return_value=([answer("过程", "commentary")], False)) as tail:
            self.assertEqual(self.cx.details(self.child)["reply"], "")
            self.assertEqual([c.args[1] for c in tail.call_args_list], [2, 4, 8])

    def test_tail_expands_and_cache_invalidates(self):
        with mock.patch.object(self.cx, "_tail_lines", side_effect=[([answer("过程", "commentary")], False),
                                                                  ([answer("上轮完成")], True)]) as tail:
            self.assertEqual(self.cx.details(self.child)["reply"], "上轮完成")
            self.assertEqual(self.cx.details(self.child)["reply"], "上轮完成")
            self.assertEqual(tail.call_count, 2)
        with mock.patch.object(self.cx.os, "stat", return_value=mock.Mock(st_mtime=1800000001, st_mtime_ns=2, st_size=4)):
            self.assertEqual(self.read([answer("新完成")])["reply"], "新完成")

    def test_missing_or_unreadable_transcript_is_status_only(self):
        with mock.patch.object(self.cx, "transcript_path", return_value=None):
            self.assertEqual(self.cx.details(self.child)["reply"], "")
        with mock.patch.object(self.cx, "_tail_lines", side_effect=OSError):
            self.assertEqual(self.cx.details(self.child)["reply"], "")
        with mock.patch.object(self.cx.os, "stat", side_effect=OSError):
            cards = self.cx.render(dict(codex=[self.child]))
            self.assertIn("在跑", cards)
            self.assertNotIn("上轮完成", cards)


class TestCodexRefresh(unittest.TestCase):
    def test_child_changes_wake_parent_and_other_session_lists(self):
        child = dict(id="w:p2", sid="s2", agent="codex", name="执行", status="在跑")
        g = [("g", [dict(id="w:p1", sid="s1", agent="claude", status="空闲", codex=[child])])]
        fn = lambda: g
        with mock.patch.object(mirror_wait.prio, "stamp", return_value=""), \
                mock.patch.object(mirror_wait.mirror_pins, "stamp", return_value=""), \
                mock.patch("tower_app.features.sessions.runtimes.mirror_codex.transcript_path", return_value="/mock/codex.jsonl"), \
                mock.patch("tower_app.features.sessions.runtimes.mirror_codex.os.stat", return_value=mock.Mock(st_mtime_ns=1, st_size=3)) as stat:
            a = mirror_wait.statuses(fn, ttl=0)
            child["status"] = "空闲"
            b = mirror_wait.statuses(fn, ttl=0)
            stat.return_value.st_size = 4
            c = mirror_wait.statuses(fn, ttl=0)
            child["sid"] = "new-session"
            d = mirror_wait.statuses(fn, ttl=0)
            g[0][1][0]["codex"] = []
            e = mirror_wait.statuses(fn, ttl=0)
        self.assertEqual(len({a, b, c, d, e}), 5)

    def test_list_has_no_codex_badge_and_no_standalone_codex_row(self):
        """Codex 状态已挪到输入框下的子任务列表，左栏会话下不再显示「codex N 在跑/空闲」。"""
        g = groups([pane("1"), pane("2", "codex", parent_thread_id="sid-1"), pane("3", "codex", parent_thread_id="sid-1")])
        g[0][1][0]["codex"][0]["status"] = "在跑"
        h = mirror_list.side(g, None)
        self.assertNotIn("codexsub-badge", h)
        self.assertNotIn("codex 1", h)
        self.assertEqual(h.count('data-pid="'), 1)

    def test_feed_and_missing_parent_transcript_still_show_codex(self):
        g = groups([pane("1"), pane("2", "codex", parent_thread_id="sid-1")])
        p = g[0][1][0]
        with mock.patch.object(ms, "sessions", return_value=g), \
                mock.patch.object(ms, "_msgs", return_value=(None, None, None)), \
                mock.patch.object(ms, "_enrich"), mock.patch.object(ms.mc, "warm"), \
                mock.patch.object(ms.mirror_wait, "statuses", return_value=""), \
                mock.patch.object(ms.mirror_wait, "token", return_value="tok"), \
                mock.patch.object(ms.appr, "card", return_value=None), \
                mock.patch.object(ms.mirror_ctx, "card", return_value=None), \
                mock.patch.object(_docs_panel, "render", return_value=("资料", False, False, "")), \
                mock.patch.object(ms, "_line", return_value=None), \
                mock.patch("tower_app.features.sessions.runtimes.mirror_codex.transcript_path", return_value=None):
            data = ms.feed("w:p1")
            self.assertIn("会话2", data.get("codex", ""))
            self.assertEqual([x["id"] for x in data["sessions"]], ["w:p1"])
            self.assertIn('id="codexsub-body"', ms._chat(p))
            with mock.patch.object(ms, "_msgs", return_value=("/mock/missing.jsonl", None, None)), \
                    mock.patch.object(ms.os.path, "getmtime", side_effect=OSError):
                self.assertIn('id="codexsub-body"', ms._chat(p))


if __name__ == "__main__":
    unittest.main()
