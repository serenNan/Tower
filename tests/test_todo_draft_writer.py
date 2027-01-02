"""写手：返回校验与兜底、截断、单一 in_progress、措辞稳定、HTTP 失败保留上一版（HTTP 全 mock）。"""
import json
import unittest

from tower_plugins.live_progress import draft_writer as dw

PREV = {"todos": [{"content": "加番茄钟按钮", "status": "in_progress"}, {"content": "写测试", "status": "pending"},
                  {"content": "上线", "status": "completed", "owner": "exec-1"}], "status": "旧现状", "next": "旧下一步"}


def reply(todos, status="现状", nxt="下一步"):
    return json.dumps({"todos": todos, "status": status, "next": nxt}, ensure_ascii=False)


def todo(c, s="pending"):
    return {"content": c, "status": s}


class TestValidate(unittest.TestCase):
    def test_bad_json_keeps_prev(self):
        for bad in ("", "没有 json", "[1,2]", '{"todos":"x"}', "{坏"):
            self.assertEqual(dw.validate(bad, PREV), (PREV, False))

    def test_fenced_and_chatty_json_ok(self):
        p, ok = dw.validate("好的：\n```json\n" + reply([todo("A")]) + "\n```", None)
        self.assertTrue(ok)
        self.assertEqual(p["todos"], [todo("A")])

    def test_limits(self):
        many = [todo(f"事项{i}") for i in range(12)]
        p, _ = dw.validate(reply(many, "现" * 100, "下" * 100), None)
        self.assertEqual(len(p["todos"]), dw.MAX_ITEMS)
        p, _ = dw.validate(reply([todo("长" * 80)], "现" * 100, "下" * 100), None)
        self.assertEqual(len(p["todos"][0]["content"]), dw.CUT_ITEM)
        self.assertEqual((len(p["status"]), len(p["next"])), (dw.CUT_LINE, dw.CUT_LINE))

    def test_bad_status_and_empty_content_dropped(self):
        p, _ = dw.validate(reply([todo("A", "weird"), todo("  "), {"status": "pending"}, "str"]), None)
        self.assertEqual(p["todos"], [todo("A")])

    def test_single_in_progress_but_owner_items_parallel(self):
        prev = {**PREV, "todos": [{"content": "上线", "status": "in_progress", "owner": "exec-1"}]}
        p, _ = dw.validate(reply([todo("A", "in_progress"), todo("B", "in_progress"), todo("上线", "in_progress")]), prev)
        self.assertEqual([t["status"] for t in p["todos"]], ["in_progress", "pending", "in_progress"])  # 带 owner 的「上线」并行不降

    def test_empty_todos_is_valid(self):
        p, ok = dw.validate(reply([], "纯问答"), None)
        self.assertTrue(ok)
        self.assertEqual((p["todos"], p["status"]), ([], "纯问答"))

    def test_empty_todos_with_unfinished_prev_keeps_them(self):
        """模型返回 [] 不能清掉没做完的步骤（兜底保留，几轮没人提才放行）；已完成的照旧不留。"""
        p, ok = dw.validate(reply([], "纯问答"), PREV)
        self.assertTrue(ok)
        self.assertEqual([t["content"] for t in p["todos"]], ["加番茄钟按钮", "写测试"])
        self.assertEqual(p["status"], "纯问答")


class TestCompact(unittest.TestCase):
    def items(self, spec):
        return [todo(f"项{i}", st) for i, st in enumerate(spec)]

    def test_keeps_only_latest_two_done(self):
        got = dw.compact(self.items(["completed", "completed", "completed", "in_progress", "pending"]))
        self.assertEqual([t["content"] for t in got], ["项1", "项2", "项3", "项4"])

    def test_open_items_untouched_when_few_done(self):
        it = self.items(["completed", "in_progress", "pending", "pending"])
        self.assertEqual(dw.compact(it), it)

    def test_done_cleared_before_tail_truncated(self):
        got = dw.compact(self.items(["completed"] * 4 + ["pending"] * 4))
        self.assertEqual([t["status"] for t in got], ["completed", "completed", "pending", "pending", "pending"])

    def test_truncate_tail_only_when_no_done_left(self):
        self.assertEqual(len(dw.compact(self.items(["pending"] * 9))), dw.MAX_ITEMS)


class TestFilter(unittest.TestCase):
    def test_decisions_and_wrapups_dropped(self):
        bad = ["决定旧独立 App 去留", "定休息按钮位置", "你拍新交互合不合", "等你批方案", "要不要加开关", "合并重启让停住改动上线",
               "提交 README", "关线请求发想法总管", "收尾清 worktree", "推送到远端", "是否加自动开始"]
        p, _ = dw.validate(reply([todo(c) for c in bad] + [todo("定位根因"), todo("小条改到顶栏下方")]), None)
        self.assertEqual([t["content"] for t in p["todos"]], ["定位根因", "小条改到顶栏下方"])

    def test_filtered_item_not_resurrected_by_stabilize(self):
        prev = {**PREV, "todos": [todo("写测试")]}
        p, _ = dw.validate(reply([todo("写测试"), todo("合并重启")]), prev)
        self.assertEqual([t["content"] for t in p["todos"]], ["写测试"])


class TestProcessItems(unittest.TestCase):
    def test_process_only_items_dropped(self):
        bad = ["读任务书确认盘点范围", "通知执行者改口径就地改", "等语音前台说「挂了」", "派五路盘点代码文档测试",
               "确认新电话桥能正常收发", "读一下相关代码"]
        p, _ = dw.validate(reply([todo(c) for c in bad] + [todo("小条改到顶栏下方")]), None)
        self.assertEqual([t["content"] for t in p["todos"]], ["小条改到顶栏下方"])

    def test_real_deliverables_with_same_verbs_kept(self):
        good = ["确认稿含右栏进度卡方案", "读取接口改成分页", "派执行者实现导出按钮", "通知文案改成中文", "等待队列加上限"]
        p, _ = dw.validate(reply([todo(c) for c in good]), None)
        self.assertEqual([t["content"] for t in p["todos"]], good)


class TestPrematureDone(unittest.TestCase):
    PREV = {**PREV, "todos": [todo("加按钮", "in_progress"), todo("写测试")]}

    def test_new_completion_demoted_when_status_waits_for_user(self):
        for waiting in ("改好待你看", "写完待审", "已提交待合", "等你试手感", "贴好等你看", "待验证"):
            with self.subTest(waiting=waiting):
                p, _ = dw.validate(reply([todo("加按钮", "completed"), todo("写测试")], waiting), self.PREV)
                self.assertEqual(p["todos"][0]["status"], "in_progress")

    def test_completion_kept_when_status_is_clean(self):
        p, _ = dw.validate(reply([todo("加按钮", "completed"), todo("写测试")], "按钮已合并，测试通过"), self.PREV)
        self.assertEqual(p["todos"][0]["status"], "completed")

    def test_already_completed_stays_completed(self):
        prev = {**PREV, "todos": [todo("加按钮", "completed"), todo("写测试", "in_progress")]}
        p, _ = dw.validate(reply([todo("加按钮", "completed"), todo("写测试")], "写完待审"), prev)
        self.assertEqual(p["todos"][0]["status"], "completed")

    def test_new_item_born_completed_also_demoted(self):
        p, _ = dw.validate(reply([todo("全新项", "completed")], "待你看"), self.PREV)
        self.assertEqual(p["todos"][0]["status"], "in_progress")

    def test_demotion_respects_single_in_progress(self):
        p, _ = dw.validate(reply([todo("加按钮", "completed"), todo("写测试", "in_progress")], "待审"), self.PREV)
        self.assertEqual([t["status"] for t in p["todos"]].count("in_progress"), 1)


class TestStable(unittest.TestCase):
    def test_reworded_item_keeps_old_text(self):
        p, _ = dw.validate(reply([todo("加番茄钟的按钮", "completed"), todo("补写测试", "in_progress")]), PREV)
        self.assertEqual([t["content"] for t in p["todos"]], ["加番茄钟按钮", "写测试"])
        self.assertEqual([t["status"] for t in p["todos"]], ["completed", "in_progress"])  # 状态用新的

    def test_new_item_appended_untouched(self):
        p, _ = dw.validate(reply([todo("加番茄钟按钮", "completed"), todo("全新交付物", "in_progress")]), PREV)
        self.assertEqual(p["todos"][1]["content"], "全新交付物")

    def test_completed_not_reopened_and_owner_carried(self):
        p, _ = dw.validate(reply([todo("上线", "pending")]), PREV)
        self.assertEqual(p["todos"][0], {"content": "上线", "status": "completed", "owner": "exec-1"})

    def test_one_prev_item_matches_only_once(self):
        p, _ = dw.validate(reply([todo("写测试"), todo("写测试用例")]), PREV)
        self.assertEqual([t["content"] for t in p["todos"]][:2], ["写测试", "写测试用例"])  # 后面是被兜底保留的「加番茄钟按钮」


class TestWrite(unittest.TestCase):
    def test_ok_meta_uses_usage(self):
        panel, meta = dw.write("摘要", PREV, caller=lambda m: (reply([todo("A")]), {"prompt_tokens": 100, "completion_tokens": 20}, 1.5))
        self.assertTrue(meta["ok"])
        self.assertEqual((meta["in"], meta["out"], meta["sec"]), (100, 20, 1.5))
        self.assertEqual(panel["todos"][0], todo("A"))

    def test_tasks_block_only_when_given(self):
        seen = []
        dw.write("摘要", PREV, caller=lambda m: seen.append(m[1]["content"]) or ("{}", {}, 0))
        dw.write("摘要", PREV, caller=lambda m: seen.append(m[1]["content"]) or ("{}", {}, 0), tasks=["番茄钟胶囊改版", "设置页重做"])
        self.assertNotIn("大事清单", seen[0])
        self.assertIn("大事清单", seen[1])
        self.assertIn("- 设置页重做", seen[1])
        self.assertLess(seen[1].index("大事清单"), seen[1].index("上一版面板"))

    def test_default_version_is_v6_and_no_tasks_block(self):
        seen = []
        dw.write("摘要", PREV, caller=lambda m: seen.append(m) or ("{}", {}, 0))
        self.assertNotIn("大事清单", seen[0][1]["content"])
        self.assertIn("读…", seen[0][0]["content"])  # 提示词写了过程动作不入清单
        self.assertIn("话题换了", seen[0][0]["content"])  # v6：话题换了不清未完成步骤

    def test_prompt_carries_prev_and_digest(self):
        seen = []
        dw.write("摘要XYZ", PREV, caller=lambda m: seen.append(m) or ("{}", {}, 0))
        self.assertIn("加番茄钟按钮", seen[0][1]["content"])
        self.assertIn("摘要XYZ", seen[0][1]["content"])
        self.assertIn("交付物", seen[0][0]["content"])

    def test_http_failure_keeps_prev(self):
        def boom(m):
            raise OSError("refused")
        panel, meta = dw.write("摘要", PREV, caller=boom)
        self.assertEqual(panel, PREV)
        self.assertFalse(meta["ok"])
        self.assertIn("refused", meta["err"])

    def test_garbage_reply_keeps_prev_and_estimates_tokens(self):
        panel, meta = dw.write("摘要", PREV, caller=lambda m: ("抱歉", {}, 0.1))
        self.assertEqual(panel, PREV)
        self.assertFalse(meta["ok"])
        self.assertGreater(meta["in"], 0)


if __name__ == "__main__":
    unittest.main()
