"""状态行边界回归：真实 sessions 结构、元数据短超时、失效与 JS 展示合同。"""
import json
import shutil
import subprocess
import unittest
from unittest import mock

from tests.test_mirror_status_line import ap, sl, pane, FakeHerdr, CLAUDE, UNKNOWN

U = dict(UNKNOWN, runtime="claude")   # 展示元数据带已知同会话 runtime；source 仍 unknown、核心字段仍全 None
from tower_app.features.web.chat.mirror_ui_ring import RING_JS


class BindingBoundaryTest(unittest.TestCase):
    def setUp(self):
        self.cache = ap.OrderedDict()
        self.enterContext(mock.patch.object(ap, "_screen_cache", self.cache))

    def test_flat_sessions_binding_and_short_metadata_timeout(self):
        meta = pane()
        expected = dict(id="w1:p1", sid="s1", agent="claude", terminal_id="t1", scroll=meta["scroll"])
        fake = FakeHerdr(meta, CLAUDE)
        calls = []
        def run(argv, **kw):
            calls.append((argv, kw))
            return fake(argv, **kw)
        with mock.patch.object(sl.subprocess, "run", run):
            self.assertEqual(sl.status_line(expected)["model"], "Sonnet 5.5")
        self.assertEqual([c[0][1:3] for c in calls], [["pane", "get"], ["pane", "read"], ["pane", "get"]])
        self.assertTrue(all(kw["timeout"] == 1.5 for _, kw in calls))

    def test_missing_binding_invalidates_existing_plain_and_bound_cache(self):
        self.cache["w1:p1"] = (1, "old")
        self.cache[("w1:p1", ("claude", "s1", "t1"))] = (1, "old")
        self.cache["another"] = (1, "keep")
        got = sl.status_line({"id": "w1:p1", "agent": "claude"})
        self.assertEqual(got, U)
        self.assertEqual([got[k] for k in ("model", "effort", "five", "seven", "source")],
                         [None, None, None, None, "unknown"])
        self.assertEqual(list(self.cache), ["another"])

    def test_each_fresh_binding_component_must_match(self):
        for changed in (pane(pid="other"), pane(runtime="codex"), pane(sid="other"), pane(term="other")):
            for seq in ([changed], [pane(), changed]):
                with self.subTest(seq=seq), mock.patch.object(sl.subprocess, "run", FakeHerdr(pane(), CLAUDE, seq)):
                    self.assertEqual(sl.status_line(pane()), U)

    def test_metadata_timeout_and_nonzero_fail_closed(self):
        for effect in (subprocess.TimeoutExpired("herdr", 1.5), OSError("offline")):
            with mock.patch.object(sl.subprocess, "run", side_effect=effect):
                self.assertEqual(sl.status_line(pane()), U)
        with mock.patch.object(sl.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "error")):
            self.assertEqual(sl.status_line(pane()), U)

    def test_footer_prefix_and_trailing_body_are_not_controls(self):
        lines = CLAUDE.splitlines()
        for bad in (["> " + x for x in lines], ["```", *lines, "```"], [*lines, "正文"],
                    [*lines[:-1], lines[-1] + " 这是正文"]):
            self.assertIsNone(sl._parser("claude")(bad))

    def test_captured_terminal_footer_controls(self):
        claude = ["  [Sonnet 5.5] │ Tower git:(main*) +3994 -24 │  │ out: 990.8 tok/s │ ⏱️  1h 36m",
                  "  ◐  ██████████ 10% │ ⚡ ██████████ 5% (3h 23m) | 7d: 75% (1d 16h)",
                  "  ⏵⏵ bypass permissions on (shift+tab to cycle) · ← 3 agents"]
        got = sl._parser("claude")(claude)
        self.assertEqual(got['model'], 'Sonnet 5.5')
        self.assertIsNone(got['effort'])
        self.assertEqual(got['five'], {'pct': 5, 'kind': 'used'})
        self.assertEqual(got['seven'], {'pct': 75, 'kind': 'used'})
        # 另一真实会话没有显示 5h reset；仍是同一个明确窗口，不能因此丢弃整个 footer。
        claude[0] = claude[0].replace('Sonnet 5.5', 'Opus 5.5')
        claude[1] = "◐ ██ 17% │ ⚡ ██ 13% | 7d: 75% (1d 21h)"
        got = sl._parser("claude")(claude)
        self.assertEqual((got['model'], got['five']['pct'], got['seven']['pct']), ('Opus 5.5', 13, 75))
        codex = ["  GPT-6.1-Sol medium · Tower · main · Context 27% used · weekly 79% left · Main [default]",
                 "  ? for shortcuts                 ⚠ 1 warning · f2 to view"]
        got = sl._parser("codex")(codex)
        self.assertEqual((got['model'], got['effort']), ('GPT-6.1-Sol', 'medium'))
        self.assertIsNone(got['five'])
        self.assertEqual(got['seven'], {'pct': 21, 'kind': 'used'})
        codex[1] = "  ← for agents · ? for shortcuts                 ⚠ 2 warnings · f2 to view"
        self.assertEqual(sl._parser("codex")(codex), got)
        # 只接受已证 agent 前缀，不能将正文或任意前缀当作固定尾部控件。
        self.assertIsNone(sl._parser("codex")([codex[0], "正文 · " + codex[1].strip()]))
        for lines, parser in ((claude, sl._parser("claude")), (codex, sl._parser("codex"))):
            self.assertIsNone(parser([*lines, '正文引用']))
            self.assertIsNone(parser(['> ' + line for line in lines]))
            self.assertIsNone(parser([*lines[:-1], '任意文字']))


class ClaudeControlGrammarTest(unittest.TestCase):
    """真实 whole parse：末控制行固定 grammar（base ├ 可选 shift 括号 ├ 可选 · N shell(s) ├ 可选 · ← N agent(s)），严格末行 fullmatch。"""
    BASE = ["  [Opus 5.5] │ Tower git:(main*) +3994 -24 │  │ out: 990.8 tok/s │ ⏱️  1h 36m",
            "  ◐  ██████████ 18% │ ⚡ ██████████ 18% (3h 23m) | 7d: 77% (1d 16h)"]

    def assert_parsed(self, control):
        got = sl._parser("claude")([*self.BASE, control])
        self.assertIsNotNone(got, control)
        self.assertEqual(got['model'], 'Opus 5.5')
        self.assertIsNone(got['effort'])
        self.assertEqual(got['five'], {'pct': 18, 'kind': 'used'})
        self.assertEqual(got['seven'], {'pct': 77, 'kind': 'used'})

    def test_accepted_control_grammar_combinations(self):
        b = "⏵⏵ bypass permissions on"
        shift = " (shift+tab to cycle)"
        for control in (
            b,
            b + shift,
            b + " · 1 shell",
            b + " · 2 shells",
            b + " · ← 3 agents",
            b + " · ← 1 agent",
            b + shift + " · 1 shell",
            b + shift + " · 2 shells · ← 3 agents",
            b + " · 1 shell · ← 3 agents",
            b + shift + " · 1 shell · ← 1 agent",
            b + shift + " · esc to interrupt",  # 在跑时多出来的提示，下面三条都是真终端抄来的
            b + shift + " · esc to interrupt · ← 3 agents",
            b + " · 1 shell · esc to interrupt · ← 3 agents · ↓ to manage",
        ):
            with self.subTest(control=control):
                self.assert_parsed(control)

    def test_rejected_control_variants(self):
        b = "⏵⏵ bypass permissions on (shift+tab to cycle)"
        for control in (
            b + " · 1 shell · ← 3 agents 任意尾字",
            "> " + b + " · 1 shell",
            b + " · ← 3 agents · 1 shell",
            b + " · 1 shell · 1 shell",
            b + " · ← 3",
            b + " · esc to interrupt · esc to interrupt",
            b + " · esc to cancel",
        ):
            with self.subTest(control=control):
                self.assertIsNone(sl._parser("claude")([*self.BASE, control]))

    def test_control_must_be_final_line(self):
        b = "⏵⏵ bypass permissions on · 1 shell · ← 3 agents"
        self.assertIsNone(sl._parser("claude")([*self.BASE, b, "正文"]))
        self.assertIsNone(sl._parser("claude")([*self.BASE, "```", b]))


@unittest.skipUnless(shutil.which("node"), "需要 Node 验证实际 JS")
class RenderBoundaryTest(unittest.TestCase):
    def js(self, code):
        script = "const hooks=[],mounts=[];const document={addEventListener(){}};" + code
        return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)

    def test_python_and_js_render_identical_four_fields(self):
        snapshots = [UNKNOWN, dict(UNKNOWN, model='<img src=x>', effort='high',
                     five={"pct": 4, "kind": "used"}, seven={"pct": 80, "kind": "remaining"})]
        for value in (float('inf'), -1, 101, '8', True):
            snapshots.append(dict(UNKNOWN, five={"pct": value, "kind": "used"}))
        for st in snapshots:
            # Infinity 由 JS 直接表达，覆盖有限数检查；Python 序列化默认允许该 JS token。
            out = self.js('const bar={innerHTML:""};function $(id){return id==="modelbar"?bar:null};' + RING_JS +
                          'modelbar(' + json.dumps(st) + ');console.log(JSON.stringify(bar.innerHTML));')
            self.assertEqual(out, sl.render(st))
            self.assertEqual(out.count('class="mb-cell"'), 4)
            self.assertNotIn('>终端观测<', out)

    def test_invalid_model_json_preserves_mobile_ring(self):
        out = self.js('''const bar={dataset:{statusLine:"invalid"}},ctx={dataset:{d:JSON.stringify({pct:42,used:42,win:100})},
 hidden:true,classList:{contains(){return false}},setAttribute(){},addEventListener(){}};
 function $(id){return id==="modelbar"?bar:id==="ctxr"?ctx:null};''' + RING_JS +
                     'mounts.forEach(f=>f());console.log(JSON.stringify({hidden:ctx.hidden,html:ctx.innerHTML}));')
        self.assertFalse(out['hidden'])
        self.assertIn('<svg', out['html'])


if __name__ == '__main__':
    unittest.main()
