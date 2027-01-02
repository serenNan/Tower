"""审核修复轮：keep_item 误杀反例、过早完成只降一条、「已派/还在跑」降级、未完成条目被删时的兜底保留与放行、已提交未合不清。"""
import json
import unittest

from tower_plugins.live_progress import draft_writer as dw


def reply(todos, status="现状", nxt="下一步"):
    return json.dumps({"todos": todos, "status": status, "next": nxt}, ensure_ascii=False)


def todo(c, s="pending"):
    return {"content": c, "status": s}


def names(p):
    return [t["content"] for t in p["todos"]]


class TestKeepItemNoFalseKill(unittest.TestCase):
    def test_review_counterexamples_are_kept(self):
        good = ["修复提交订单按钮", "修复部署脚本报错", "新增合并冲突检测", "重启 8792 加锁", "实现推送去重", "定根因", "派 Codex 改看板"]
        for c in good:
            with self.subTest(c=c):
                self.assertTrue(dw.keep_item(c))

    def test_pure_wrapup_and_decisions_still_dropped(self):
        bad = ["合并分支 feat/x", "重启 8792", "提交 README", "提交本线改动", "关线", "收尾并推送", "部署到客户机", "推送到远端",
               "合并重启让停住改动上线", "关线请求发想法总管", "收尾清 worktree", "决定用方案 A", "定方案", "你拍合不合", "等你拍板", "要不要合",
               "是否部署", "去留", "读任务书确认范围", "通知执行者改口径就地改", "等前台说挂了", "派五路盘点代码文档测试"]
        for c in bad:
            with self.subTest(c=c):
                self.assertFalse(dw.keep_item(c))

    def test_review11_outputs_kept_and_branch_merge_dropped(self):
        for c in ("合并冲突处理", "读日志找根因", "读 transcript 定位卡顿", "读代码找出根因"):
            with self.subTest(keep=c):
                self.assertTrue(dw.keep_item(c))
        for c in ("把分支合并到 main", "将改动推送到远端", "把 feat/x 合进主线", "把服务部署到客户机"):
            with self.subTest(drop=c):
                self.assertFalse(dw.keep_item(c))
        for c in ("把提交按钮改成蓝色", "把部署脚本修好", "把改动合并逻辑补测试"):
            with self.subTest(keep_work=c):
                self.assertTrue(dw.keep_item(c))

    def test_old_protected_names_still_kept(self):
        for c in ("定位根因", "定义接口", "确认稿含右栏进度卡方案", "读取接口改成分页", "等待队列加上限", "派执行者实现导出按钮"):
            with self.subTest(c=c):
                self.assertTrue(dw.keep_item(c))


class TestPrematureOnlyOne(unittest.TestCase):
    PREV = {"todos": [todo("加按钮", "in_progress"), todo("写测试"), todo("补文档")], "status": "", "next": ""}

    def test_only_last_new_completion_is_demoted(self):
        p, _ = dw.validate(reply([todo("加按钮", "completed"), todo("写测试", "completed"), todo("补文档", "completed")], "测试通过，待你拍"), self.PREV)
        self.assertEqual([t["status"] for t in p["todos"]], ["completed", "completed", "in_progress"])

    def test_demoted_goes_pending_when_another_item_in_progress(self):
        p, _ = dw.validate(reply([todo("加按钮", "completed"), todo("写测试", "in_progress"), todo("补文档")], "待审"), self.PREV)
        self.assertEqual([t["status"] for t in p["todos"]], ["pending", "in_progress", "pending"])

    def test_clean_status_demotes_nothing(self):
        p, _ = dw.validate(reply([todo("加按钮", "completed"), todo("写测试", "completed"), todo("补文档")], "都已合并"), self.PREV)
        self.assertEqual([t["status"] for t in p["todos"]], ["completed", "completed", "pending"])


class TestDelegatedStatusDemotes(unittest.TestCase):
    PREV = {"todos": [todo("挪待办卡", "in_progress"), todo("写测试")], "status": "", "next": ""}

    def test_dispatched_or_still_running_status_blocks_completion(self):
        for status in ("右栏对半分的改动已派给执行者", "改动已交给执行者", "G3、G4 还在跑", "测试仍在跑", "已派 Sonnet 动手"):
            with self.subTest(status=status):
                p, _ = dw.validate(reply([todo("挪待办卡", "completed"), todo("写测试")], status), self.PREV)
                self.assertNotEqual(p["todos"][0]["status"], "completed")

    def test_unrelated_status_words_do_not_demote(self):
        p, _ = dw.validate(reply([todo("挪待办卡", "completed"), todo("写测试")], "卡片已挪好，测试通过"), self.PREV)
        self.assertEqual(p["todos"][0]["status"], "completed")


class TestRetainUnfinished(unittest.TestCase):
    PREV = {"todos": [todo("在工作机登大号试来电", "in_progress"), todo("语音前台拨号打给大号"), todo("通话后核对识别效果"),
                      todo("补迁移回滚脚本")], "status": "旧", "next": "", "held": {}}

    def switch_topic(self, prev, status="用户转问 iPad 联动", todos=None):
        return dw.validate(reply(todos or [todo("评估 iPad 装 TG 方案", "in_progress")], status), prev)[0]

    def test_dropped_unfinished_items_kept_up_to_three(self):
        p = self.switch_topic(self.PREV)
        self.assertEqual(names(p)[0], "评估 iPad 装 TG 方案")
        kept = names(p)[1:]
        self.assertEqual(len(kept), 3)
        self.assertEqual(kept, ["在工作机登大号试来电", "语音前台拨号打给大号", "通话后核对识别效果"])
        self.assertTrue(all(t["status"] != "in_progress" for t in p["todos"][1:]))  # 只留一条 in_progress
        self.assertEqual(p["held"], {c: 1 for c in kept})

    def test_released_after_three_rounds_nobody_mentions_them(self):
        p = self.PREV
        for _ in range(3):
            p = self.switch_topic(p)
        self.assertEqual(len(p["todos"]), 4)  # 第 3 轮后计数到 3，仍在
        p = self.switch_topic(p)
        self.assertEqual(names(p), ["评估 iPad 装 TG 方案"])
        self.assertEqual(p["held"], {})

    def test_completion_evidence_lets_item_go(self):
        prev = {**self.PREV, "todos": [todo("语音前台拨号打给大号", "in_progress"), todo("补迁移回滚脚本")]}
        p = self.switch_topic(prev, status="语音前台拨号已打通，声音正常", todos=[todo("补迁移回滚脚本")])
        self.assertEqual(names(p), ["补迁移回滚脚本"])

    def test_reworded_item_is_not_duplicated(self):
        prev = {**self.PREV, "todos": [todo("语音前台拨号打给大号", "in_progress")]}
        p = self.switch_topic(prev, todos=[todo("语音前台拨号给大号打电话", "in_progress")])
        self.assertEqual(len(p["todos"]), 1)

    def test_completed_items_never_retained(self):
        prev = {**self.PREV, "todos": [todo("改好按钮", "completed"), todo("补迁移回滚脚本")]}
        p = self.switch_topic(prev, todos=[todo("全新交付物")])
        self.assertNotIn("改好按钮", names(p))

    def test_mentioned_in_new_status_is_dropped_normally(self):
        prev = {**self.PREV, "todos": [todo("补迁移回滚脚本", "in_progress")]}
        p = self.switch_topic(prev, status="迁移回滚脚本已补好并测过", todos=[todo("全新交付物")])
        self.assertEqual(names(p), ["全新交付物"])

    def test_unmerged_status_keeps_items_even_past_release_count(self):
        prev = {**self.PREV, "todos": [todo("设置界面改大并左侧分类")], "held": {"设置界面改大并左侧分类": 3}}
        p = self.switch_topic(prev, status="改版已提交到分支，还没合进主线", todos=[todo("窄屏改顶部横排标签", "in_progress")])
        self.assertIn("设置界面改大并左侧分类", names(p))

    def test_unmerged_status_blocks_evidence_release(self):
        prev = {**self.PREV, "todos": [todo("设置界面改大并左侧分类", "in_progress")], "held": {}}
        p = self.switch_topic(prev, status="设置界面改版已提交，待合进主线", todos=[todo("窄屏改顶部横排标签", "in_progress")])
        self.assertIn("设置界面改大并左侧分类", names(p))

    def test_filtered_items_are_not_resurrected(self):
        prev = {**self.PREV, "todos": [todo("写测试")], "held": {}}
        p = self.switch_topic(prev, todos=[todo("合并重启"), todo("全新交付物")])
        self.assertEqual(names(p)[0], "全新交付物")
        self.assertNotIn("合并重启", names(p))

    def test_no_held_key_in_old_prev_is_fine(self):
        prev = {"todos": [todo("补迁移回滚脚本")], "status": "", "next": ""}
        p = self.switch_topic(prev)
        self.assertIn("补迁移回滚脚本", names(p))


if __name__ == "__main__":
    unittest.main()
