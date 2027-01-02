"""会话列表「手动/自动」排序：档位判定、行元数据、开关、前端防跳（node 跑真实脚本）。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_settings as mirror_settings  # noqa: E402
import tower_app.features.web.home.mirror_autosort as auto  # noqa: E402
import tower_app.features.web.home.mirror_list as listing  # noqa: E402


class TestRank(unittest.TestCase):
    def test_states_map_to_five_tiers(self):
        p = dict(id="a", status="做完", mt=1)
        for state, want in (("run", auto.RUN), ("old", auto.WAIT), ("you", auto.WAIT), ("oth", auto.IDLE), ("idle", auto.IDLE)):
            with self.subTest(state=state):
                self.assertEqual(auto.rank(p, state), want)
        # 后台运行优先于普通运行中
        self.assertEqual(auto.rank(dict(id="a", status="在跑", line_bg=True), "run"), auto.BG)
        self.assertEqual(auto.rank(dict(id="a", status="做完", own_bg=True), "idle"), auto.BG)
        self.assertLess(auto.BG, auto.RUN)

    def test_done_with_window_stays_idle_however_long(self):
        p = dict(id="a", status="做完", mt=1)  # 极久以前
        self.assertEqual(auto.rank(p, "idle"), auto.IDLE)

    def test_stopped_only_when_explicitly_gone(self):
        for status in ("不在", "已停", "已终止"):
            self.assertEqual(auto.rank(dict(id="a", status=status), "idle"), auto.STOP, status)
        self.assertNotIn(auto.STOP, [auto.rank(dict(id="a", status=s), "idle") for s in ("空闲", "做完", "在跑")])

    def test_blocked_without_line_waits_for_me(self):
        self.assertEqual(auto.rank(dict(id="a", status="等确认"), "idle"), auto.WAIT)

    def test_kids_cannot_override_whole_line_wait_or_run(self):
        self.assertEqual(auto.rank(dict(id="a", status="做完"), "old", ["run"]), auto.WAIT)
        self.assertEqual(auto.rank(dict(id="a", status="做完"), "you", ["run", "back"]), auto.WAIT)
        self.assertEqual(auto.rank(dict(id="a", status="在跑"), "run", ["old"]), auto.RUN)  # 整线在跑不被子会话的等我改档

    def test_kids_lift_an_idle_parent_only(self):
        p = dict(id="a", status="做完")
        self.assertEqual(auto.rank(p, "idle", ["old"]), auto.WAIT)
        self.assertEqual(auto.rank(p, "idle", ["you"]), auto.WAIT)
        self.assertEqual(auto.rank(p, "idle", ["run"]), auto.RUN)
        self.assertEqual(auto.rank(p, "oth", ["back"]), auto.BG)
        self.assertEqual(auto.rank(p, "idle", ["old", "run"]), auto.WAIT)  # 同时有等我与运行中：等我在前
        self.assertEqual(auto.rank(p, "idle", ["run", "back"]), auto.BG)  # 同时有后台运行与运行中：后台运行在前

    def test_sleep_suggested_sinks_below_active_even_with_wait_or_urgent(self):
        """建议休眠即使挂着历史等你/等确认/子会话提醒，也沉底到普通闲置之后、已停之前。"""
        for state, status, kids in (
            ("you", "做完", ()),
            ("old", "等确认", ()),
            ("run", "在跑", ()),
            ("idle", "做完", ("you",)),
        ):
            p = dict(id="s", status=status, sleep_suggested=True, line_tag="urgent")
            self.assertEqual(auto.rank(p, state, kids), auto.SLEEP_SUG)
        self.assertGreater(auto.SLEEP_SUG, auto.IDLE)
        self.assertLess(auto.SLEEP_SUG, auto.STOP)
        # 已停仍排在建议休眠之后
        self.assertEqual(auto.rank(dict(id="x", status="已停", sleep_suggested=True), "idle"), auto.STOP)


class TestFoldable(unittest.TestCase):
    def test_waiting_for_others_is_idle_tier_but_never_folded(self):
        self.assertEqual(auto.rank(dict(id="a", status="做完"), "oth"), auto.IDLE)
        self.assertFalse(auto.foldable(auto.IDLE, "", False, False, "oth"))
        self.assertTrue(auto.foldable(auto.IDLE, "", False, False, "idle"))

    def test_stopped_folds_and_hard_exclusions_stay(self):
        self.assertTrue(auto.foldable(auto.STOP, "", False, False, "idle"))
        self.assertFalse(auto.foldable(auto.IDLE, "卡住", False, False, "idle"))
        self.assertFalse(auto.foldable(auto.IDLE, "", True, False, "idle"))
        self.assertFalse(auto.foldable(auto.IDLE, "", False, True, "idle"))
        self.assertFalse(auto.foldable(auto.RUN, "", False, False, "idle"))
        self.assertFalse(auto.foldable(auto.BG, "", False, False, "idle"))
        self.assertFalse(auto.foldable(auto.WAIT, "", False, False, "idle"))


class TestRowMarkup(unittest.TestCase):
    def test_row_for_waiting_others_is_not_foldable(self):
        panes = [dict(id="w1:p1", name="#1 等别人", status="做完", color="#000", mt=1)]
        with mock.patch.object(listing.tiers, "key", return_value="oth"):
            text = listing.side([("Tower", panes)], None, ())
        self.assertRegex(text, rf'data-rank="{auto.IDLE}"[^>]*data-fold="0"')

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_TASKS_FILE": self.tmp + "/tasks.json", "TOWER_BOARD_STATUS_DIR": self.tmp,
            "TOWER_MIRROR_ROOTS": "{}", "TOWER_SESSION_SEEN": self.tmp + "/seen.json"}))

    def side(self, panes, pins=(), selected=None):
        return listing.side([("Tower", panes)], selected, pins)

    def test_rows_carry_rank_mt_and_fold_flag(self):
        panes = [dict(id="w1:p1", name="#1 跑", status="在跑", color="#000", mt=1700000000),
                 dict(id="w1:p2", name="#2 空", status="做完", color="#000", mt=1600000000),
                 dict(id="w1:p3", name="#3 卡", status="做完", color="#000", mt=1600000000, stuck="x")]
        text = self.side(panes, selected="w1:p9")
        rows = re.findall(r'<div class="pr[^>]*>', text)
        self.assertEqual(len(rows), 3)
        got = [(re.search(r'data-rank="(\d)"', r).group(1), re.search(r'data-mt="(\d+)"', r).group(1),
                re.search(r'data-fold="(\d)"', r).group(1)) for r in rows]
        self.assertEqual(sorted(got), sorted([(str(auto.RUN), "1700000000", "0"), (str(auto.IDLE), "1600000000", "1"), (str(auto.IDLE), "1600000000", "0")]))

    def test_manual_output_unchanged_except_attrs(self):
        panes = [dict(id="w1:p1", name="#1 甲", status="做完", color="#000"),
                 dict(id="w1:p2", name="#2 乙", status="做完", color="#000")]
        text = self.side(panes, pins=("w1:p2",))
        stripped = re.sub(r' data-(rank|mt|fold)="[^"]*"', "", text)
        self.assertIn("<h3>置顶</h3>", stripped)
        self.assertLess(stripped.index("w1%3Ap2"), stripped.index("w1%3Ap1"))
        self.assertEqual(stripped.count('class="pin-grip"'), 1)

    def test_sleep_suggested_sinks_below_active_in_manual_and_auto_keeping_pins_and_sleeping_order(self):
        """手动与自动模式均把建议休眠沉底在活跃会话之后、已休眠折叠之前；置顶保持置顶优先。"""
        panes = [
            dict(id="w1:p1", name="#1 置顶建议休眠", status="做完", color="#000", mt=100, sleep_suggested=True, line_tag="urgent"),
            dict(id="w1:p2", name="#2 建议休眠带火苗", status="做完", color="#000", mt=900, sleep_suggested=True, line="you", line_label="待你指示", line_tag="urgent"),
            dict(id="w1:p3", name="#10 正常活跃", status="在跑", color="#000", mt=500, line="run", line_label="在跑"),
            dict(id="w1:p4", name="#20 普通闲置", status="做完", color="#000", mt=400, line="idle", line_label="空闲"),
            dict(id="w1:p5", name="#3 已休眠", status="做完", color="#000", mt=50, sleeping=True),
        ]
        html = self.side(panes, pins=("w1:p1",), selected="w1:p99")
        # 手动顺序：置顶(p1) -> 正常活跃(p3) -> 普通闲置(p4) -> 建议休眠(p2) -> 已休眠折叠(p5)
        pids = re.findall(r'data-pid="(w1:p\d+)"', html)
        self.assertEqual(pids, ["w1:p1", "w1:p3", "w1:p4", "w1:p2", "w1:p5"])
        # data-rank: p2 为 SLEEP_SUG，大于 p3(RUN) 和 p4(IDLE)
        self.assertRegex(html, rf'data-rank="{auto.SLEEP_SUG}"[^>]*><a[^>]*data-pid="w1:p2"')
        if shutil.which("node"):
            items = [
                dict(id="w1:p1", rank=auto.SLEEP_SUG, mt=100, pin=True, urg=True, unr=False, sel=False),
                dict(id="w1:p2", rank=auto.SLEEP_SUG, mt=900, pin=False, urg=True, unr=True, sel=False),
                dict(id="w1:p3", rank=auto.RUN, mt=500, pin=False, urg=False, unr=False, sel=False),
                dict(id="w1:p4", rank=auto.IDLE, mt=400, pin=False, urg=False, unr=False, sel=False),
            ]
            js = (
                "var sl=null,localStorage={getItem(){return null},setItem(){}},document={addEventListener(){},querySelectorAll(){return[]}},window={addEventListener(){}};\n"
                + auto.JS
                + f"\nconsole.log(JSON.stringify(autoPlan({json.dumps(items)}, {{}}, 1000, false).order));"
            )
            r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=10)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout), ["w1:p1", "w1:p3", "w1:p4", "w1:p2"])


class TestSettingsPanel(unittest.TestCase):
    def test_choice_lives_in_settings_and_not_on_the_list(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        for word in ('data-autosort="manual"', 'data-autosort="auto"', "手动", "自动"):
            self.assertIn(word, auto.PANEL)
        self.assertIn(auto.PANEL, mirror_settings.panel())
        with mock.patch.object(mirror_sessions, "sessions", return_value=[("T", [dict(id="w1:p1", name="#1 a", status="做完", color="#000")])]), \
                mock.patch.object(mirror_sessions, "_enrich"), mock.patch.object(mirror_sessions.mc, "warm"):
            page = mirror_sessions.page(None, "tok")
        self.assertNotIn("data-autosort", page[page.index('<div class="side"'):page.index('id="sidelist"')])

    def test_no_tier_titles_or_autofold_in_auto_script(self):
        for gone in ("AUTO_NAME", "function autoHead(", "autoFoldEl", "autofold"):
            self.assertNotIn(gone, auto.JS)
        self.assertLess(auto.WAIT, auto.RUN)

    def test_section_banner_css_marks_pin_section(self):
        self.assertRegex(auto.CSS, r"h3\.asec\{[^}]*font-weight:\s*[67]00")

    def test_css_js_bundled_into_page(self):
        from tower_app.features.web.chat.mirror_sessions_ui import CSS, JS
        self.assertIn(auto.JS.strip()[:80], JS)
        self.assertIn(".auto-sort", CSS)

    def test_all_side_replacements_go_through_sideSet(self):
        import tower_app.features.web.chat.mirror_ui_chat as mirror_ui_chat
        from tower_app.features.web.home.mirror_ui_pin import PIN_JS
        self.assertIn("sideSet(d.side)", mirror_ui_chat.EXT_JS)
        self.assertIn("sideSet(d.side)", PIN_JS)
        self.assertNotIn("sl.innerHTML=d.side", mirror_ui_chat.EXT_JS + PIN_JS)

    def test_pin_drag_disabled_in_auto(self):
        from tower_app.features.web.home.mirror_ui_pinsort import SORT_JS
        self.assertIn("autoOn", SORT_JS)


HEAD = r"""
var sl=null,q=null,filt=function(){},mark=function(){},store={},
localStorage={getItem(k){return store[k]==null?null:store[k]},setItem(k,v){store[k]=v}},
document={addEventListener(){},querySelectorAll(){return[]},getElementById(){return null}},window={addEventListener(){}};
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestPlanScript(unittest.TestCase):
    def run_js(self, body):
        r = subprocess.run(["node", "-e", HEAD + auto.JS + "\n" + body], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_orders_by_tier_then_recent_activity(self):
        got = self.run_js('''var eff={};var it=[{id:"a",rank:1,mt:100},{id:"b",rank:0,mt:50},{id:"c",rank:0,mt:5000},{id:"d",rank:2,mt:9999}];
console.log(JSON.stringify(autoPlan(it,eff,0,false).order))''')
        self.assertEqual(got, ["c", "b", "a", "d"])

    def test_urgent_then_unread_then_activity_inside_one_tier(self):
        got = self.run_js('''var eff={};var it=[{id:"read-new",rank:1,mt:9000},{id:"unread-old",rank:1,mt:30,unr:true},
{id:"urg-read-old",rank:1,mt:30,urg:true},{id:"urg-unread",rank:1,mt:30,urg:true,unr:true},{id:"unread-new",rank:1,mt:6000,unr:true},{id:"read-old",rank:1,mt:60}];
console.log(JSON.stringify(autoPlan(it,eff,0,false).order))''')
        # 紧急（未读在前）> 普通未读（活动新在前）> 普通已读；紧急已读高于普通未读
        self.assertEqual(got, ["urg-unread", "urg-read-old", "unread-new", "unread-old", "read-new", "read-old"])

    def test_urgent_never_crosses_tier_or_pin_section(self):
        got = self.run_js('''var eff={};var it=[{id:"urg-idle",rank:2,mt:0,urg:true,unr:true},{id:"run",rank:1,mt:0},{id:"wait",rank:0,mt:0},
{id:"p-run",rank:1,mt:0,pin:true},{id:"p-urg-idle",rank:2,mt:0,pin:true,urg:true}];
console.log(JSON.stringify(autoPlan(it,eff,0,false).order))''')
        self.assertEqual(got, ["p-run", "p-urg-idle", "wait", "run", "urg-idle"])

    def test_urgent_and_unread_changes_also_wait_two_seconds(self):
        got = self.run_js('''var eff={},a={id:"a",rank:1,mt:0},b={id:"b",rank:1,mt:0};autoPlan([a,b],eff,0,false);
var up=[a,{id:"b",rank:1,mt:0,urg:true}],r1=autoPlan(up,eff,1000,false),r2=autoPlan(up,eff,3100,false);
var un=[{id:"a",rank:1,mt:0,unr:true},{id:"b",rank:1,mt:0,urg:true}],r3=autoPlan(un,eff,3200,false),r4=autoPlan(un,eff,5300,false);
console.log(JSON.stringify([r1.order,r1.pend,r2.order,r2.pend,r3.order,r4.order]))''')
        self.assertEqual(got, [["a", "b"], True, ["b", "a"], False, ["b", "a"], ["b", "a"]])

    def test_marks_use_real_row_markers_and_selected_is_not_unread(self):
        got = self.run_js('''var row=function(m){return{querySelector:function(s){return m[s]||null}}};
console.log(JSON.stringify([autoMarks(row({"i.ut.urgent":1,"a.unread":1,"a.sel":1})),autoMarks(row({"a.unread":1})),autoMarks(row({"a.sel":1,"i.ut.urgent":1})),autoMarks(row({}))]))''')
        self.assertEqual(got, [{"urg": True, "unr": True, "sel": True}, {"urg": False, "unr": True, "sel": False}, {"urg": True, "unr": False, "sel": True}, {"urg": False, "unr": False, "sel": False}])

    def test_selected_child_icon_counts_as_selected_but_not_in_fingerprint(self):
        self.assertIn('querySelector(".subw.subsel")', auto.JS)
        self.assertIn('Array.prototype.forEach.call(fp.querySelectorAll(".subw")', auto.JS)
        self.assertIn('info.rowSel', auto.JS)

    def test_server_row_carries_urgent_tag_and_unread_class_the_script_reads(self):
        self.assertIn('"i.ut.urgent"', auto.JS)
        self.assertIn('"a.unread"', auto.JS)
        self.assertRegex(listing.__dict__["UTAG"]["urgent"], "急")

    def test_equal_values_keep_previous_position(self):
        got = self.run_js('''var eff={};autoPlan([{id:"x",rank:0,mt:0},{id:"y",rank:0,mt:0}],eff,0,false);
console.log(JSON.stringify(autoPlan([{id:"y",rank:0,mt:0},{id:"x",rank:0,mt:0}],eff,100,false).order))''')
        self.assertEqual(got, ["x", "y"])

    def test_change_moves_only_after_two_stable_seconds(self):
        got = self.run_js('''var eff={},base=[{id:"a",rank:1,mt:0},{id:"b",rank:0,mt:0}],up=[{id:"a",rank:0,mt:99999},{id:"b",rank:0,mt:0}];
autoPlan(base,eff,0,false);var r1=autoPlan(up,eff,1000,false),r2=autoPlan(up,eff,2900,false),r3=autoPlan(up,eff,3100,false);
console.log(JSON.stringify([r1.order,r1.pend,r2.order,r2.pend,r3.order,r3.pend]))''')
        self.assertEqual(got, [["b", "a"], True, ["b", "a"], True, ["a", "b"], False])

    def test_flap_inside_two_seconds_never_moves(self):
        got = self.run_js('''var eff={},base=[{id:"a",rank:1,mt:0},{id:"b",rank:0,mt:0}],up=[{id:"a",rank:0,mt:0},{id:"b",rank:0,mt:0}];
autoPlan(base,eff,0,false);autoPlan(up,eff,1000,false);var r=autoPlan(base,eff,2000,false);var r2=autoPlan(up,eff,3500,false);
console.log(JSON.stringify([r.order,r.pend,r2.order,r2.pend]))''')
        self.assertEqual(got, [["b", "a"], False, ["b", "a"], True])  # 抖回去清零，再变从头计时

    def test_selected_unread_keeps_unread_tier_until_left_then_moves_after_stable(self):
        got = self.run_js('''var eff={},a={id:"a",rank:1,mt:5000},b={id:"b",rank:1,mt:100,unr:true};autoPlan([a,b],eff,0,false);
var rd={id:"b",rank:1,mt:100,unr:false,sel:true},r1=autoPlan([a,rd],eff,1000,false),r2=autoPlan([a,rd],eff,5000,false);
var away={id:"b",rank:1,mt:100,unr:false,sel:false},r3=autoPlan([a,away],eff,5100,false),r4=autoPlan([a,away],eff,7100,false);
console.log(JSON.stringify([r1.order,r1.pend,r1.due,r2.order,r2.pend,r3.order,r3.pend,r3.due,r4.order,r4.pend]))''')
        # 选中时未读->已读：保持未读档位原位，不挂 2 秒定时器；切走后再按正常 2 秒稳定期自然下移
        self.assertEqual(got, [["b", "a"], False, None, ["b", "a"], False, ["b", "a"], True, 7100, ["a", "b"], False])

    def test_external_unread_change_still_waits_while_selected_other_row(self):
        got = self.run_js('''var eff={},base=[{id:"a",rank:1,mt:0,sel:true},{id:"b",rank:1,mt:0}];autoPlan(base,eff,0,false);
var up=[{id:"a",rank:1,mt:0,sel:true},{id:"b",rank:1,mt:0,unr:true}];var r1=autoPlan(up,eff,1000,false),r2=autoPlan(up,eff,3100,false);
console.log(JSON.stringify([r1.order,r1.pend,r2.order]))''')
        self.assertEqual(got, [["a", "b"], True, ["b", "a"]])

    def test_hold_freezes_then_catches_up_without_new_timer(self):
        got = self.run_js('''var eff={},base=[{id:"a",rank:1,mt:0},{id:"b",rank:0,mt:0}],up=[{id:"a",rank:0,mt:99999},{id:"b",rank:0,mt:0}];
autoPlan(base,eff,0,false);autoPlan(up,eff,100,false);var h=autoPlan(up,eff,9000,true),r=autoPlan(up,eff,9100,false);
console.log(JSON.stringify([h.order,h.pend,r.order,r.pend]))''')
        self.assertEqual(got, [["b", "a"], True, ["a", "b"], False])

    def test_removed_rows_are_forgotten(self):
        got = self.run_js('''var eff={};autoPlan([{id:"a",rank:0,mt:0}],eff,0,false);autoPlan([],eff,10,false);console.log(JSON.stringify(Object.keys(eff)))''')
        self.assertEqual(got, [])

    def test_layout_flattens_all_rows_without_tier_headings_or_folds(self):
        got = self.run_js('''var b=function(id,fold,hot){return{id:id,hub:"work",pin:false,fold:fold,hot:hot}};
var lay=autoLayout([b("r1"),b("r2"),b("w"),b("u",true,true),b("i",true,false),b("s",true,false)]);
console.log(JSON.stringify(lay.map(g=>g.kind==="sec"?[g.kind,g.sec]:[g.kind,g.block.id])))''')
        self.assertEqual(got, [["row", "r1"], ["row", "r2"], ["row", "w"], ["row", "u"], ["row", "i"], ["row", "s"]])

    def test_pinned_section_sorts_above_unpinned_each_by_tier_then_activity(self):
        got = self.run_js('''var eff={};var it=[{id:"u-wait",rank:0,mt:9999,pin:false},{id:"p-idle",rank:2,mt:10,pin:true},{id:"p-run-old",rank:1,mt:50,pin:true},
{id:"p-run-new",rank:1,mt:5000,pin:true},{id:"p-wait",rank:0,mt:1,pin:true},{id:"u-run",rank:1,mt:7,pin:false},{id:"p-stop",rank:3,mt:1,pin:true}];
console.log(JSON.stringify(autoPlan(it,eff,0,false).order))''')
        self.assertEqual(got, ["p-wait", "p-run-new", "p-run-old", "p-idle", "p-stop", "u-wait", "u-run"])

    def test_pin_change_moves_row_between_sections_at_once(self):
        got = self.run_js('''var eff={};autoPlan([{id:"a",rank:1,mt:0,pin:false},{id:"b",rank:1,mt:0,pin:false}],eff,0,false);
console.log(JSON.stringify(autoPlan([{id:"a",rank:1,mt:0,pin:false},{id:"b",rank:1,mt:0,pin:true}],eff,10,false).order))''')
        self.assertEqual(got, ["b", "a"])  # 置顶/取消置顶是用户动作，不等 2 秒

    def test_pinned_rows_stay_flat_inside_their_section(self):
        got = self.run_js('''var b=function(id,pin,fold){return{id:id,hub:"work",pin:pin,fold:fold,hot:false}};
var lay=autoLayout([b("pw",true),b("pi",true,true),b("uw",false),b("ur",false),b("ui",false,true)]);
var show=g=>g.kind==="sec"?[g.kind,g.sec,g.name,g.blocks.map(x=>x.id)]:[g.kind,g.block.id];
console.log(JSON.stringify(lay.map(show)))''')
        self.assertEqual(got, [["sec", "pin", "置顶", ["pw", "pi"]], ["row", "pw"], ["row", "pi"],
                               ["sec", "rest", "未置顶", ["uw", "ur", "ui"]], ["row", "uw"], ["row", "ur"], ["row", "ui"]])

    def test_layout_has_pin_and_rest_banners_only_when_pins_exist(self):
        got = self.run_js('''var b=function(id,pin,fold){return{id:id,hub:"work",pin:pin,fold:fold,hot:false}};
var one=autoLayout([b("uw",false),b("ur",false)]);
console.log(JSON.stringify(one.map(g=>g.kind==="sec"?[g.kind,g.sec]:[g.kind,g.block.id])))''')
        self.assertEqual(got, [["row", "uw"], ["row", "ur"]])

    def test_anchor_skipped_at_top_and_when_hidden_in_fold(self):
        got = self.run_js('''var sc={scrollTop:0,getBoundingClientRect(){return{top:0}}};
var rects={a:{top:50,bottom:90,height:40}};
var a={dataset:{pid:"a"},getBoundingClientRect(){return rects.a}};
sl={closest(){return sc},querySelectorAll(){return[a]}};
var r0=autoAnchor();sc.scrollTop=100;var r1=autoAnchor();
rects.a={top:0,bottom:0,height:0};autoRestore(r1);var st=sc.scrollTop;
rects.a={top:80,bottom:120,height:40};autoRestore(r1);
console.log(JSON.stringify([r0,!!r1,st,sc.scrollTop]))''')
        self.assertEqual(got, [None, True, 100, 130])

    def test_hold_unlocks_on_cancel_blur_and_released_mouse(self):
        got = self.run_js('''var now=Date.now();autoDownAt=now;var a=autoHeld(now+60000);autoUnlock();var b=autoDownAt>0;
autoDownAt=now;autoMouseCheck({pointerType:"mouse",buttons:0});var c=autoDownAt;
autoDownAt=now;autoMouseCheck({pointerType:"mouse",buttons:1});var d=autoDownAt>0;
console.log(JSON.stringify([a,b,c,d]))''')
        self.assertEqual(got, [True, False, 0, True])  # 按住不设超时；松开类事件才解锁

    def test_unlock_events_are_wired(self):
        for ev in ("pointerup", "pointercancel", "touchend", "touchcancel", "mouseup", "blur", "visibilitychange"):
            self.assertIn(f'"{ev}"', auto.JS)
        self.assertNotIn("HOLD_MAX", auto.JS)

    def test_selected_row_entering_running_skips_two_second_wait(self):
        got = self.run_js('''var eff={};
autoPlan([{id:"wait",rank:0,mt:100},{id:"sel",rank:2,mt:100,sel:true},{id:"bg",rank:2,mt:90}],eff,1000,false);
var r1=autoPlan([{id:"wait",rank:0,mt:100},{id:"sel",rank:1,mt:100,sel:true},{id:"bg",rank:1,mt:90}],eff,1100,false);
var eff2={};
autoPlan([{id:"a",rank:2,mt:100,sel:true}],eff2,1000,false);
var rHold=autoPlan([{id:"a",rank:1,mt:100,sel:true}],eff2,1100,true);
console.log(JSON.stringify([eff.sel.r,eff.bg.r,r1.order,r1.pend,eff2.a.r,rHold.pend]))''')
        # 选中行变运行中立刻采纳（跳过 2 秒防跳）；后台未选中行仍等 2 秒；按住期间不立刻采纳
        self.assertEqual(got, [1, 2, ["wait", "sel", "bg"], True, 2, True])

    def test_send_post_polls_early_at_500ms(self):
        import tower_app.features.web.chat.mirror_ui_send_post as sp
        self.assertIn("setTimeout(poll,500)", sp.POST_JS)
        self.assertIn("setTimeout(poll,1500)", sp.POST_JS)
        self.assertIn("setTimeout(poll,4000)", sp.POST_JS)


if __name__ == "__main__":
    unittest.main()


HUB_HEAD = r"""
var hubChoice="all",sl=null,localStorage={getItem(){return null},setItem(){}};
function mkh(){var c={textContent:"x"};return{tagName:"H3",style:{},classList:{contains:k=>k==="asg"},querySelector:()=>c,c}}
function mkr(hub,cls,text){return{tagName:"DIV",textContent:text||"",dataset:{hub,search:""},style:{},classList:{contains:k=>cls.includes(k)}}}
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestHeadingCounts(unittest.TestCase):
    def test_counts_follow_tab_and_empty_heading_hides(self):
        import tower_app.features.web.home.mirror_ui_hub as hub
        body = r"""
var h1=mkh(),h2=mkh(),h3=mkh();
sl={children:[h1,mkr("work",["pr"],"甲 货代"),mkr("personal",["pr"],"乙"),mkr("work",["pr","sub"],"甲子"),
 h2,mkr("personal",["pr"],"丙"),h3,mkr("work",["idlefold"],"折叠")],querySelectorAll(k){return k==="[data-hub-tab]"?[]:[]}};
function out(){return JSON.stringify([h1,h2,h3].map(h=>[h.style.display,h.c.textContent]))}
hubChoice="all";hubFilter();var a=out();
hubChoice="work";hubFilter();var b=out();
console.log(JSON.stringify([a,b]))"""
        r = subprocess.run(["node", "-e", HUB_HEAD + hub.JS + body], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        a, b = [json.loads(x) for x in json.loads(r.stdout)]
        self.assertEqual(a, [["", 2], ["", 1], ["none", 0]])  # 子行、折叠不计数；只剩折叠的标题隐藏
        self.assertEqual(b, [["", 1], ["none", 0], ["none", 0]])


    def test_section_banner_hides_without_match_and_counts_folds(self):
        import tower_app.features.web.home.mirror_ui_hub as hub
        body = r"""
function mks(){var c={textContent:"x"};return{tagName:"H3",style:{},classList:{contains:k=>k==="asg"||k==="asec"},querySelector:()=>c,c}}
var s1=mks(),h1=mkh(),s2=mks(),h2=mkh();
var fold=mkr("work",["idlefold"],"折叠");fold.dataset.n="3";
sl={children:[s1,h1,mkr("work",["pr"],"甲"),mkr("work",["pr","sub"],"甲子"),s2,h2,fold],querySelectorAll(){return[]}};
function out(){return JSON.stringify([s1,h1,s2,h2].map(h=>[h.style.display,h.c.textContent]))}
hubChoice="all";hubFilter();var a=out();
hubChoice="personal";hubFilter();var b=out();
console.log(JSON.stringify([a,b]))"""
        r = subprocess.run(["node", "-e", HUB_HEAD + hub.JS + body], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        a, b = [json.loads(x) for x in json.loads(r.stdout)]
        self.assertEqual(a, [["", 1], ["", 1], ["", 3], ["none", 0]])  # 置顶区 1 行；未置顶区只剩折叠：区标题留着并计折叠里的 3 条，档位小标题藏
        self.assertEqual([x[0] for x in b], ["none"] * 4)  # 该页签下两区都没有：不留空头

    def test_section_banner_stops_at_raw_heading_and_ignores_stale_and_parked(self):
        import tower_app.features.web.home.mirror_ui_hub as hub
        body = r"""
function mks(){var c={textContent:"x"};return{tagName:"H3",style:{},classList:{contains:k=>k==="asg"||k==="asec"},querySelector:()=>c,c}}
function raw(){return{tagName:"H3",style:{},classList:{contains:()=>false},querySelector:()=>null}}
var s=mks(),h=mkh(),pk=raw(),stale=mkr("work",["stale"],"3 个旧会话"),pkrow=mkr("parked",["pr"],"停放甲");
pkrow.dataset.resume="1";
sl={children:[s,h,mkr("work",["pr"],"甲"),stale,pk,pkrow],querySelectorAll(){return[]}};
function out(){return JSON.stringify([s.style.display,s.c.textContent,h.style.display,h.c.textContent,pk.style.display,pkrow.style.display,stale.style.display])}
hubChoice="all";hubFilter();var a=out();
sl.querySelectorAll=function(k){return k==="[data-hub-tab]"?[{dataset:{hubTab:"parked"},setAttribute(){}}]:[]};hubChoice="parked";hubFilter();var b=out();
sl.children=[s,h,stale,pk,pkrow];hubChoice="all";hubFilter();var c=out();
console.log(JSON.stringify([a,b,c]))"""
        r = subprocess.run(["node", "-e", HUB_HEAD + hub.JS + body], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        a, b, c = [json.loads(x) for x in json.loads(r.stdout)]
        self.assertEqual(a[:4], ["", 1, "", 1])  # 旧影子不进置顶区/档位计数
        self.assertEqual(b[0], "none")  # 切停放页签：自动分区标题不会因停放行误显
        self.assertEqual(c[0], "none")  # 只有旧影子、停放：分区标题藏
