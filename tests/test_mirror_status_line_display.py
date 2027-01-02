"""状态行展示口径：Claude 四 cell、Codex 三 cell（彻底不渲染 5h）、标签唯一、Python/JS 同 cell。

runtime 只来自 status_line 入口返回的 display 元数据，只供显示（决定 Codex 隐藏 5h），不改绑定/数值/缓存。
手机圆环真实渲染不在本文件重测：只用 git 原件片段对比确认 ring 段一字未动。
"""
import json
import shutil
import subprocess
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from tests.test_mirror_status_line import FakeHerdr, LOCK, pane, CLAUDE, CODEX, UNKNOWN

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_approve as ap  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as sl  # noqa: E402
import tower_app.features.web.chat.mirror_ui_ring as ring  # noqa: E402


def claude_st():
    return {"model": "Opus 5.5", "effort": None, "five": {"pct": 13, "kind": "used"},
            "seven": {"pct": 75, "kind": "used"}, "source": "terminal", "runtime": "claude"}


def opencode_st(credits="unset", model="workbuddy-ai/deepseek-v4.1-flash"):
    st = {"model": model, "effort": None, "five": None, "seven": None,
          "source": "unknown", "runtime": "opencode"}
    if credits != "unset":
        st["credits"] = credits
    return st


def pi_st(credits="unset"):
    st = {"model": "DeepSeek-V4.1-Flash", "effort": "medium", "five": None, "seven": None,
          "source": "record", "runtime": "pi"}
    if credits != "unset":
        st["credits"] = credits
    return st


def codex_st(five=None):
    return {"model": "GPT-6.1-Sol", "effort": "medium", "five": five,
            "seven": {"pct": 24, "kind": "used"}, "source": "terminal", "runtime": "codex"}


class Cells(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self._k, self._in_k, self._in_b = [], None, False, False

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class") or ""
        if "mb-cell" in cls:
            self.out.append(["", ""])
        self._in_k = "mb-k" in cls
        self._in_b = tag == "b" and bool(self.out)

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


def js_cells(st):
    """真实 RING_JS 里 function modelbar 的闭包执行结果；不跑 mounts，不碰原 circle。"""
    script = ("const hooks=[],mounts=[];const b={innerHTML:'',dataset:{}};"
              "const document={addEventListener(){}};"
              "function $(i){return i==='modelbar'?b:null}" + ring.RING_JS +
              f";modelbar(JSON.parse({json.dumps(json.dumps(st))}));"
              "process.stdout.write(b.innerHTML)")
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return cells(r.stdout)


class TestCells(unittest.TestCase):
    def test_claude_four(self):
        self.assertEqual(cells(sl.render(claude_st())),
                         [("模型", "Opus 5.5"), ("思考", "未知"), ("5h", "已用13%"), ("周", "已用75%")])

    def test_codex_three_any_five(self):
        for five in ({"pct": 13, "kind": "used"}, None):
            got = cells(sl.render(codex_st(five)))
            self.assertEqual(got, [("模型", "GPT-6.1-Sol"), ("思考", "medium"), ("周", "已用24%")])
            self.assertNotIn("5h", [k for k, _ in got])

    def test_codex_unknown_screen_three(self):
        st = dict(UNKNOWN, source="terminal", runtime="codex")
        got = cells(sl.render(st))
        self.assertEqual([k for k, _ in got], ["模型", "思考", "周"])
        self.assertEqual([v for _, v in got], ["未知"] * 3)
        self.assertNotIn("5h", sl.render(st))

    def test_opencode_three_with_credits(self):
        st = opencode_st({"remaining": 7025.61, "total": 9086, "pct": 77.3, "stale": False})
        self.assertEqual(cells(sl.render(st)),
                         [("模型", "workbuddy-ai/deepseek-v4.1-flash"), ("思考", "未知"), ("积分", "剩余 7025.61/9086")])
        self.assertNotIn("5h", sl.render(st))
        self.assertNotIn("周", sl.render(st))

    def test_opencode_credits_stale_and_missing(self):
        st = opencode_st({"remaining": 10, "total": 20, "pct": 50.0, "stale": True})
        self.assertEqual(cells(sl.render(st))[-1], ("积分", "剩余 10/20"))
        for bad in ("unset", None, {}, {"remaining": None, "total": 1}, {"remaining": 1, "total": 0},
                    {"remaining": "1", "total": 2}, {"remaining": True, "total": 2}):
            with self.subTest(credits=bad):
                got = cells(sl.render(opencode_st(bad)))
                self.assertEqual([k for k, _ in got], ["模型", "思考", "积分"])
                self.assertEqual(got[-1], ("积分", "未知"))

    def test_pi_three_cells_with_credits(self):
        st = pi_st({"remaining": 1427.69, "total": 2000, "read_at": None})
        self.assertEqual(cells(sl.render(st)),
                         [("模型", "DeepSeek-V4.1-Flash"), ("思考", "medium"), ("积分", "剩余 1427.69/2000")])
        self.assertNotIn("5h", sl.render(st))
        self.assertNotIn("周", sl.render(st))
        self.assertEqual(cells(sl.render(pi_st()))[-1], ("积分", "未知"))

    def test_unknown_values_are_bare(self):
        for rt, order in ((None, ["模型", "思考", "5h", "周"]), ("codex", ["模型", "思考", "周"])):
            got = cells(sl.render(dict(UNKNOWN, runtime=rt)))
            self.assertEqual([k for k, _ in got], order)
            self.assertEqual([v for _, v in got], ["未知"] * len(order))
            self.assertEqual(sorted(k for k, _ in got), sorted(set(k for k, _ in got)))
            self.assertNotIn("档位", [k for k, _ in got])     # 档位标签已统一为「思考」

    def test_escape_and_bad_pct(self):
        st = dict(codex_st({"pct": "13", "kind": "used"}), model="<img src=x onerror=1>")
        h = sl.render(st)
        self.assertIn("&lt;img", h)
        self.assertNotIn("<img", h)
        self.assertEqual(cells(h)[-1], ("周", "已用24%"))


@unittest.skipUnless(shutil.which("node"), "需要 node 执行 JS")
class TestJsParity(unittest.TestCase):
    def test_python_js_same_cells(self):
        cases = [claude_st(), codex_st(), codex_st({"pct": 13, "kind": "used"}),
                 dict(UNKNOWN, source="terminal", runtime="codex"), dict(UNKNOWN, runtime="claude"),
                 opencode_st({"remaining": 7025.61, "total": 9086, "pct": 77.3, "stale": False}),
                 opencode_st({"remaining": 7025.610000369999, "total": 9086.0000001}),
                 opencode_st({"remaining": 1234567.891, "total": 9876543.21}),
                 opencode_st({"remaining": 0.000123456789, "total": 1}),
                 opencode_st({"remaining": 1e-120, "total": 1}),
                 opencode_st({"remaining": 1e-10, "total": 1}),
                 opencode_st({"remaining": 0.0, "total": 100}),
                 opencode_st({"remaining": 123.456789, "total": 999.999999}),
                 opencode_st({"remaining": 10, "total": 20, "pct": 50.0, "stale": True}),
                 opencode_st("unset"),
                 pi_st({"remaining": 1427.69, "total": 2000, "read_at": None}), pi_st()]
        for st in cases:
            self.assertEqual(cells(sl.render(st)), js_cells(st), st)


class TestRuntimeEntry(unittest.TestCase):
    def live(self, runtime, screen):
        meta = pane(runtime=runtime)
        fake = FakeHerdr(meta, screen)
        with mock.patch.object(ap.subprocess, "run", fake), mock.patch.object(ap, "_screen_cache", ap.OrderedDict()), \
                mock.patch.object(sl.mirror_draft, "pane_lock", lambda pid: LOCK):
            return sl.status_line(meta)

    def test_codex_hides_five(self):
        got = self.live("codex", CODEX)
        self.assertEqual(got["runtime"], "codex")
        self.assertEqual([k for k, _ in cells(sl.render(got))], ["模型", "思考", "周"])

    def test_claude_four(self):
        got = self.live("claude", CLAUDE.replace("[Sonnet 5.5]", "[Opus 5.5]"))
        self.assertEqual(got["runtime"], "claude")
        self.assertEqual([k for k, _ in cells(sl.render(got))], ["模型", "思考", "5h", "周"])

    def test_seen_runtime_survives_unknown_screen(self):
        got = self.live("codex", "什么都没有\n")
        self.assertEqual(got["runtime"], "codex")     # 未知 source 也保留已知 runtime 决定隐藏 5h
        self.assertIsNot(got, UNKNOWN)
        self.assertEqual(sl._parser("codex")(CODEX.splitlines())["source"], "terminal")


class TestRingQuotaRow(unittest.TestCase):
    """圆环只许动额度行：没有 five/seven 键（agy 没采到额度时）就不再编一行空的 7d。"""

    def test_context_and_model_rows_untouched(self):
        seg = ring.RING_JS[ring.RING_JS.index("function ring(d)"):ring.RING_JS.index("hooks.push")]
        self.assertIn('md(d)+gt(d)+st(d)', seg)  # 模型 / 思考行照旧走各自小件
        self.assertIn('plain("◐ 上下文","—"):row("◐","上下文"', seg)
        self.assertIn('r.setAttribute("aria-label"', seg)

    def test_quota_row_only_draws_keys_present(self):
        seg = ring.RING_JS[ring.RING_JS.index("function ring(d)"):ring.RING_JS.index("hooks.push")]
        self.assertIn('"balance" in d?balance(d.balance):', seg)  # claude 余额行照旧
        self.assertIn('("five" in d||"seven" in d)?', seg)        # 两个键都没有就整行不画
        self.assertIn('"seven" in d?row("","7d"', seg)

    def test_card_without_quota_keys_has_no_quota_rows(self):
        script = ('var hooks=[],mounts=[],document={addEventListener(){}},el={classList:{contains:()=>false},'
                  'setAttribute(){}};function $(id){return el};' + ring.RING_JS
                  + ';ring({pct:31,used:310000,win:1000000,model:"Gemini 4 Neon",effort:"medium"});'
                  'console.log(JSON.stringify(el.innerHTML))')
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        html = json.loads(out.stdout)
        self.assertIn("上下文", html)
        self.assertNotIn("7d", html)
        self.assertNotIn("5h", html)


if __name__ == "__main__":
    unittest.main()
