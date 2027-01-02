"""桌面输入框下方状态行：四字段（模型/档位/5h/周）、未知语义、转义，以及 SAY 模板接线。"""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
from html.parser import HTMLParser

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_chat_view as cv  # noqa: E402
import tower_app.features.web.chat.mirror_ctx as ctx  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as sl  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402


class Cells(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self._k, self._in_k, self._in_b = [], "", False, False

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class") or ""
        if "mb-cell" in cls:
            self.out.append(["", ""])
        self._in_k, self._in_b = "mb-k" in cls, tag == "b" and bool(self.out)

    def handle_endtag(self, tag):
        if self._in_k:
            self.out[-1][0] = self._k.strip()
        self._in_k = self._in_b = False

    def handle_data(self, data):
        if self._in_k:
            self._k = data
        elif self._in_b and self.out:
            self.out[-1][1] += data


def cells(fragment):
    p = Cells()
    p.feed(fragment)
    return [tuple(c) for c in p.out]


class T(unittest.TestCase):
    def test_status_line_normal(self):
        h = sl.render({"model": "Sonnet 5.5", "effort": "high", "five": {"pct": 4, "kind": "used"},
                       "seven": {"pct": 75, "kind": "used"}, "source": "terminal"})
        self.assertEqual(cells(h), [("模型", "Sonnet 5.5"), ("思考", "high"),
                                    ("5h", "已用4%"), ("周", "已用75%")])
        self.assertIn("终端观测", h)
        self.assertNotIn("上次调用", h)

    def test_status_line_missing_parts(self):
        h = sl.render({"model": "GPT-6.1-Sol", "effort": None, "five": None,
                       "seven": {"pct": 80, "kind": "remaining"}, "source": "terminal"})
        self.assertEqual(cells(h), [("模型", "GPT-6.1-Sol"), ("思考", "未知"),
                                    ("5h", "未知"), ("周", "剩余80%")])
        # Codex runtime 恒三项：即使 five 有值也不出 5h
        self.assertEqual(cells(sl.render({"model": "GPT-6.1-Sol", "effort": "medium",
                                          "five": {"pct": 4, "kind": "used"},
                                          "seven": {"pct": 80, "kind": "remaining"},
                                          "source": "terminal", "runtime": "codex"})),
                         [("模型", "GPT-6.1-Sol"), ("思考", "medium"), ("周", "剩余80%")])
        h = sl.render(sl.UNKNOWN)
        self.assertEqual(cells(h), [("模型", "未知"), ("思考", "未知"), ("5h", "未知"), ("周", "未知")])
        self.assertEqual(h.count("未知"), 4)
        self.assertNotIn("上下文", h)

    def test_status_line_escapes(self):
        h = sl.render({"model": "<b>x</b>", "effort": "<i>y</i>", "five": None, "seven": None, "source": "terminal"})
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", h)
        self.assertIn("&lt;i&gt;y&lt;/i&gt;", h)
        self.assertNotIn("<b>x</b>", h)

    def test_ctx_card_has_model_at(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "t.jsonl")
            o = {"type": "assistant", "effort": "high", "timestamp": "2026-10-28T23:49:00Z",
                 "message": {"model": "claude-sonnet-5-5",
                             "usage": {"input_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}}
            Path(f).write_text(json.dumps(o) + "\n")
            with mock.patch.dict(os.environ, {"TOWER_USAGE_CACHE": os.path.join(d, "none.json")}):
                c = ctx.card({"agent": "claude", "name": "#1 x"}, f)
                first = c["model_at"]
                Path(f).write_text(json.dumps(o) + "\n" + json.dumps({"type": "user", "message": {"content": "later"}}) + "\n")
                c2 = ctx.card({"agent": "claude", "name": "#1 x"}, f)
        self.assertEqual((c["model"], c["effort"]), ("Sonnet 5.5", "high"))
        self.assertAlmostEqual(first, 1793231340.0, delta=1)
        self.assertEqual(first, c2["model_at"])

    def test_codex_turn_timestamp_not_file_mtime(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "r.jsonl")
            lines = [{"type": "turn_context", "timestamp": "2026-10-28T23:50:00Z", "payload": {"model": "gpt-6.1-sol", "effort": "medium"}},
                     {"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"total_tokens": 20}, "model_context_window": 272000}, "rate_limits": {}}}]
            Path(f).write_text("\n".join(json.dumps(x) for x in lines) + "\n")
            _t, _i, _l, ts = ctx._codex_latest(f)
        self.assertAlmostEqual(ts, 1793231400.0, delta=1)

    def test_chat_page_has_no_line_cost_bar(self):  # 输入框下方不再显示启动时长/金额
        self.assertNotIn("lcbar", ui.SAY)
        self.assertNotIn("__LINECOST__", ui.SAY)
        self.assertNotIn("lcbar", ui.CSS)
        self.assertNotIn("mbrow", ui.SAY)

    def test_say_has_modelbar_and_mobile_hides(self):
        self.assertIn('id="modelbar"', ui.SAY)
        self.assertIn("__MODEL__", ui.SAY)
        self.assertIn("__MODEL_DATA__", ui.SAY)
        self.assertIn("__MODEL_AGENT__", ui.SAY)
        self.assertIn(".modelbar{display:none}", ui.CSS)
        self.assertIn(".modelbar{display:flex;align-items:center;gap:14px;margin:6px " + ui.COL, ui.CSS)
        self.assertIn("function modelbar(d)", ui.JS)


if __name__ == "__main__":
    unittest.main()
