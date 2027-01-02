"""机器人插件：档案、分组、快照、列表顶上的机器人区、来信定位和接口。"""
import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions  # noqa: F401 先把核心加载起来
from tower_app.plugin_api import Request
from tower_app.features.web.core import mirror_plugins as plugins
import tower_app.features.web.home.mirror_category as cat
import tower_app.features.web.home.mirror_list as listing
from tower_plugins.bots import avatar_art, avatars, kids, launch, mention, peers, sidebar, snapshot, store, web

BOSS = {"id": "w1:p1", "sid": "s1", "name": "工作总管", "status": "空闲", "color": "#000", "agent": "claude", "hub": "work", "mt": 300}
DESK = {"id": "w1:p2", "sid": "s2", "name": "部署台", "status": "在跑", "color": "#000", "agent": "claude", "hub": "work", "mt": 200}
TASK = {"id": "w1:p3", "sid": "s3", "name": "#3 修登录", "status": "在跑", "color": "#000", "agent": "claude", "hub": "work", "mt": 100}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.tmp / "bots.json"
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_BOTS_FILE": str(self.file), "TOWER_BOTS_LOG": str(self.tmp / "bots.log"), "TOWER_SESSION_META_FILE": str(self.tmp / "meta.json"),
            "TOWER_TASKS_FILE": str(self.tmp / "tasks.json"), "TOWER_BOARD_STATUS_DIR": str(self.tmp), "TOWER_SESSION_SEEN": str(self.tmp / "seen.json"), "TOWER_MIRROR_ROOTS": "{}"}))
        snapshot.invalidate_cache()
        self.addCleanup(snapshot.invalidate_cache)

    def awaiting(self, sid, *items):
        (self.tmp / f"{sid}.json").write_text(json.dumps({"awaiting_items": list(items)}, ensure_ascii=False))

    def write(self, data):
        self.file.write_text(json.dumps(data, ensure_ascii=False))


PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4z8DwHwAFAAH/iZk9HQAAAABJRU5ErkJggg=="


class AvatarTest(Base):
    def test_every_icon_has_a_drawing_in_every_style_and_state(self):
        self.assertEqual(set(avatar_art.TONES), store.ICON_SET)
        self.assertEqual(set(avatar_art.PLANETS), store.ICON_SET)
        self.assertEqual(len(set(avatar_art.PLANETS.values())), len(store.ICON_SET))  # 一个用途一颗，不重样
        for icon in store.ICON_SET:
            faces = {avatar_art.draw("bubble", icon, st) for st in ("online", "running", "sleeping")}
            self.assertEqual(len(faces), 3, icon)  # 状态看得出来
            for svg in faces:
                ET.fromstring(svg)
                self.assertIn("QID", svg)

    def test_similar_ids_never_share_a_gradient(self):
        ids = [set(re.findall(r' id="([^"]+)"', avatars.html({"id": pid, "icon": "compass"}, "bubble", "online")[1])) for pid in ("op", "ops", "opg")]
        self.assertEqual(len(set.union(*ids)), sum(map(len, ids)))

    def test_saving_with_a_picture_goes_through_the_api(self):
        with mock.patch.object(web, "_pane", return_value=None):
            got = json.loads(web.save(Request(path="/bots/save", data={"name": "助手", "avatar_image": PNG})).body)["bot"]
            self.assertTrue(avatars.image_path(got["avatar"][4:]))
            same = json.loads(web.save(Request(path="/bots/save", data={"id": got["id"], "name": "助手"})).body)["bot"]
            bad = web.save(Request(path="/bots/save", data={"id": got["id"], "name": "助手", "avatar_image": "data:image/png;base64,eA=="}))
        self.assertEqual((same["avatar"], bad.status, store.load()["bots"][got["id"]]["avatar"]), (got["avatar"], 400, got["avatar"]))

    def test_old_file_gets_the_default_and_strange_values_fall_back(self):
        self.write({"version": 2, "groups": [], "style": "x", "bots": {"a": {"name": "日报审核台", "icon": "file-text"}, "b": {"name": "助手", "avatar": "img:../../etc/passwd"}}})
        data = store.load()
        self.assertEqual((data["style"], data["motion"], data["bots"]["a"]["icon"], data["bots"]["b"]["avatar"]), ("bubble", True, "radar", ""))
        store.arrange({"op": "style", "style": "planet"})
        store.arrange({"op": "motion", "on": False})
        self.assertEqual((store.load()["style"], store.load()["motion"]), ("planet", False))
        with self.assertRaises(ValueError):
            store.arrange({"op": "style", "style": "x"})
        self.assertEqual(store.save_profile({"id": "a", "name": "日报审核台", "icon": "file-text"})["icon"], "file-text")  # 自己挑的不再改
        self.assertEqual(store.load()["bots"]["a"]["icon"], "file-text")

    def test_uploaded_picture_is_kept_served_and_survives_other_edits(self):
        made = store.save_profile({"name": "助手", "avatar": avatars.keep_image(PNG)})
        name = made["avatar"][4:]
        self.assertEqual(avatars.look(made, "planet"), ("img", name))
        self.assertEqual(store.save_profile({"id": made["id"], "name": "助手", "role": "改职责"})["avatar"], made["avatar"])
        got = web.avatar(Request(path="/bots/avatar", query={"f": [name]}))
        self.assertEqual((got.status, got.type, got.body[:4]), (200, "image/png", b"\x89PNG"))
        for bad in ("", "../bots.json", name + "x"):
            self.assertEqual(web.avatar(Request(path="/bots/avatar", query={"f": [bad]})).status, 404)
        (avatars.folder() / name).unlink()
        self.assertEqual(avatars.look(made, "planet"), ("planet", ""))  # 图丢了跟整套

    def test_planets_are_real_pictures_and_only_those_are_served(self):
        work, mine = (avatars.html({"id": "a", "icon": store.TEMPLATES[n][2]}, "planet", "online")[1] for n in ("工作总管", "个人总管"))
        self.assertIn("f=moon&amp;v=", work)
        self.assertIn("f=earth&amp;v=", mine)
        self.assertIn("<svg", avatars.html({"id": "a", "icon": "compass"}, "bubble", "online")[1])  # 换回气泡就是气泡
        self.assertEqual([avatars.html({"id": "a", "icon": "mic"}, "planet", s)[1].count("bt-moon") for s in ("running", "online", "sleeping")], [1, 0, 0])
        for name in (*avatar_art.PLANETS.values(), "satellite"):
            got = web.planet(Request(path="/bots/planet", query={"f": [name]}))
            self.assertEqual((got.status, got.type, got.body[8:12]), (200, "image/webp", b"WEBP"))
            self.assertLess(len(got.body), 10 * 1024)
        self.assertIn("immutable", dict(got.headers)["Cache-Control"])
        self.assertIn("f=earth", avatars.html({"id": "a", "icon": "briefcase"}, "planet", "running")[1])  # 月球自己由小地球绕
        self.assertEqual(json.loads((Path(web.__file__).with_name("plugin.json")).read_text())["routes"]["GET /bots/planet"], "web:planet")
        for bad in ("", "../avatars", "earth.webp"):
            self.assertEqual(web.planet(Request(path="/bots/planet", query={"f": [bad]})).status, 404)

    def test_only_small_real_pictures(self):
        svg = "data:image/svg+xml;base64," + base64.b64encode(b"<svg onload=alert(1)>").decode()
        big = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"0" * avatars.IMAGE_MAX).decode()
        for bad in (svg, big, "data:image/png;base64,@@", "x", 5):
            with self.subTest(bad=str(bad)[:30]), self.assertRaises(ValueError):
                avatars.keep_image(bad)
        self.assertFalse(avatars.folder().exists())


class StoreTest(Base):
    def test_new_user_starts_empty_and_only_known_names_are_guessed(self):
        self.assertEqual(store.list_profiles(), [])
        self.assertEqual([g["name"] for g in store.groups()], ["工作", "个人"])
        self.assertTrue(store.guess("个人总管")["boss"])
        self.assertIsNone(store.guess("没见过的名字"))

    def test_version_one_keeps_every_bot_and_own_group(self):
        self.write({"bots": {"mine": {"name": "周报助手", "hub": "work", "group": "客户项目", "icon": "rocket", "role": "写周报"},
                             "desk": {"name": "巡检台", "hub": "personal", "group": "日常助手"}}, "launch": {"mine": {"tool": "claude"}}})
        data = store.load()
        names = {b["name"]: b for b in data["bots"].values()}
        self.assertLessEqual({*store.TEMPLATES, "周报助手", "巡检台"}, set(names))
        group = next(g for g in data["groups"] if g["name"] == "客户项目")
        self.assertEqual((names["周报助手"]["group"], names["周报助手"]["icon"], names["巡检台"]["group"]), (group["id"], "rocket", "personal"))
        self.assertEqual({n for n, b in names.items() if b["focus"]}, {"工作总管", "个人总管"})
        self.assertEqual(store.last_launches()["mine"]["tool"], "claude")
        store.arrange({"op": "focus", "id": "mine", "on": False})
        self.assertEqual(json.loads(self.file.read_text())["version"], 2)
        self.assertEqual({b["name"] for b in store.list_profiles()}, set(names))

    def test_broken_file_is_never_overwritten(self):
        self.file.write_text('{"bots": {半截')
        self.assertTrue(store.load()["broken"])
        for change in (lambda: store.save_profile({"name": "新的"}), lambda: store.arrange({"op": "group_add", "name": "甲", "hub": "work"}),
                       lambda: store.remember_launch("a", {})):
            with self.assertRaises(ValueError):
                change()
        self.assertEqual(self.file.read_text(), '{"bots": {半截')

    def test_retired_names_are_not_offered_or_recognised(self):
        """退役的两个不再是模板，同名窗口也不会被当成机器人；个人总管照旧。"""
        for name in ("想法总管", "会话看板"):
            self.assertNotIn(name, store.TEMPLATES)
            self.assertIsNone(store.guess(name))
        self.assertTrue(store.guess("个人总管")["boss"])

    def test_hand_edited_into_wrong_shape_counts_as_broken(self):
        for bad in ({"version": 2, "bots": []}, {"version": 2, "bots": {"a": {"hub": "work"}}}, {"version": 2, "bots": {}, "groups": {"a": 1}}, {"version": 2, "bots": {}, "groups": [{"id": "g", "name": "甲", "hub": "Work"}]},
                    {"version": 2, "bots": {}, "groups": [{"name": "甲", "hub": "work"}]}, {"version": 2, "bots": {}, "groups": [{"id": "g", "name": "甲", "hub": "work"}, {"id": "g", "name": "乙", "hub": "work"}]}, {"bots": {"a": "x"}}):
            self.write(bad)
            self.assertTrue(store.load()["broken"], bad)
            with self.assertRaises(ValueError):
                store.save_profile({"name": "新的"})
            self.assertEqual(json.loads(self.file.read_text()), bad)

    def test_save_checks_names_and_keeps_focus(self):
        made = store.save_profile({"name": "助手", "hub": "personal", "icon": "<x>", "role": "看测试"})
        self.assertEqual((made["group"], made["icon"], made["boss"]), ("personal", "bot", False))
        for bad in ("", "#1 线", "助手"):
            with self.assertRaises(ValueError):
                store.save_profile({"name": bad})
        store.arrange({"op": "focus", "id": made["id"], "on": True})
        again = store.save_profile({"id": made["id"], "name": "新名", "boss": True})
        self.assertEqual((again["id"], again["focus"], again["boss"], again["hub"]), (made["id"], True, True, "personal"))
        self.assertNotEqual(store.save_profile({"name": "助手"})["id"], made["id"])

    def test_focus_at_most_two(self):
        ids = [store.save_profile({"name": n})["id"] for n in ("甲", "乙", "丙")]
        for one in ids[:2]:
            store.arrange({"op": "focus", "id": one, "on": True})
        with self.assertRaisesRegex(ValueError, "最多 2 个"):
            store.arrange({"op": "focus", "id": ids[2], "on": True})

    def test_groups_move_rename_up_delete(self):
        store.arrange({"op": "group_add", "name": "客户", "hub": "work"})
        gid = store.groups()[-1]["id"]
        one = store.save_profile({"name": "甲", "hub": "personal"})
        store.arrange({"op": "move", "id": one["id"], "group": gid})
        self.assertEqual(store.find(one["id"])["hub"], "work")
        store.arrange({"op": "group_rename", "id": gid, "name": "老客户"})
        store.arrange({"op": "group_up", "id": gid})
        self.assertEqual([g["name"] for g in store.groups()], ["工作", "老客户", "个人"])
        store.arrange({"op": "group_delete", "id": gid})
        self.assertEqual(store.find(one["id"])["group"], "work")
        for bad in ({"op": "group_delete", "id": "work"}, {"op": "group_add", "name": "工作", "hub": "work"}, {"op": "group_add", "name": "x", "hub": "别的"}, {"op": "drop"}):
            with self.assertRaises(ValueError):
                store.arrange(bad)

    def test_deleted_bot_is_not_guessed_back_until_made_again(self):
        pid = store.guess("部署台")["id"]
        store.delete_profile(pid, "部署台")
        self.assertIsNone(store.find(pid, "部署台"))
        self.assertEqual(snapshot.cards([("T", [DESK])], {})[0], [])
        store.save_profile({"name": "部署台"})
        self.assertEqual(len(snapshot.cards([("T", [DESK])], {})[0]), 1)


class SnapshotTest(Base):
    def test_states_and_who_counts_as_a_bot(self):
        groups = [("T", [{**BOSS, "status": "等确认"}, DESK, {**DESK, "id": "w1:p4", "sid": "s4", "name": "日报台", "status": "空闲", "sleeping": True}, TASK,
                         {**TASK, "id": "w1:p5", "sid": "s5", "name": "随手开的"}, {**DESK, "id": "w1:p6", "sid": "s6", "name": "飞书台账", "owner": "w1:p2"}])]
        data = snapshot.snapshot(groups=groups)
        self.assertEqual({b["name"]: b["state"] for b in data["bots"]}, {"工作总管": "waiting", "部署台": "running", "日报台": "sleeping"})
        self.assertEqual({t["name"] for t in data["tasks"]}, {"#3 修登录", "随手开的"})
        self.assertEqual(data["live"]["w1:p3"], ["#3 修登录", "running"])

    def test_waiting_items_show_even_when_the_line_is_marked_quiet(self):
        self.awaiting("s1", "你拍 首页：第一版（建议）/第二版", "你做：看截图")
        one = snapshot.snapshot(groups=[("T", [{**BOSS, "line": "idle", "line_label": "空闲"}])])["bots"][0]
        self.assertEqual((one["state"], one["waits"]), ("waiting", 2))
        self.assertEqual(one["note"], "等你 2 件：首页、看截图")  # 小字只有两行，选项点进去看
        busy = snapshot.snapshot(groups=[("T", [{**BOSS, "status": "在跑"}])])["bots"][0]
        self.assertEqual((busy["state"], busy["waits"]), ("running", 0))

    def test_only_options_are_cut_from_what_it_waits_for(self):
        for raw, want in {"你拍 首页：第一版（建议）/第二版": "首页", "你拍 首页:甲／乙": "首页", "你拍 哪天发：说个日期": "哪天发：说个日期", "你做：打开 a/b：看截图": "打开 a/b：看截图",
                          "你拍 要不要合": "要不要合", "你拍 15:30 发还是明早发：现在/明早": "15:30 发还是明早发", "你拍 打开 http://a.test：开/不开": "打开 http://a.test", "你拍板：发/不发": "发/不发", "你确认 报价（建议）": "确认 报价（建议）"}.items():
            with self.subTest(raw=raw):
                self.assertEqual(kids.topic(raw), want)

    def test_renamed_bot_is_not_listed_twice(self):
        store.save_profile({"id": store.guess("部署台")["id"], "was": "部署台", "name": "发版台"})
        bots = snapshot.snapshot(groups=[("T", [{**DESK, "name": "发版台"}])])["bots"]
        self.assertEqual([(b["name"], b["pane"]) for b in bots], [("发版台", "w1:p2")])

    def test_cache_is_dropped_by_changes_made_while_computing(self):
        calls = []

        def live():
            calls.append(1)
            if len(calls) == 2:
                snapshot.invalidate_cache()
            return [("T", [BOSS])]
        with mock.patch.object(snapshot.sessions, "sessions", side_effect=live), mock.patch.object(snapshot.sessions, "_enrich"):
            self.assertEqual(snapshot.snapshot(), snapshot.snapshot())
            self.assertEqual(len(calls), 1)
            snapshot.invalidate_cache()
            snapshot.snapshot()
            self.assertIsNone(snapshot._CACHE["data"])


class SideTest(Base):
    def side(self, *panes, pins=()):
        real = plugins.ask

        def ask(hook, *a, **k):
            return sidebar.side(*a) if hook == "chat.list_top" else k.get("default") if hook.startswith(("bots.", "session.", "resident.")) else real(hook, *a, **k)
        with mock.patch.object(plugins, "ask", side_effect=ask):
            return listing.side([("T", list(panes))], None, pins)

    def test_bots_sit_on_top_and_never_repeat_below(self):
        out = self.side(BOSS, DESK, TASK, pins=("w1:p1",))
        self.assertEqual((out.count('href="/s/w1%3Ap1"'), out.count('href="/s/w1%3Ap2"')), (1, 1))
        self.assertLess(out.index('class="bots"'), out.index("修登录"))

    def test_no_bots_no_block(self):
        out = self.side(TASK)
        self.assertNotIn("bots", out)
        self.assertNotIn("任务会话", out)

    def test_waiting_bot_lights_its_tab_and_carries_a_number(self):
        self.awaiting("s1", "你做：看截图")
        self.assertIn('<i class="n">1</i>', self.side(BOSS, TASK))
        self.assertEqual(sidebar.side([("T", [BOSS])], {it["id"]: it for it in snapshot.prio.build([("T", [BOSS])])})["waiting"], {"work"})

    def test_new_answer_leaves_the_avatar_clean(self):
        """机器人有新消息没看，头像上也不加未读点；任务会话那行照旧有。"""
        (self.tmp / "seen.json").write_text(json.dumps({"w1:p2": 10, "w1:p3": 10}))
        new = {"status": "空闲", "mt": 20, "message_mt": 20}
        out = self.side({**DESK, **new}, {**TASK, **new})
        self.assertEqual(out.count('class="uw"'), 1)
        self.assertLess(out.index("部署台"), out.index("修登录"))
        self.assertGreater(out.index('class="uw"'), out.index("修登录"))
        self.assertNotIn("新消息", out)

    def test_sleeping_is_grey_without_a_badge(self):
        face = sidebar._face({"id": "a", "icon": "mic", "tone": "p", "state": "sleeping", "waits": 0}, "planet")
        self.assertIn("s-slp", face)
        self.assertNotIn("<i class=", face)

    def test_big_cards_groups_and_not_started(self):
        boss = store.save_profile({"id": store.guess("工作总管")["id"], "was": "工作总管", "name": "工作总管"})
        store.arrange({"op": "focus", "id": boss["id"], "on": True})
        store.save_profile({"name": '<b>坏名"'})
        store.arrange({"op": "group_add", "name": "客户", "hub": "work"})
        out = sidebar.side([("T", [BOSS, DESK])], {})["html"]
        self.assertEqual(out.count("bt-big"), 1)
        self.assertNotIn("<b>坏名", out)
        self.assertRegex(out, r'data-g="off"[^>]*data-work="1" data-personal="0"')
        self.assertIn("空分组", out)
        self.assertIn('data-none="personal"', out)

    def test_broken_file_says_so(self):
        self.file.write_text("{")
        self.assertIn("读不出来", sidebar.side([("T", [TASK])], {})["html"])

    def test_category_follows_the_group(self):
        pane = {"pane_id": "w1:p9", "label": "部署台", "sid": "s9", "workspace_id": "w1"}
        with mock.patch.object(plugins, "ask", side_effect=lambda hook, *a, **kw: {"部署台": "personal"} if hook == "bots.hub_overrides" else kw.get("default")):
            self.assertEqual(cat._known(pane, {}), "personal")

    def test_scripts_parse(self):
        done = subprocess.run(["node", "--check"], input=f"(()=>{{{sidebar.chat_js()}}})();", text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)


class PeersTest(Base):
    ITEMS = [("me", "", "开工", "2026-01-01T10:00:00Z", []), ("tools", [], "t1", "2026-01-01T10:01:00Z", []),
             ("ai", "", "修好了，等你合并", "2026-01-01T10:01:09Z", []), ("me", "", "好", "2026-01-01T10:02:00Z", []),
             ("ai", "", "收到，现在合并", "2026-01-01T10:03:00Z", [])]

    def spot(self, text, clock):
        return peers._spot(self.ITEMS, text, peers._time(f"2026-01-01T{clock}Z"))

    def test_same_words_win_then_what_it_said_next_then_before(self):
        self.assertEqual(self.spot("收到， 现在合并", "10:01:00"), 4)
        self.assertEqual(self.spot("登录修复完成", "10:01:02"), 2)
        self.assertEqual(self.spot("另一件事", "10:02:01"), 4)
        self.assertEqual(self.spot("另一件事", "10:05:00"), 4)
        self.assertIsNone(self.spot("另一件事", "09:00:00"))
        self.assertIsNone(peers._spot([], "x", None))

    def test_unknown_sender_or_mail_is_empty(self):
        with mock.patch.object(snapshot.sessions, "sessions", return_value=[("T", [BOSS, TASK])]), \
             mock.patch.object(snapshot.sessions, "transcript_path", return_value="x"), mock.patch.object(snapshot.sessions, "_messages", return_value=[]):
            self.assertEqual(peers.origin("w1:p99", "m", "w1:p1"), "")
            self.assertEqual(peers.origin("w1:p3", "m", "w1:p1"), "")

    def test_mentions_only_for_bots_and_only_own_side(self):
        groups = [("T", [BOSS, TASK, {**TASK, "id": "w1:p7", "sid": "s7", "name": "#G 个人线", "hub": "personal"}])]
        with mock.patch.object(snapshot, "snapshot", return_value=snapshot.snapshot(groups=groups)):
            got = mention.mentions_for("w1:p1")
            self.assertFalse(mention.mentions_for("w1:p3")["enabled"])
        self.assertEqual([t["name"] for t in got["tasks"]], ["#3 修登录"])
        self.assertTrue(got["boss"])
        self.assertIn("w1:p7", got["live"])


class WebTest(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(web.bots_snapshot.sessions, "sessions", return_value=[("T", [DESK, TASK])]))
        self.enterContext(mock.patch.object(web.bots_snapshot.sessions, "_enrich"))
        self.enterContext(mock.patch.object(web.plugins, "ask", side_effect=lambda hook, *a, **k: k.get("default")))
        self.rename = self.enterContext(mock.patch.object(launch, "rename"))
        self.meta = self.enterContext(mock.patch.object(web.session_meta, "update"))

    def post(self, view, **data):
        got = view(Request(path="/", data=data))
        return got.status, json.loads(got.body)

    def test_old_address_goes_to_sessions(self):
        got = web.page(Request(path="/bots"))
        self.assertEqual((got.status, dict(got.headers)["Location"]), (302, "/s"))

    def test_renaming_a_running_bot_renames_its_window(self):
        pid = store.guess("部署台")["id"]
        self.assertEqual(self.post(web.save, id=pid, was="部署台", name="发版台")[0], 200)
        self.rename.assert_called_once_with("w1:p2", "部署台", "发版台", "work")

    def test_rename_with_new_group_lands_on_the_new_side(self):
        """会话自己记的归属早已是新的那边：改名会先写回原归属，最后仍要落到新分组。"""
        pid = store.guess("部署台")["id"]
        with mock.patch.object(web, "_pane", return_value={"id": "w1:p2", "name": "部署台", "hub": "personal"}):
            self.assertEqual(self.post(web.save, id=pid, was="部署台", name="发版台", group="personal")[0], 200)
        self.meta.assert_called_once_with("w1:p2", group="personal")

    def test_window_refused_puts_the_profile_back(self):
        pid = store.guess("部署台")["id"]
        self.rename.side_effect = launch.Refused("没能改名", 502)
        self.assertEqual(self.post(web.save, id=pid, was="部署台", name="发版台")[0], 502)
        self.assertEqual(store.list_profiles(), [])
        store.save_profile({"id": pid, "was": "部署台", "name": "部署台", "role": "发版"})
        self.post(web.save, id=pid, was="部署台", name="发版台", role="别的", group="personal")
        self.rename.assert_called_with("w1:p2", "部署台", "发版台", "work")  # 连分组一起换的，退回时归属也得是原来的
        self.meta.assert_not_called()
        self.assertEqual([(b["name"], b["role"]) for b in store.list_profiles()], [("部署台", "发版")])

    def test_names_others_rely_on_cannot_change(self):
        made = store.save_profile({"name": "工作总管"})
        code, body = self.post(web.save, id=made["id"], name="别的")
        self.assertEqual(code, 409)
        self.assertIn("不能改名", body["error"])

    def test_moving_to_the_other_side_moves_the_session_too(self):
        pid = store.guess("部署台")["id"]
        self.assertEqual(self.post(web.arrange, op="move", id=pid, name="部署台", group="personal")[0], 200)
        self.meta.assert_called_once_with("w1:p2", group="personal")

    def test_bad_input_is_told(self):
        self.assertEqual(self.post(web.save, name="#坏")[0], 400)
        self.assertEqual(self.post(web.arrange, op="没有")[0], 400)
        self.assertEqual(self.post(web.delete, id="没有")[0], 400)
        self.assertEqual(web.arrange(Request(path="/", data=[])).status, 400)
        self.assertEqual(self.post(web.delete, id=store.guess("部署台")["id"], name="部署台")[0], 200)


if __name__ == "__main__":
    unittest.main()
