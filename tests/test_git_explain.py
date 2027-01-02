"""人话版改动解读（GET /git-explain）前后端单测：diff 收集、缓存、JSON 容错、安全校验、前端卡片、跨范围不串数据与一键追问。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "central-hub" / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from tower_plugins.git_changes import explain, mirror_ui_git_explain


class GitExplainBackendTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.log_path = self.repo / "git-explain.log"
        self.env = mock.patch.dict(os.environ, {"TOWER_GIT_EXPLAIN_LOG": str(self.log_path)})
        self.env.start()
        self.addCleanup(self.env.stop)
        with explain._CACHE_LOCK:
            explain._CACHE.clear()

    def test_parse_result_handles_json_fences_and_fallback(self):
        raw = '```json\n{"summary":"计费规则更新，未越界","changes":[{"title":"超重附加费","before":"仅按实重","after":"实重或体积重任一超标"}],"risks":[{"level":"warn","title":"老单重算","detail":"历史单据可能触发补收"}]}\n```'
        got = explain.parse_result(raw)
        self.assertEqual(got["summary"], "计费规则更新，未越界")
        self.assertEqual(len(got["changes"]), 1)
        self.assertEqual(got["changes"][0]["title"], "超重附加费")
        self.assertEqual(got["risks"][0]["level"], "warn")

        # 非 JSON 纯文本优雅降级不抛异常
        fb = explain.parse_result("本次主要整理了测试代码，无业务风险。")
        self.assertIn("整理了测试代码", fb["summary"])
        self.assertEqual(fb["changes"], [])

    def test_validation_rejects_missing_pane_and_bad_sha(self):
        code, res = explain.explain("")
        self.assertEqual(code, 400)
        self.assertFalse(res["ok"])

        code2, res2 = explain.explain("w1:p1", sha="not-a-sha;rm")
        self.assertEqual(code2, 400)
        self.assertIn("提交号", res2["error"])

    def test_empty_diff_returns_without_calling_model(self):
        with mock.patch.object(explain.gitchg_api, "worktree", return_value={"selected": str(self.repo)}), \
             mock.patch.object(explain, "_collect_diff", return_value=("", False)), \
             mock.patch.object(explain, "_call_model") as call:
            code, res = explain.explain("w1:p1")
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertTrue(res["empty"])
        call.assert_not_called()

    def test_cache_reuses_same_diff_and_force_bypasses_and_log_redacts_code(self):
        fake_res = ({"summary": "改了运费回填", "changes": [{"title": "空费率回填", "before": "留空", "after": "按默认回填"}], "risks": []}, "fast-model")
        secret_diff = "diff --git a/rule.py b/rule.py\n+SECRET_DIFF_LINE_NEVER_IN_LOG = 1"
        with mock.patch.object(explain.gitchg_api, "worktree", return_value={"selected": str(self.repo)}), \
             mock.patch.object(explain, "_collect_diff", return_value=(secret_diff, False)), \
             mock.patch.object(explain, "_call_model", return_value=fake_res) as call:
            c1, r1 = explain.explain("w1:p1")
            c2, r2 = explain.explain("w1:p1")
            c3, r3 = explain.explain("w1:p1", force=True)
        self.assertEqual((c1, r1["cached"]), (200, False))
        self.assertEqual((c2, r2["cached"]), (200, True))
        self.assertEqual((c3, r3["cached"]), (200, False))
        self.assertEqual(call.call_count, 2)
        log_txt = self.log_path.read_text(encoding="utf-8")
        self.assertIn("cache_hit", log_txt)
        self.assertNotIn("SECRET_DIFF_LINE_NEVER_IN_LOG", log_txt)

    @unittest.skipUnless(shutil.which("node"), "需要 node")
    def test_ui_js_renders_card_and_triggers_follow_up_quote(self):
        driver = """
const assert = require('assert');
let quoted = null, repainted = 0;
global.P = 'w1:p1';
global.TG = { wtv: '' };
global.esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
global.$ = () => null;
global.tgPaint = () => { repainted++; };
global.tgWorkRender = () => { repainted++; };
global.pdOpen = (o) => { quoted = o.quote; o.onOk('请保留老单原规则'); };
let added = null;
global.pdAddQuote = (q, v) => { added = [q, v]; };
const listeners = [];
global.document = { body: { dataset: { csrf: 'tok' } }, addEventListener: (ev, fn) => listeners.push([ev, fn]) };
let calls = [];
global.fetch = async (u) => {
  calls.push(u);
  assert.ok(u.startsWith('/git-explain?pane=w1%3Ap1'), 'should call GET /git-explain with pane query');
  const isCommit = u.includes('sha=abc1234');
  return {
    json: async () => ({
      ok: true, empty: false, cached: false,
      summary: isCommit ? '单次提交解读结果' : '改了计费规则，未越界',
      changes: [{ title: isCommit ? '提交改动' : '超重费', before: '仅按实重', after: '实重或体积重' }],
      risks: [{ level: 'warn', title: '老单重算', detail: '老单可能补收' }]
    })
  };
};
eval(process.env.EXP_JS);
tgExpFetch('', false);
setTimeout(() => {
  const html = tgExpCardHtml('');
  assert.ok(html.includes('改了计费规则，未越界'), 'summary should render');
  assert.ok(html.includes('超重费') && html.includes('老单重算'), 'changes and risks should render');
  assert.ok(html.includes('data-tgask='), 'items should be clickable for follow-up');
  tgExpAsk('关于隐患「老单重算」：老单可能补收', null);
  assert.deepStrictEqual(added, ['关于隐患「老单重算」：老单可能补收', '请保留老单原规则']);
  // 切到提交 sha 解读：绝不能复用工作区旧数据，必须发新请求并渲染新内容
  tgExpFetch('abc1234', false);
  setTimeout(() => {
    assert.strictEqual(calls.length, 2, 'switching scope must trigger fresh request');
    const cHtml = tgExpCardHtml('abc1234');
    assert.ok(cHtml.includes('单次提交解读结果') && !cHtml.includes('改了计费规则'), 'commit explain must not show stale worktree data');
    console.log('EXP_UI_OK');
    process.exit(0);
  }, 20);
}, 20);
"""
        env = dict(os.environ, EXP_JS=mirror_ui_git_explain.EXPLAIN_JS)
        res = subprocess.run(["node", "-e", driver], capture_output=True, text=True, env=env, timeout=15)
        self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
        self.assertIn("EXP_UI_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
