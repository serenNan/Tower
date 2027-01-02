"""左栏内置 subagent 小图标：running() 三态/坏 meta/缓存，以及 mirror_list 渲染。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_list as listing  # noqa: E402
import tower_app.features.web.chat.mirror_subagents as sa  # noqa: E402
import tower_plugins.ai_claude.subagents as csa  # noqa: E402

T0 = 1_800_000_000


def meta(f, data):
    Path(f).write_text(json.dumps(data), encoding="utf-8")


def touch(f, ts):
    os.utime(f, (ts, ts))


class TestRunning(unittest.TestCase):
    def setUp(self):
        csa._run_cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.main = Path(self.tmp.name) / "sid.jsonl"
        self.main.write_text("", encoding="utf-8")
        self.d = Path(self.tmp.name) / "sid" / "subagents"
        self.d.mkdir(parents=True)

    def tearDown(self):
        csa._run_cache.clear()
        self.tmp.cleanup()

    def agent(self, aid, ts, m=None):
        f = self.d / f"agent-{aid}.jsonl"
        f.write_text("", encoding="utf-8")
        touch(f, ts)
        meta(self.d / f"agent-{aid}.meta.json", m if m is not None else {"description": "干活", "model": "sonnet"})
        return f

    def test_running_stopped_and_no_dir(self):
        self.agent("a" + "b" * 7, T0)
        self.agent("a" + "1" * 7, T0 - csa.RUN_SEC - 10)
        out = sa.running(str(self.main), now=T0 + 5)
        self.assertEqual([a["id"] for a in out], ["a" + "b" * 7])
        self.assertEqual(out[0]["model"], "sonnet")
        self.assertEqual(out[0]["desc"], "干活")
        self.assertEqual(sa.running(str(Path(self.tmp.name) / "none.jsonl"), now=T0 + 5), [])

    def test_finished_meta_is_not_running(self):
        self.agent("a" + "c" * 7, T0, {"description": "审 diff", "model": "sonnet", "finished": True})
        self.assertEqual(sa.running(str(self.main), now=T0 + 5), [])

    def test_bad_meta_skipped_without_raising(self):
        f = self.d / f"agent-{'a' + 'd' * 7}.jsonl"
        f.write_text("", encoding="utf-8")
        touch(f, T0)
        (self.d / f"agent-{'a' + 'd' * 7}.meta.json").write_text("{坏", encoding="utf-8")
        self.assertEqual(sa.running(str(self.main), now=T0 + 5), [])

    def test_cache_skips_rescan_until_ttl(self):
        self.agent("a" + "e" * 7, T0)
        real, calls = os.scandir, []

        def counting(p):
            calls.append(p)
            return real(p)

        with mock.patch.object(os, "scandir", counting):
            sa.running(str(self.main), now=T0 + 1)
            n = len(calls)
            self.assertGreater(n, 0)
            sa.running(str(self.main), now=T0 + 5)
            self.assertEqual(len(calls), n)  # 30 秒内目录没变：不再扫
            sa.running(str(self.main), now=T0 + csa.CACHE_SEC + 2)
            self.assertGreater(len(calls), n)  # 过了 TTL 重算

    def test_cached_result_is_a_copy(self):
        self.agent("a" + "f" * 7, T0)
        first = sa.running(str(self.main), now=T0 + 1)
        first.append({"id": "polluted"})
        self.assertEqual([a["id"] for a in sa.running(str(self.main), now=T0 + 2)], ["a" + "f" * 7])  # 调用方改动/清空不影响缓存
        sa.running(str(self.main), now=T0 + 2).clear()
        self.assertEqual([a["id"] for a in sa.running(str(self.main), now=T0 + 3)], ["a" + "f" * 7])

    def test_cache_drops_dead_dirs_and_caps_size(self):
        self.agent("a" + "g" * 7, T0)
        sa.running(str(self.main), now=T0 + 1)
        dead = str(Path(self.tmp.name) / "gone" / "subagents")
        csa._run_cache[dead] = (0.0, [], T0 + 1)  # 已经不存在的目录
        old = str(Path(self.tmp.name) / "old" / "subagents")
        csa._run_cache[old] = (0.0, [], T0 - csa.CACHE_KEEP - 1)  # 很久没命中
        sa.running(str(self.main), now=T0 + csa.CACHE_SEC + 2)  # 触发一次重扫 + 淘汰
        self.assertNotIn(dead, csa._run_cache)
        self.assertNotIn(old, csa._run_cache)
        self.assertIn(str(self.d), csa._run_cache)
        for i in range(csa.CACHE_MAX + 20):  # 超过上限时去最久没命中的
            csa._run_cache[f"/nope/{i}/subagents"] = (0.0, [], T0 + i)
        csa._prune(T0 + csa.CACHE_MAX + 30)
        self.assertLessEqual(len(csa._run_cache), csa.CACHE_MAX)


class TestRender(unittest.TestCase):
    def pane(self, **kw):
        return {"id": "w1:p1", "name": "#1 x", "status": "在跑", "color": "#000", "agent": "claude", **kw}

    def test_builtin_icons_html(self):
        h = listing.builtin_icons([{"id": "a" + "b" * 7, "model": "sonnet", "desc": "审 A 线 diff", "mt": T0}])
        self.assertIn('data-k="claude"', h)
        self.assertIn('background:var(--run)', h)
        self.assertIn("内置 subagent · sonnet · 审 A 线 diff · 在跑", h)
        self.assertEqual(listing.builtin_icons([]), "")

    def test_row_gets_second_line_for_builtin_subs(self):
        subs = [{"id": "a" + "b" * 7, "model": "sonnet", "desc": "干活", "mt": T0}]
        states = {"w1:p1": "run"}
        h = listing._row(self.pane(builtin_subs=subs), None, (), states)
        self.assertIn("subagents", h)
        self.assertIn('data-k="claude"', h)
        h2 = listing._row(self.pane(), None, (), states)
        self.assertNotIn("subagents", h2)  # 跑完（字段空）行外观不变

    def test_builtin_and_pane_kids_share_one_container(self):
        # 分两个容器时第二排两端对齐会把图标拉开一大段空白
        subs = [{"id": "a" + "b" * 7, "model": "sonnet", "desc": "干活", "mt": T0}]
        kid = {"id": "w1:p2", "name": "ds", "agent": "pi", "status": "在跑"}
        states = {"w1:p1": "run", "w1:p2": "run"}
        h = listing._row(self.pane(builtin_subs=subs), None, (), states, kids=("ds",), kid_agents=[kid])
        self.assertEqual(h.count('class="subagents"'), 1)
        box = h.split('class="subagents"', 1)[1].split("</span></span>", 1)[0]
        self.assertIn('data-k="claude"', box)
        self.assertIn('data-k="pi"', box)


if __name__ == "__main__":
    unittest.main()
