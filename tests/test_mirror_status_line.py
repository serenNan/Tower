"""mirror_status_line 单测：只认同 pane 当前终端 footer 的四字段快照，herdr 全 mock。

footer 样例来自本变更合同（数字动态解析），覆盖 Claude/Codex 精确 footer、上下文百分比不当额度、
正文/围栏引用不认、provider 隔离、绑定 fresh 前后核验、滚动离底、超时、非零退出、短缓存与失效。
"""
import json
import subprocess
import threading  # noqa: F401
import sys
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.core.mirror_approve as ap  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as sl  # noqa: E402

CLAUDE = """● 正在跑测试

[Sonnet 5.5] │ Tower git:(main*) +3977 -5 │ 一些说明 │ ⏱️ 1h 34m
◐ ██████████ 9% │ ⚡ ██████████ 4% (3h 25m) | 7d: 75% (1d 16h)
"""
CODEX = """> 在跑
GPT-6.1-Sol medium · Tower · main · Context 18% used · weekly 80% left · Main [default]
"""
UNKNOWN = {"model": None, "effort": None, "five": None, "seven": None, "source": "unknown"}
LOCK = threading.RLock()
SCROLL = {"offset_from_bottom": 0}


def pane(pid="w1:p1", runtime="claude", sid="s1", term="t1", scroll=None):
    return {"pane_id": pid, "agent": runtime, "agent_session": {"value": sid},
            "terminal_id": term, "scroll": SCROLL if scroll is None else scroll}


class FakeHerdr:
    """subprocess.run 的假实现（真实 argv + kwargs + CompletedProcess）；get 的元数据可在读屏之间变化。"""

    def __init__(self, meta, screen, get_seq=None):
        self.meta, self.screen = meta, screen
        self.get_seq = list(get_seq) if get_seq else None
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(tuple(argv))
        self.kw = kw
        if list(argv[1:3]) == ["pane", "get"]:
            m = self.get_seq.pop(0) if self.get_seq else self.meta
            out = "" if m is None else json.dumps({"result": {"pane": m}})
            return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
        if list(argv[1:3]) == ["pane", "read"]:
            if self.screen is None:
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="boom")
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"text": self.screen}), stderr="")
        raise AssertionError(argv)


def run(meta, screen, get_seq=None, expected=None, credits=None, **kw):
    """credits=None 时 OpenCode 分支读不到真实额度（mock），测试不依赖本机 Magpie。"""
    fake = FakeHerdr(meta, screen, get_seq)
    with mock.patch.object(ap.subprocess, "run", fake), mock.patch.object(ap, "_screen_cache", ap.OrderedDict()), \
            mock.patch.object(sl.mirror_draft, "pane_lock", lambda pid: LOCK), \
            mock.patch("tower_plugins.ai_opencode.tool.status", lambda meta: dict(UNKNOWN, runtime="opencode", **({"credits": credits} if credits else {}))):
        return sl.status_line(expected or meta, **kw)


class TestParser(unittest.TestCase):
    def test_claude_footer(self):
        got = sl._parser("claude")(CLAUDE.splitlines()[-2:])
        self.assertEqual(got["model"], "Sonnet 5.5")
        self.assertIsNone(got["effort"])
        self.assertEqual(got["five"], {"pct": 4, "kind": "used"})
        self.assertEqual(got["seven"], {"pct": 75, "kind": "used"})

    def test_codex_footer(self):
        got = sl._parser("codex")(CODEX.splitlines()[-2:])
        self.assertEqual(got["model"], "GPT-6.1-Sol")
        self.assertEqual(got["effort"], "medium")
        self.assertIsNone(got["five"])
        self.assertEqual(got["seven"], {"pct": 20, "kind": "used"})

    def test_dynamic_numbers(self):
        lines = ["[Opus 5] │ Tower git:(main) │ x │ ⏱️ 1m", "◐ ██ 3% │ ⚡ ██ 61% (1h) | 7d: 12% (2d)"]
        got = sl._parser("claude")(lines)
        self.assertEqual(got["model"], "Opus 5")   # 数字动态解析，不硬编码
        self.assertEqual(got["five"], {"pct": 61, "kind": "used"})
        self.assertEqual(got["seven"], {"pct": 12, "kind": "used"})
        # 没有 effort 的 Codex footer：模型可解析、effort 未知，不能把 Sol 当 effort
        codex = ["GPT-6.1-Sol · Tower · main · Context 3% used · weekly 61% left · Main [default]"]
        self.assertEqual(sl._parser("codex")(codex)["model"], "GPT-6.1-Sol")
        self.assertIsNone(sl._parser("codex")(codex)["effort"])
        self.assertEqual(sl._parser("codex")(codex)["seven"], {"pct": 39, "kind": "used"})

    def test_codex_weekly_left_edges(self):
        """底栏写「N% left」，折成已用：left=0 -> 已用100，left=100 -> 已用0，left 越界（101）-> 未知。"""
        def parse(left):
            return sl._parser("codex")([f"GPT-6.1-Sol medium · Tower · main · Context 3% used · weekly {left}% left · Main [default]"])
        self.assertEqual(parse(0)["seven"], {"pct": 100, "kind": "used"})
        self.assertEqual(parse(100)["seven"], {"pct": 0, "kind": "used"})
        self.assertIsNone(parse(101)["seven"])

    def test_context_is_not_quota(self):
        got = sl._parser("claude")(CLAUDE.splitlines()[-2:])
        self.assertNotEqual(got["five"]["pct"], 9)
        self.assertNotEqual(sl._parser("codex")(CODEX.splitlines()[-2:])["seven"]["pct"], 18)

    def test_quoted_footer_in_body_rejected(self):
        body = CLAUDE.strip().splitlines()[:2]
        self.assertIsNone(sl._parser("claude")(body))
        self.assertIsNone(sl._parser("codex")(["正文里写了 GPT-6.1-Sol medium · Tower · main · weekly 80% left"]))

    def test_out_of_range(self):
        got = sl._parser("claude")(["[M 1] │ a │ b │ ⏱️ 1m", "◐ ██ 9% │ ⚡ ██ 101% (1h) | 7d: 75% (1d)"])
        self.assertIsNone(got["five"])                          # 5h 越界是未知，不拿零填
        self.assertEqual(got["seven"], {"pct": 75, "kind": "used"})  # 周额度照常解析


class TestStatusLine(unittest.TestCase):
    def test_claude_live(self):
        got = run(pane(), CLAUDE)
        self.assertEqual(got, {"model": "Sonnet 5.5", "effort": None,
                               "five": {"pct": 4, "kind": "used"}, "seven": {"pct": 75, "kind": "used"},
                               "source": "terminal", "runtime": "claude"})

    def test_codex_live(self):
        got = run(pane(runtime="codex", sid="s5", term="t5"), CODEX)
        self.assertEqual(got["model"], "GPT-6.1-Sol")
        self.assertEqual(got["effort"], "medium")
        self.assertIsNone(got["five"])
        self.assertEqual(got["seven"], {"pct": 20, "kind": "used"})
        self.assertEqual(got["source"], "terminal")

    def test_historical_not_used_as_current(self):
        # 上一轮历史模型是 Opus，终端 footer 现在写 Sonnet：显示当前 footer
        got = run(pane(), CLAUDE.replace("Sonnet 5.5", "Opus 5"))
        self.assertEqual(got["model"], "Opus 5")

    def test_provider_isolation(self):
        # opencode/workbuddy 的正文引用了 Claude footer，也不跨 runtime 解析；display 仍带已知 runtime
        for rt in ("opencode", "workbuddy"):
            self.assertEqual(run(pane(runtime=rt), CLAUDE), dict(UNKNOWN, runtime=rt), rt)
            self.assertEqual(run(pane(runtime=rt), CODEX), dict(UNKNOWN, runtime=rt), rt)

    def test_missing_binding(self):
        p = pane()
        p.pop("terminal_id")
        self.assertEqual(run(p, CLAUDE), dict(UNKNOWN, runtime="claude"))
        p = pane()
        p.pop("agent_session")                     # 真正移除 sid 绑定字段
        self.assertEqual(run(p, CLAUDE), dict(UNKNOWN, runtime="claude"))
        p = pane()
        p.pop("agent")                             # 真正移除 runtime 字段：display 也未知
        self.assertEqual(run(p, CLAUDE), UNKNOWN)
        p = pane()
        p["agent_session"] = {"value": ""}         # 空 sid 也不算绑定
        self.assertEqual(run(p, CLAUDE), dict(UNKNOWN, runtime="claude"))
        self.assertEqual(run(None, CLAUDE), UNKNOWN)

    def test_binding_changes_before_read(self):
        # 读前 fresh 元数据与传入期望不同：不是同一会话，未知
        self.assertEqual(run(pane(sid="fresh"), CLAUDE, expected=pane(sid="expect")), dict(UNKNOWN, runtime="claude"))

    def test_binding_changes_after_read(self):
        seq = [pane(), pane(sid="s2")]
        self.assertEqual(run(pane(), CLAUDE, get_seq=seq), dict(UNKNOWN, runtime="claude"))

    def test_scrolled_off_bottom(self):
        self.assertEqual(run(pane(scroll={"offset_from_bottom": 3}), CLAUDE), dict(UNKNOWN, runtime="claude"))
        self.assertEqual(run(pane(scroll={"offset_from_bottom": "0"}), CLAUDE), dict(UNKNOWN, runtime="claude"))
        p = pane()
        p.pop("scroll")
        self.assertEqual(run(p, CLAUDE), dict(UNKNOWN, runtime="claude"))

    def test_scroll_after_read(self):
        seq = [pane(), pane(scroll={"offset_from_bottom": 1})]
        self.assertEqual(run(pane(), CLAUDE, get_seq=seq), dict(UNKNOWN, runtime="claude"))

    def test_timeout_and_nonzero_exit(self):
        self.assertEqual(run(pane(), None), dict(UNKNOWN, runtime="claude"))   # 读屏失败（非零/超时）
        self.assertEqual(run(None, CLAUDE), UNKNOWN)   # 元数据读不到

    def test_metadata_shape_mismatch(self):
        def fake(argv, **kw):
            if list(argv[1:3]) == ["pane", "get"]:
                return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"result": {"pane": "nope"}}), stderr="")
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps({"text": CLAUDE}), stderr="")
        with mock.patch.object(ap.subprocess, "run", fake), mock.patch.object(ap, "_screen_cache", ap.OrderedDict()), \
                mock.patch.object(sl.mirror_draft, "pane_lock", lambda pid: LOCK):
            self.assertEqual(sl.status_line(pane()), dict(UNKNOWN, runtime="claude"))

    def test_unknown_footer(self):
        self.assertEqual(run(pane(), "普通输出\n没有任何 footer\n"), dict(UNKNOWN, runtime="claude"))

    def test_cache_shared_and_invalidated(self):
        before = pane()
        after = pane(sid="s2")
        seq = [before, before]
        fake = FakeHerdr(before, CLAUDE, seq)
        with mock.patch.object(ap.subprocess, "run", fake), mock.patch.object(ap, "_screen_cache", ap.OrderedDict()), \
                mock.patch.object(sl.mirror_draft, "pane_lock", lambda pid: LOCK):
            first = sl.status_line(before)
            # 缓存命中仍前后 fresh get，避免缓存跨绑定复用
            fake.get_seq = None
            second = sl.status_line(before)          # 5 秒内命中缓存
            reads = sum(1 for c in fake.calls if list(c[1:3]) == ["pane", "read"])
            self.assertEqual(first, second)
            self.assertEqual(reads, 1)
            fake.get_seq = [after, after]
            gone = sl.status_line(before)             # 绑定变了：重读并失效旧帧
        self.assertEqual(gone, dict(UNKNOWN, runtime="claude"))

    def test_ttl_expiry_rereads(self):
        fake = FakeHerdr(pane(), CLAUDE)
        clock = [100.0]
        with mock.patch.object(ap.subprocess, "run", fake), mock.patch.object(ap, "_screen_cache", ap.OrderedDict()), \
                mock.patch.object(sl.mirror_draft, "pane_lock", lambda pid: LOCK), \
                mock.patch.object(ap.time, "monotonic", side_effect=lambda: clock[0]):
            self.assertEqual(sl.status_line(pane())["source"], "terminal")
            clock[0] += 4
            sl.status_line(pane())
            self.assertEqual(sum(1 for c in fake.calls if list(c[1:3]) == ["pane", "read"]), 1)
            clock[0] += 2                             # 过 5 秒：重读
            sl.status_line(pane())
            self.assertEqual(sum(1 for c in fake.calls if list(c[1:3]) == ["pane", "read"]), 2)

    def test_no_old_frame_fallback_on_failure(self):
        fake = FakeHerdr(pane(), CLAUDE)
        clock = [100.0]
        with mock.patch.object(ap.subprocess, "run", fake), mock.patch.object(ap, "_screen_cache", ap.OrderedDict()), \
                mock.patch.object(sl.mirror_draft, "pane_lock", lambda pid: LOCK), \
                mock.patch.object(ap.time, "monotonic", side_effect=lambda: clock[0]):
            self.assertEqual(sl.status_line(pane())["source"], "terminal")
            fake.screen = None                        # 过期后读屏失败：不退旧帧
            clock[0] += 10
            self.assertEqual(sl.status_line(pane()), dict(UNKNOWN, runtime="claude"))
            self.assertNotIn(pane()["pane_id"], {k if isinstance(k, str) else k[0] for k in ap._screen_cache})


class TestRender(unittest.TestCase):
    def test_render_fields(self):
        h = sl.render({"model": "Sonnet 5.5", "effort": None,
                       "five": {"pct": 4, "kind": "used"}, "seven": {"pct": 75, "kind": "used"},
                       "source": "terminal"})
        self.assertIn("Sonnet 5.5", h)
        self.assertIn("思考</span><b>未知", h)
        self.assertIn(">5h</span><b>已用4%", h)
        self.assertIn(">周</span><b>已用75%", h)
        self.assertIn("终端观测", h)
        self.assertNotIn("上次调用", h)
        self.assertNotIn("上下文", h)

    def test_render_unknown(self):
        h = sl.render(UNKNOWN)
        for s in ('>模型</span><b>未知', '>思考</span><b>未知', '>5h</span><b>未知', '>周</span><b>未知'):
            self.assertIn(s, h)
        for s in ("上次调用", "上下文"):
            self.assertNotIn(s, h)

    def test_render_escapes(self):
        h = sl.render(dict(UNKNOWN, model="<b>x</b>"))
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", h)
        self.assertNotIn("<b>x</b>", h)

    def test_render_remaining_kind(self):
        h = sl.render({"model": "GPT-6.1-Sol", "effort": "medium", "five": None,
                       "seven": {"pct": 80, "kind": "remaining"}, "source": "terminal"})
        self.assertIn(">周</span><b>剩余80%", h)
        self.assertIn(">5h</span><b>未知", h)


if __name__ == "__main__":
    unittest.main()
