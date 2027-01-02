"""AWAITING 分档回归：27 条脱敏核对样本，兼容新模板及在跑会话的旧格式。"""
import json, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import board_status as bs  # noqa: E402
import tower_app.features.web.home.mirror_tiers as tiers  # noqa: E402
import tower_app.features.web.home.mirror_priority as pr  # noqa: E402

DATA = json.loads((Path(__file__).parent / "fixtures/mirror_awclass_snapshot.json").read_text(encoding="utf-8"))
CASES = DATA["cases"]
COLORS = {"you": "橙", "oth": "蓝", "run": "绿", "idle": "灰"}
NOW = 1_792_728_111


class TestAwclass(unittest.TestCase):
    def item(self, state, name="#99 回归", status="空闲", task_id=99):
        pane = dict(id="fixture", name=name, status=status, mt=NOW - 60)
        task = {"id": task_id, "pane": "fixture", "state": "open"} if task_id else None
        item = pr._item(pane, task, state, NOW, files=[])
        return dict(item, tier=tiers.qtier(item))

    def color(self, state, **kw):
        return COLORS[tiers.key(self.item(state, **kw))]

    def assert_case(self, case, state, want):
        self.assertEqual(self.color(state, name=case["name"], status=case["status"], task_id=case["task_id"]), want)

    def test_fixture_retains_original_boundaries_and_counts(self):
        self.assertEqual(len(CASES), 27)
        self.assertEqual(sum(c["expected"] == "橙" for c in CASES), 15)
        self.assertEqual(sum(c["expected"] == "蓝" for c in CASES), 4)
        self.assertEqual(sum(c["expected"] in ("绿", "灰") for c in CASES), 8)
        for c in CASES:
            with self.subTest(name=c["name"]):
                parsed = bs.parse_awaiting(c["raw"])
                self.assertEqual([] if parsed == ["无"] else parsed, c["awaiting_items"])
                self.assertEqual("；".join(c["awaiting_items"])[:80], c["awaiting"])

    def test_fifteen_latest_originals_wait_for_you(self):
        # 两条旧轮先使用最新原文重建字段；此处只测分类，不冒充验证 hook 已追上。
        for c in (c for c in CASES if c["expected"] == "橙"):
            with self.subTest(name=c["name"]):
                self.assert_case(c, {"awaiting": c["awaiting"], "awaiting_items": c["awaiting_items"]}, "橙")

    def test_four_blue_and_eight_nonblue_keep_color(self):
        for c in (c for c in CASES if c["expected"] != "橙"):
            with self.subTest(name=c["name"]):
                self.assert_case(c, {"awaiting": c["awaiting"], "awaiting_items": c["awaiting_items"]}, c["expected"])

    def test_legacy_states_without_complete_items(self):
        for c in (c for c in CASES if not c["snapshot_has_items"]):
            with self.subTest(name=c["name"]):
                self.assert_case(c, {"awaiting": c["snapshot_awaiting"]}, c["expected"])

    def test_new_template_each_item_starts_with_you(self):
        texts = ["AWAITING: 你批方案", "AWAITING:\n1. 你定 A/B\n2. 你确认费用", "AWAITING:\n1. 你说「部」\n2. 你点回填看新提示"]
        for raw in texts:
            with self.subTest(raw=raw):
                state = {}
                bs.note_text(state, raw)
                self.assertTrue(all(x.startswith("你") for x in state["awaiting_items"]))
                self.assertEqual(self.color(state), "橙")

    def test_legacy_mixed_numbering_and_sentence_subject(self):
        texts = ["1. 客户回 EML 2、你批挂载 3) 部署台合并", "1、客户回 EML 2. 部 8090 要你说「部」", "3b3cfb55 部不部 8090：等你说「部」。"]
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(self.color({"awaiting": text}), "橙")

    def test_legacy_user_decision_verbs(self):
        for text in ("定 A/B", "批 8090 方案 4 项", "确认庚方是否用 8090", "拍 AMS 复核 A/B", "方案②待批：先改回执、分批暂缓", "客户回信；定 A/B"):
            with self.subTest(text=text):
                self.assertEqual(self.color({"awaiting": text}), "橙")

    def test_user_item_after_eighty_characters_uses_complete_items(self):
        items = ["客户答复" + "长需求" * 30, "你批 8090 部署"]
        state = {"awaiting_items": items, "awaiting": "；".join(items)[:80]}
        self.assertNotIn("你", state["awaiting"])
        self.assertEqual(self.color(state), "橙")

    def test_explicit_others_decide_without_turning_orange(self):
        for text in ("客户确认费用", "部署台批配置", "林示例答复要不要空行", "客户定 A/B"):
            with self.subTest(text=text):
                self.assertEqual(self.color({"awaiting": text}), "蓝")

    def test_unknown_subject_keeps_blue_without_user_decision(self):
        # 非空待办但对象不明沿用 other；不能仅因它写在 AWAITING 就推断成用户。
        for text in ("后续进展待核", "并单主单号判定待离线验证", "回执处理结果待补充", "客户回 EML；结果待核"):
            with self.subTest(text=text):
                self.assertEqual(self.color({"awaiting": text}), "蓝")

    def test_complete_items_preserve_independent_subjects_and_clear_stale_summary(self):
        states = [
            ({"awaiting_items": ["客户回信", "定 A/B"], "awaiting": "客户回信"}, "橙"),
            ({"awaiting_items": ["客户回信", "后续进展待核"], "awaiting": "你批旧方案"}, "蓝"),
            ({"awaiting_items": [], "awaiting": "你批旧方案"}, "灰"),
            ({"awaiting_items": None, "awaiting": "你批方案"}, "橙"),
            ({"awaiting_items": [None], "awaiting": "你批方案"}, "橙"),
        ]
        for state, want in states:
            with self.subTest(state=state):
                self.assertEqual(self.color(state), want)
        asks = self.item({"awaiting_items": ["你批方案", "后续进展待核"]})["asks"]
        self.assertEqual([a["who"] for a in asks], ["you", "other"])

    def test_action_word_prefixes_are_not_ordinary_status_subjects(self):
        for text in ("定时任务执行中", "审计日志待回传", "批处理任务排队", "定期检查待结果", "批量导入待核"):
            with self.subTest(text=text):
                self.assertEqual(self.color({"awaiting": text}), "蓝")
        for text in ("确认方案", "审批配置", "批准部署", "拍板 A/B", "决定费用", "审讲解页", "批配置"):
            with self.subTest(text=text):
                self.assertEqual(self.color({"awaiting": text}), "橙")

    def test_choice_and_camera_compounds_are_not_user_decisions(self):
        for text in ("选项待客户填写", "选择器待离线验证", "拍照素材待客户补充", "拍摄素材待客户补充"):
            with self.subTest(text=text):
                self.assertEqual(self.color({"awaiting": text}), "蓝")
        for text in ("选 A/B", "选方案", "拍 AMS 复核 A/B", "拍报错/告警"):
            with self.subTest(text=text):
                self.assertEqual(self.color({"awaiting": text}), "橙")

if __name__ == "__main__":
    unittest.main()
