"""mirror_priority 单测：在等文本拆件、分档、排序、时长写法、等待起点、长轮询印章。台账和状态文件都在临时目录。"""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_docs_index as dix  # noqa: E402
import tower_app.features.web.home.mirror_priority as pr  # noqa: E402

REAL = [  # 看板上真实出现过的在等文本
    ("用户批不批方案 ②，以及要不要先给领导过目", [("you", "批", "方案 ②"), ("you", "定", "要不要先给领导过目")]),
    ("总管审 REVIEW d6d75a47；问卷两处差异是否改规则由用户定", [("hub", "审", "REVIEW d6d75a47"), ("you", "定", "问卷两处差异是否改规则")]),
    ("总管审 ce80593a + df8b8bf4；客户答复驳船口径", [("hub", "审", "ce80593a + df8b8bf4"), ("client", "回", "驳船口径")]),
    ("用户批 #11 的 MSC 单号格式修复；用户授权洪方闲置机执行器配置；用户授权月方 1/2/3 步",
     [("you", "批", "#11 的 MSC 单号格式修复"), ("you", "授权", "洪方闲置机执行器配置"), ("you", "授权", "月方 1/2/3 步")]),
    ("你定是否按「删掉 CMA 特例」出方案确认稿", [("you", "定", "是否按「删掉 CMA 特例」出方案确认稿")]),
]


class TestParse(unittest.TestCase):
    def test_real_texts(self):
        for text, want in REAL:
            got = [(a["who"], a["verb"], a["obj"]) for a in pr.parse_aw(text)]
            self.assertEqual(got, want, text)

    def test_unknown_verb_not_invented_and_subject_inherited(self):
        a = pr.parse_aw("用户看一眼；部署台等合并；还有别的")
        self.assertEqual([(x["who"], x["verb"]) for x in a], [("you", ""), ("peer", ""), ("peer", "")])
        self.assertEqual(a[0]["obj"], "看一眼")
        self.assertEqual(pr.parse_aw(""), [])
        self.assertEqual(pr.parse_aw(None), [])


class TestTier(unittest.TestCase):
    def tier(self, state="idle", q1=False, aw="", resident=False):
        asks = pr.parse_aw(aw)
        return pr.tier_of(state, q1, [a for a in asks if a["who"] in pr.ME], asks, resident)

    def test_tiers(self):
        self.assertEqual(self.tier("blocked"), 0)
        self.assertEqual(self.tier("blocked", aw="总管审"), 0)
        self.assertEqual(self.tier(q1=True, aw="用户批"), 0)
        self.assertEqual(self.tier(q1=True, aw="总管审"), 0)  # 等总管审 = 等你
        self.assertEqual(self.tier(aw="总管审 ab12cd34"), 1)
        self.assertEqual(self.tier(q1=True, aw="部署台合"), 2)  # 急件但没在等你
        self.assertEqual(self.tier(aw="用户批"), 1)
        self.assertEqual(self.tier(aw="客户答复"), 2)
        self.assertEqual(self.tier(), 4)
        self.assertEqual(self.tier("working", q1=True, aw="用户批"), 3)  # 在跑优先

    def test_merge_stage(self):
        st = lambda aw: pr.merge_stage(pr.parse_aw(aw))
        self.assertEqual(st("总管审 ce80593a + df8b8bf4"), ("待审", "总管"))
        self.assertEqual(st("总管复审 1ea524d3+291c8435、部署台回报已合后删 worktree"), ("待审", "总管"))  # 待审优先
        self.assertEqual(st("用户审 REVIEW"), ("待审", "你"))
        self.assertEqual(st("部署台 cherry-pick 合进 main"), ("合并中", "部署台"))
        self.assertEqual(st("用户说「9 合」"), ("待合", "你"))
        self.assertEqual(st("用户定 8090 代理；#11 MSC 单号修复合进 main"), ("待合", "#11"))
        self.assertEqual(st("总管/用户批 PLAN（A→B）"), ("方案待批", "总管"))
        self.assertIsNone(st("客户填回问卷"))
        self.assertIsNone(st("用户审一下措辞"))  # 没 sha 也没 REVIEW，不算代码审查
        self.assertIsNone(st(""))

    def test_resident_quiet_unless_blocked_or_waiting_for_you(self):
        self.assertEqual(self.tier("working", resident=True), 4)
        self.assertEqual(self.tier("idle", aw="客户答复", resident=True), 4)
        self.assertEqual(self.tier("idle", aw="用户批", resident=True), 1)
        self.assertEqual(self.tier("blocked", resident=True), 0)
        self.assertEqual(self.tier("working", aw="用户批", resident=True), 4)

    def test_sort(self):
        it = lambda t, s="idle", w=0, mt=0: dict(tier=t, state=s, wait=w, mt=mt)
        a = [it(1, w=5), it(0, w=999), it(0, "blocked", w=1), it(1, w=500), it(3, mt=5), it(3, mt=9), it(2, w=70)]
        got = [(x["tier"], x["state"], x["wait"], x["mt"]) for x in sorted(a, key=pr.sort_key)]
        self.assertEqual(got, [(0, "blocked", 1, 0), (0, "idle", 999, 0), (1, "idle", 500, 0), (1, "idle", 5, 0),
                               (2, "idle", 70, 0), (3, "idle", 0, 9), (3, "idle", 0, 5)])


class TestAge(unittest.TestCase):
    def test_fmt(self):
        for m, want in ((None, ""), (0, "0 分钟"), (12, "12 分钟"), (59.9, "59 分钟"), (60, "1 小时"), (150, "2 小时"), (1439, "23 小时"),
                        (1440, "1 天多"), (2879, "1 天多"), (2880, "2 天"), (4 * 1440 + 180, "4 天")):
            self.assertEqual(pr.fmt_age(m), want, m)


class TestBuild(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "st").mkdir()
        self.tasks = self.d / "tasks.json"
        self.now = time.time()
        env = {"TOWER_TASKS_FILE": str(self.tasks), "TOWER_BOARD_STATUS_DIR": str(self.d / "st"), "TOWER_MIRROR_ROOTS": "{}"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)

    def state(self, sid, **kw):
        (self.d / "st" / f"{sid}.json").write_text(json.dumps(kw))

    def pane(self, i, name, status="空闲", **kw):
        return dict(id=i, name=name, status=status, color="#000", sid="s" + i, mt=self.now - 600, sum="摘要", ago="10 分钟前", **kw)

    def test_wait_prefers_awaiting_at_then_state_mtime_then_transcript(self):
        at = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.now - 3 * 3600))
        self.state("sa", awaiting="用户批", awaiting_at=at)
        self.state("sb", awaiting="用户批")
        os.utime(self.d / "st" / "sb.json", (self.now - 7200, self.now - 7200))
        by = {i["id"]: i for i in pr.build([("g", [self.pane("a", "#1 甲"), self.pane("b", "#2 乙"), self.pane("c", "#3 丙")])], self.now)}
        self.assertAlmostEqual(by["a"]["wait"], 180, delta=1)
        self.assertAlmostEqual(by["b"]["wait"], 120, delta=1)
        self.assertIsNone(by["c"]["wait"])  # 静默档不算等待时长

    def test_blocked_waits_since_transcript_stopped(self):
        by = pr.build([("g", [self.pane("a", "#1 甲", "等确认")])], self.now)[0]
        self.assertEqual((by["tier"], by["state"]), (0, "blocked"))
        self.assertAlmostEqual(by["wait"], 10, delta=0.1)

    def test_ledger_awaiting_q1_company_and_resident(self):
        self.tasks.write_text(json.dumps({"tasks": [
            {"id": 14, "pane": "a", "state": "open", "quadrant": "q1", "company": "乙方", "awaiting": "用户批方案", "created": "2026-01-01T00:00"},
            {"id": 9, "pane": "x", "state": "closed"}]}))
        its = pr.build([("g", [self.pane("a", "#14 货描"), self.pane("r", "总管"), self.pane("b", "#8 无台账")])], self.now)
        by = {i["id"]: i for i in its}
        self.assertEqual((by["a"]["tier"], by["a"]["company"], by["a"]["q1"]), (0, "乙方", True))
        self.assertTrue(by["r"]["resident"] and by["r"]["tier"] == 4)
        self.assertFalse(by["b"]["resident"])
        self.assertEqual(its[0]["id"], "a")

    def test_state_file_wins_over_ledger_and_masks(self):
        self.tasks.write_text(json.dumps({"tasks": [{"id": 1, "pane": "a", "state": "open", "awaiting": "用户批旧的"}]}))
        self.state("sa", awaiting="用户批 password=hunter2 的方案")
        it = pr.build([("g", [self.pane("a", "#1 甲")])], self.now)[0]
        self.assertNotIn("hunter2", it["aw"])
        self.assertNotIn("旧的", it["aw"])

    def test_stamp_changes_with_state_and_ledger(self):
        g = [("g", [self.pane("a", "#1 甲")])]
        s0 = pr.stamp(g)
        self.state("sa", awaiting="x")
        s1 = pr.stamp(g)
        self.tasks.write_text("{}")
        self.assertEqual(len({s0, s1, pr.stamp(g)}), 3)
        self.assertEqual(pr.stamp(None), pr.stamp([]))


class TestTasks(unittest.TestCase):
    def test_by_pane_skips_closed_and_missing(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": t + "/none.json"}):
            self.assertEqual(dix.by_pane(), {})
            Path(t, "x.json").write_text(json.dumps({"tasks": [{"id": 1, "pane": "p", "state": "open"}, {"id": 2, "pane": "q", "state": "closed"}, {"id": 3}]}))
            with mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": t + "/x.json"}):
                self.assertEqual(list(dix.by_pane()), ["p"])


if __name__ == "__main__":
    unittest.main()
