"""AskUserQuestion 多选题 / 多题：解析（夹具是 claude 2.1.302 在 tmux 探针里实测的屏幕）、答案白名单、按键序列、/choose 的 POST。herdr 一律 mock。"""
import json
import unittest
from unittest import mock

from tests import test_mirror_remote as R
import tower_app.features.web.core.mirror_approve as ap
import tower_app.features.web.chat.mirror_askq as askq
import tower_app.features.web.chat.mirror_askq_send as snd

BAR = "─" * 40
MULTI = f"""{BAR}
←  ☐ Top  ✔ Submit  →
Pick toppings?
❯ 1. [ ] Cheese
         Melted mozzarella layer
  2. [ ] Ham
         Sliced cured pork
  3. [ ] Olive
         Sliced black or green olives
  4. [ ] Egg
         Hard-boiled egg slices
  5. [ ] Type something
     Submit
{BAR}
  6. Chat about this
Enter to select · ↑/↓ to navigate · Esc to cancel
"""
MULTI_ON = MULTI.replace("[ ] Ham", "[✔] Ham")
TWO_Q1 = f"""{BAR}
←  ☐ Size  ☐ Extras  ✔ Submit  →
Size?
❯ 1. Small
     Single-serving size
  2. Large
     Family-sized portion
  3. Type something.
{BAR}
  4. Chat about this
Enter to select · Tab/Arrow keys to navigate · Esc to cancel
"""
TWO_Q2 = f"""{BAR}
←  ☒ Size  ☐ Extras  ✔ Submit  →
Extras?
❯ 1. [ ] Salt
         Sprinkle of table salt
  2. [ ] Pepper
         Ground black pepper
  3. [ ] Chili
         Chili flakes for heat
  4. [ ] Type something
     Submit
{BAR}
  5. Chat about this
Enter to select · Tab/Arrow keys to navigate · Esc to cancel
"""
REVIEW = f"""{BAR}
←  ☒ Top  ✔ Submit  →
Review your answers
 ● Pick toppings?
   → Egg, Cheese
Ready to submit your answers?
❯ 1. Submit answers
  2. Cancel
"""
OPTS = lambda *ls: [{"label": x, "description": "d" + x} for x in ls]
Q_TOP = {"question": "Pick toppings?", "header": "Top", "multiSelect": True, "options": OPTS("Cheese", "Ham", "Olive", "Egg")}
Q_SIZE = {"question": "Size?", "header": "Size", "multiSelect": False, "options": OPTS("Small", "Large")}
Q_EXTRA = {"question": "Extras?", "header": "Extras", "multiSelect": True, "options": OPTS("Salt", "Pepper", "Chili")}
PANE = {"id": "w1:p1", "name": "甲", "status": "等确认", "color": "#e5484d", "agent": "claude"}
AGY = {**PANE, "agent": "agy"}  # 固定按键序列现在只给 agy / OpenCode 用；Claude 边看屏幕边按，见 test_mirror_askq_free


class TestParse(unittest.TestCase):
    def test_screen_multi(self):
        c = ap.parse_prompt(MULTI)
        self.assertTrue(c["multi"])
        self.assertEqual([(o["n"], o["t"], o["on"]) for o in c["opts"][:4]], [(1, "Cheese", False), (2, "Ham", False), (3, "Olive", False), (4, "Egg", False)])
        self.assertTrue(c["opts"][4]["type"])
        self.assertTrue(ap.parse_prompt(MULTI_ON)["opts"][1]["on"])
        self.assertNotIn("multi", ap.parse_prompt(TWO_Q1))

    def test_build_screen_only_drops_extras(self):
        c = ap._build({}, MULTI)
        self.assertEqual([o["t"] for o in c["opts"]], ["Cheese", "Ham", "Olive", "Egg"])
        self.assertTrue(c["multi"])

    def test_transcript_multi_card(self):
        c = askq.card([Q_TOP], MULTI, ap.parse_prompt(MULTI))
        self.assertEqual((c["q"], c["multi"], [o["t"] for o in c["opts"]]), ("Pick toppings?", True, ["Cheese", "Ham", "Olive", "Egg"]))
        self.assertNotIn("qs", c)

    def test_transcript_two_questions_cur(self):
        qs = [Q_SIZE, Q_EXTRA]
        c = askq.card(qs, TWO_Q1, ap.parse_prompt(TWO_Q1))
        self.assertEqual((c["cur"], [x["multi"] for x in c["qs"]], c["multi"] if "multi" in c else None), (0, [False, True], None))
        c = askq.card(qs, TWO_Q2, ap.parse_prompt(TWO_Q2))
        self.assertEqual((c["cur"], c["multi"], c["q"]), (1, True, "Extras?"))

    def test_review_page_not_covered_by_stale_question(self):
        self.assertIsNone(askq.card([Q_TOP], REVIEW, ap.parse_prompt(REVIEW)))


class TestKeys(unittest.TestCase):
    def test_sequences(self):
        self.assertEqual(snd.keys([True], [[3, 1]]), ["1", "3", "Right", "1"])
        self.assertEqual(snd.keys([False, True], [[2], [1, 3]]), ["2", "1", "3", "Right", "1"])
        self.assertEqual(snd.keys([True, False], [[2], [1]]), ["2", "Right", "1", "1"])
        self.assertEqual(snd.keys([False], [[2]]), ["2"])  # 单题单选数字键直接提交，没有确认页


class TestValidate(unittest.TestCase):
    S4 = [{"multi": True, "opts": [0] * 4}]

    def test_ok(self):
        self.assertEqual(snd.validate({"multi": [1, 3]}, self.S4), [[1, 3]])
        two = [{"multi": False, "opts": [0] * 2}, {"multi": True, "opts": [0] * 3}]
        self.assertEqual(snd.validate({"answers": [[2], [1, 3]]}, two), [[2], [1, 3]])

    def test_rejects(self):
        for body in ({"multi": []}, {"multi": [5]}, {"multi": [0]}, {"multi": [1, 1]}, {"multi": [True]}, {"multi": ["1"]}, {"multi": [1, 2, 3, 4, 5]},
                     {"multi": 1}, {"answers": [[1], [1]]}, {"multi": [1], "answers": [[1]]}, {}, []):
            self.assertIsNone(snd.validate(body, self.S4), body)
        two = [{"multi": False, "opts": [0] * 2}, {"multi": True, "opts": [0] * 3}]
        for body in ({"answers": [[1, 2], [1]]}, {"answers": [[1]]}, {"answers": [[1], [4]]}, {"multi": [1]}):
            self.assertIsNone(snd.validate(body, two), body)
        self.assertIsNone(snd.validate({"multi": [1]}, [{"multi": False, "opts": [0] * 2}]))  # 单题单选走 {"n"}
        self.assertIsNone(snd.validate({"answers": [[1]] * 5}, [{"multi": True, "opts": [0] * 2}] * 5))  # 题数上限
        self.assertIsNone(snd.validate({"multi": [1]}, [{"multi": True, "opts": [0] * 9}]))  # 选项数上限


class TestSubmit(unittest.TestCase):
    def setUp(self):
        self.run = mock.Mock(return_value=mock.Mock(returncode=0))
        self.sent = lambda: [c[0][0][4] for c in self.run.call_args_list]
        for p in (mock.patch.object(snd.subprocess, "run", self.run), mock.patch.object(snd.time, "sleep"), mock.patch.object(ap.askq, "pending", return_value=None)):
            p.start()
            self.addCleanup(p.stop)

    def go(self, screen, body, qs=None):
        with mock.patch.object(ap, "read_screen", return_value=screen), mock.patch.object(ap.askq, "pending", return_value=("t1", qs) if qs else None):
            return snd.submit(AGY, body)

    def test_screen_only_multi(self):
        self.assertEqual(self.go(MULTI, {"multi": [4, 1]}), (202, "已提交"))
        self.assertEqual(self.sent(), ["1", "4", "Right", "1"])

    def test_two_questions_from_transcript(self):
        self.assertEqual(self.go(TWO_Q1, {"answers": [[2], [1, 3]]}, [Q_SIZE, Q_EXTRA]), (202, "已提交"))
        self.assertEqual(self.sent(), ["2", "1", "3", "Right", "1"])

    def test_screen_changed_409(self):
        for screen, qs in ((TWO_Q2, [Q_SIZE, Q_EXTRA]), (MULTI_ON, None), (REVIEW, [Q_TOP]), ("别的屏幕\n", None), (None, None)):
            self.assertEqual(self.go(screen, {"multi": [1]} if len(qs or [1]) == 1 else {"answers": [[1], [1]]}, qs)[0], 409, screen)
        self.assertEqual(self.go(MULTI, {"multi": [1], "q": "Another question?"})[0], 409)  # 页面上的题和屏幕对不上
        self.run.assert_not_called()

    def test_q_matches(self):
        self.assertEqual(self.go(MULTI, {"multi": [1], "q": "Pick toppings?"}), (202, "已提交"))

    def test_bad_answers_400_and_no_keys(self):
        for body in ({"multi": [9]}, {"multi": [1, 1]}, {"multi": []}):
            self.assertEqual(self.go(MULTI, body)[0], 400)
        self.assertEqual(snd.submit(AGY, {"n": 1})[0], 400)
        self.run.assert_not_called()

    def test_not_blocked_and_herdr_failure(self):
        self.assertEqual(snd.submit({**AGY, "status": "在跑"}, {"multi": [1]})[0], 409)
        self.run.return_value = mock.Mock(returncode=1)
        self.assertEqual(self.go(MULTI, {"multi": [1]}), (502, "发送失败"))
        self.assertEqual(len(self.sent()), 1)  # 第一个键失败就停

    def test_choose_refuses_multi(self):
        with mock.patch.object(ap, "read_screen", return_value=MULTI):
            self.assertEqual(ap.choose(PANE, 1)[0], 409)
        self.run.assert_not_called()


class TestPost(R.TestPost):
    def setUp(self):
        super().setUp()
        self.run = mock.Mock(return_value=mock.Mock(returncode=0))
        for p in (mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [AGY])]), mock.patch.object(ap, "read_screen", return_value=MULTI),
                  mock.patch.object(ap.askq, "pending", return_value=None), mock.patch.object(snd.subprocess, "run", self.run), mock.patch.object(snd.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)
        self.c = "/s/w1%3Ap1/choose"

    def test_multi_ok(self):
        self.assertEqual(self.post(self.c, '{"multi": [1, 3]}'), (202, "已提交"))
        self.assertEqual([x[0][0][4] for x in self.run.call_args_list], ["1", "3", "Right", "1"])

    def test_rejections(self):
        self.assertEqual(self.post(self.c, '{"multi": [1]}', token="bad")[0], 403)
        self.assertEqual(self.post(self.c, '{"multi": [1]}', origin="http://evil.com")[0], 403)
        for body in ('{"multi": [1], "n": 1}', '{"multi": [1], "x": 1}', '{"multi"', '{"answers": [[1]], "multi": [1]}', json.dumps({"multi": [1] * 400})):
            self.assertEqual(self.post(self.c, body)[0], 400, body)
        for body in ('{"multi": [9]}', '{"multi": "1"}', '{"multi": [-1]}', '{"answers": [[1], [2]]}', '{"multi": [1, 1]}'):
            self.assertEqual(self.post(self.c, body)[0], 400, body)
        self.assertEqual(self.post("/s/w9%3Ap9/choose", '{"multi": [1]}')[0], 404)
        self.run.assert_not_called()
