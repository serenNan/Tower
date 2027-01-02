"""会话工作/个人归属；herdr、台账都隔离，不读取真实会话。"""
import json
import os
import sys
import unittest
from tests.feature_file import needs
import tower_app.features.web.chat.mirror_panel as _docs_panel
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as ms
import tower_app.features.web.home.mirror_docs_index as dix


def pane(n, name, space="w2M", tab="tab", agent="claude"):
    return dict(pane_id=f"{space}:p{n}", workspace_id=space, tab_id=tab,
                label=name, agent=agent, agent_status="working", agent_session={"value": str(n)})


def classified(panes, tasks=None):
    with mock.patch.object(ms, "_SESSION_CACHE", None), mock.patch.object(ms.pb, "_herdr", return_value=json.dumps({"result": {"panes": panes, "workspaces": []}})), \
         mock.patch.object(dix, "by_pane", return_value=tasks or {}):
        groups = ms.sessions()
    return {p["id"]: p for _, ps in groups for p in ps}


class TestSessionHub(unittest.TestCase):
    def test_explicit_task_hub_overrides_space_and_resident_name(self):
        panes = [pane(1, "电脑体检台"), pane(2, "工作总管", "w3J")]
        tasks = {panes[0]["pane_id"]: {"hub": "work", "space": "w3J"},
                 panes[1]["pane_id"]: {"hub": "personal", "space": "w2M"}}
        got = classified(panes, tasks)
        self.assertEqual([p["hub"] for p in got.values()], ["work", "personal"])

    def test_owned_codex_hub_follows_owner(self):
        panes = [pane(1, "#1 任务", "w3M", "t1"), pane(2, "codex", "w3M", "t1", "codex")]
        with mock.patch.object(ms.mirror_parent, "load", return_value={"2": "1"}):
            got = classified(panes, {"w3M:p1": {"hub": "personal"}})
        self.assertEqual(got["w3M:p2"]["owner"], "w3M:p1")
        self.assertEqual(got["w3M:p2"]["hub"], "personal")

    def test_legacy_task_space_fallback(self):
        for space in ("w3J", "w3R", "w3N", "w2M", "unknown", ""):
            with self.subTest(space=space):
                p = pane(1, "#1 任务", space="w2M")
                got = classified([p], {p["pane_id"]: {"space": space}})
                self.assertEqual(got[p["pane_id"]]["hub"], "personal" if space in ("w3J", "w3R", "w3N") else "work")

    def test_unknown_workspace_fallback_with_or_without_tab(self):
        for space in ("w3R", "w3N", "w3J", "w2M", "unknown", ""):
            for tab in ("tab", None):
                with self.subTest(space=space, tab=tab):
                    p = pane(1, "#C 影之刃零配置调查", space=space, tab=tab)
                    expected = "personal" if space in ("w3R", "w3N") else "work"
                    self.assertEqual(classified([p])[p["pane_id"]]["hub"], expected)

    def test_task_and_resident_hubs_override_personal_workspace_fallback(self):
        for space in ("w3R", "w3N"):
            with self.subTest(space=space):
                panes = [pane(1, "未知任务", space, tab="explicit"),
                         pane(2, "未知老任务", space, tab="legacy"),
                         pane(3, "工作总管", space, tab="resident")]
                tasks = {panes[0]["pane_id"]: {"hub": "work", "space": space},
                         panes[1]["pane_id"]: {"space": "w2M"}}
                self.assertEqual([p["hub"] for p in classified(panes, tasks).values()], ["work"] * 3)

    def test_same_tab_known_work_precedes_personal_workspace_fallback(self):
        for space in ("w3R", "w3N"):
            for source in ("resident", "task"):
                with self.subTest(space=space, source=source):
                    panes = [pane(1, "未知助手", space), pane(2, "工作总管" if source == "resident" else "任务", space)]
                    tasks = {panes[1]["pane_id"]: {"hub": "work"}} if source == "task" else {}
                    self.assertEqual([p["hub"] for p in classified(panes, tasks).values()], ["work", "work"])

    def test_resident_name_table_and_whitespace(self):
        for name in ("工作总管", "部署台", "飞书台账", "单部署多用户", "日报审核台", "个人总管"):
            with self.subTest(name=name):
                p = pane(1, f" {name} ")
                self.assertEqual(classified([p])[p["pane_id"]]["hub"], "personal" if name == "个人总管" else "work")
        p = pane(1, "#1 个人总管修复")
        self.assertEqual(classified([p])[p["pane_id"]]["hub"], "work")

    def test_numberless_personal_resident_desks_in_w3j(self):
        for name in ("电脑体检台", "语音前台",):
            with self.subTest(name=name):
                p = pane(1, name, "w3J", agent="pi")
                self.assertEqual(classified([p])[p["pane_id"]]["hub"], "personal")
        p = pane(1, "#1 电脑体检台修复", "w3J")
        self.assertEqual(classified([p])[p["pane_id"]]["hub"], "work")

    def test_unknown_inherits_same_tab_even_before_known_and_codex_child(self):
        panes = [pane(1, "未知助手"), pane(2, "执行", agent="codex"), pane(3, "个人总管")]
        panes[1]["parent_thread_id"] = "1"  # 父子关系需明确证据；同 tab 只决定工作/个人归类。
        got = classified(panes)
        self.assertEqual([p["hub"] for p in got.values()], ["personal", "personal"])
        self.assertEqual(got[panes[0]["pane_id"]]["codex"][0]["hub"], "personal")

    def test_no_cross_tab_or_workspace_inheritance_and_no_tab_isolated(self):
        panes = [pane(1, "个人总管"), pane(2, "未知", tab="other"),
                 pane(3, "未知", space="w3J"), pane(4, "未知", tab=None),
                 pane(5, "电脑体检台", tab=None)]
        got = classified(panes)
        self.assertEqual([got[p["pane_id"]]["hub"] for p in panes], ["personal", "work", "work", "work", "personal"])

    def test_unknown_inherits_known_codex_task_in_same_tab(self):
        panes = [pane(1, "未知组长"), pane(2, "执行", agent="codex")]
        panes[1]["parent_thread_id"] = "1"
        got = classified(panes, {panes[1]["pane_id"]: {"hub": "personal"}})
        self.assertEqual(got[panes[0]["pane_id"]]["hub"], "personal")
        self.assertEqual(got[panes[0]["pane_id"]]["codex"][0]["hub"], "personal")

    def test_explicit_names_keep_their_hub_in_mixed_tab(self):
        panes = [pane(1, "工作总管"), pane(2, "个人总管")]
        self.assertEqual([p["hub"] for p in classified(panes).values()], ["work", "personal"])


class TestStewardBackground(unittest.TestCase):
    """个人管家 3 个后台会话按方案 A 标 steward：只隐藏未挂台账的，台账/常驻归属照旧。"""

    def setUp(self):
        import tempfile
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.steward = Path(self.tmp, "steward.json")
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_STEWARD_FILE": str(self.steward)}))
        self.main_sid, self.bk_sid, self.hl_sid = "main-sid", "bk-sid", "health-sid"
        self.steward.write_text(json.dumps({"agent": "pi", "pane": "w3J:p1", "sid": self.main_sid}), encoding="utf-8")
        Path(self.tmp, "steward-bookkeeper.sid").write_text(self.bk_sid, encoding="utf-8")
        Path(self.tmp, "steward-health.sid").write_text(self.hl_sid, encoding="utf-8")

    @needs('steward')
    def test_unledgered_steward_background_sessions_are_steward(self):
        for sid, agent, tab in ((self.main_sid, "pi", "t1"), (self.bk_sid, "pi", "t2"), (self.hl_sid, "opencode", "t3")):
            with self.subTest(sid=sid):
                p = dict(pane(1, "管家后台", "w3J", tab), agent=agent)
                p["agent_session"] = {"value": f"/x/{p['pane_id'].replace(':', '_')}_{sid}.jsonl" if agent == "pi" else sid}
                got = classified([p])
                self.assertEqual(got[p["pane_id"]]["hub"], "aside")

    def test_ledgered_or_resident_steward_session_keeps_its_hub(self):
        for name, tasks, expect in (("#7 管家代班", {"hub": "work"}, "work"),
                                    ("#8 个人任务", {"hub": "personal"}, "personal"),
                                    ("个人总管", {}, "personal"),
                                    ("工作总管", {}, "work")):
            with self.subTest(name=name):
                p = dict(pane(1, name, "w3J"), agent="pi")
                p["agent_session"] = {"value": f"/x/{self.main_sid}.jsonl"}
                got = classified([p], {p["pane_id"]: tasks} if tasks else None)
                self.assertEqual(got[p["pane_id"]]["hub"], expect)

    def test_unbound_or_stale_binding_does_not_hide(self):
        self.steward.write_text(json.dumps({"agent": "pi", "pane": "w3J:p9", "sid": ""}), encoding="utf-8")
        Path(self.tmp, "steward-bookkeeper.sid").write_text("", encoding="utf-8")
        p = dict(pane(1, "管家后台", "w3J"), agent="pi")
        p["agent_session"] = {"value": f"/x/{self.main_sid}.jsonl"}
        self.assertEqual(classified([p])[p["pane_id"]]["hub"], "work")

    @needs('steward')
    def test_pane_hint_fallback_when_sid_missing(self):
        self.steward.write_text(json.dumps({"agent": "pi", "pane": "w3J:p1", "sid": ""}), encoding="utf-8")
        p = dict(pane(1, "管家后台", "w3J"), agent="pi")
        p["agent_session"] = {}
        self.assertEqual(classified([p])[p["pane_id"]]["hub"], "aside")

    @needs('steward')
    def test_child_owned_by_steward_does_not_inherit_steward(self):
        parent = dict(pane(1, "管家后台", "w3J", "t1"), agent="pi")
        parent["agent_session"] = {"value": f"/x/w3J_p1_{self.main_sid}.jsonl"}
        child = pane(2, "#9 派出的任务", "w3J", "t1", "codex")
        with mock.patch.object(ms.mirror_parent, "load", return_value={"2": self.main_sid}):
            got = classified([parent, child], {"w3J:p2": {"hub": "personal"}})
        self.assertEqual(got["w3J:p1"]["hub"], "aside")
        self.assertEqual(got["w3J:p2"]["hub"], "personal")


class TestHubFeed(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(ms, "_SESSION_CACHE", None))

    def test_feed_json_delivers_hub_from_real_session_classification(self):
        from contextlib import ExitStack
        panes = [pane(1, "个人总管"), pane(2, "工作总管", tab="other")]
        patches = ((ms.pb, "_herdr", json.dumps({"result": {"panes": panes, "workspaces": []}})),
                   (dix, "by_pane", {}), (ms.mc, "warm", None),
                   (ms.mirror_wait, "statuses", {}), (ms.mirror_wait, "token", "hub-feed-test"),
                   (ms, "_msgs", (None, [], None)), (ms, "_enrich", None),
                   (ms.mirror_background, "state", None), (ms.appr, "card", None),
                   (ms.mirror_list, "side", ""), (ms.mirror_pins, "load", []),
                   (ms, "_subs", ""), (ms.mirror_ctx, "card", None),
                   (__import__("tower_plugins.git_changes.mirror_git", fromlist=["info"]), "info", None), (_docs_panel, "render", (None,) * 4),
                   (ms, "_line", None))
        with ExitStack() as stack:
            for obj, name, value in patches:
                stack.enter_context(mock.patch.object(obj, name, return_value=value))
            data = ms.feed(panes[0]["pane_id"])
        self.assertEqual([(p["id"], p["hub"]) for p in data["sessions"]],
                         [(panes[0]["pane_id"], "personal"), (panes[1]["pane_id"], "work")])
