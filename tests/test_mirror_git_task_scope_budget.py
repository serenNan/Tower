"""缓存预算（按 UTF-8 payload 字节）与真实异步路径：走生产 `cached()` + 后台 worker。

红测试先行：这里的断言描述"应该怎样"，实现前应当失败。
只做有界等待（轮询 _INFLIGHT + 超时 fail），不用长 sleep；tearDown 只收自己起的 worker
与临时目录，不碰全局进程。
"""
import collections
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_task_scope_index as index

REPO = "/repo"
WAIT = 10.0          # 单个断言里的有界等待上限（秒）
TICK = 0.005


def claude_call(cid, cmd, pad=0):
    """一条 Claude tool_use 调用行；`pad` 只撑 raw 行体积，不改变命令语义。"""
    row = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": cid, "name": "Bash", "input": {"command": cmd}}]}}
    if pad:
        row["padding"] = "p" * pad
    return json.dumps(row, ensure_ascii=False)


def claude_ok(cid):
    return json.dumps({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": cid, "is_error": False}]}})


def add_cmd(branch, tree=None):
    return "git -C %s worktree add -b %s %s main" % (REPO, branch, tree or (REPO + "/.claude/worktrees/" + branch))


class BudgetBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        index.reset_cache()
        self.tails = collections.Counter()

    def tearDown(self):
        worker = index._WORKER
        if worker is not None and worker.is_alive():
            worker.join(timeout=WAIT)
        index.reset_cache()

    def write(self, text, name):
        p = Path(self.tmp.name) / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def append(self, p, *lines):
        with Path(p).open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    def drained(self, limit=WAIT):
        """有界等待后台 worker 排空（不用长 sleep）。"""
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if not index._INFLIGHT:
                return True
            time.sleep(TICK)
        self.fail("后台 worker 未在 %.0fs 内排空（_INFLIGHT=%d）" % (limit, len(index._INFLIGHT)))

    def spy_tail(self):
        real = index._read.tail

        def tail(*a, **kw):
            self.tails[str(a[0])] += 1
            return real(*a, **kw)

        return tail

    def settle(self, path):
        """真实 GET 路径：cached() 触发后台建索引，等到命中，返回事件列表。"""
        index.cached(path)
        self.drained()
        return index.cached(path)


class FullFeedTest(BudgetBase):
    """72 条可信 peer 全 feed 循环：容量不得让在用条目反复冷建。"""

    def test_full_feed_of_72_paths_does_not_rebuild_every_round(self):
        paths = [self.write(claude_call("c0", add_cmd("feat/t%d" % i)) + "\n" + claude_ok("c0"),
                            "t%02d.jsonl" % i) for i in range(72)]
        with mock.patch.object(index._read, "tail", side_effect=self.spy_tail()):
            for p in paths:
                index.cached(p)
            self.drained()
            self.assertEqual(len(index._INDEX), 72, "首轮后应全部驻留（固定条目上限会挤掉 %d 条）"
                             % (72 - index.MAX_ENTRIES))
            for _ in range(2):
                for p in paths:
                    self.assertTrue(index.cached(p), "已在索引中的路径不该退化成未命中：%s" % p)
                self.drained()
            rebuilt = sum(1 for p in paths if self.tails[p] > 1)
        self.assertEqual(rebuilt, 0, "首轮之后仍有 %d 条被反复冷建" % rebuilt)


class HotPlusBackgroundTest(BudgetBase):
    """热点路径在后台批量建索引时不被打回未命中。"""

    def test_hot_path_stays_hit_while_background_builds(self):
        hot = self.write(claude_call("c0", add_cmd("feat/hot")) + "\n" + claude_ok("c0"), "hot.jsonl")
        self.assertTrue(self.settle(hot), "热点首建应得到事件")
        crowd = [self.write(claude_call("c0", add_cmd("feat/b%d" % i)) + "\n" + claude_ok("c0"),
                            "b%02d.jsonl" % i) for i in range(70)]
        for i, p in enumerate(crowd):
            index.cached(p)
            if i % 10 == 9:                       # 让后台真的写进缓存，形成容量压力
                self.drained()
        for _ in range(30):
            self.assertTrue(index.cached(hot), "热点在后台建索引期间被逐出，退化成未命中")
        self.drained()


class UnpairedNotDroppedTest(BudgetBase):
    """预算压力不得把未配对创建丢掉再唯一化成旧候选。"""

    def test_x_success_then_y_pending_survives_budget_pressure(self):
        x_tree, y_tree = REPO + "/.claude/worktrees/wx", REPO + "/.claude/worktrees/wy"
        p = self.write(claude_call("cx", add_cmd("bx", x_tree)) + "\n" + claude_ok("cx") + "\n", "xy.jsonl")
        self.assertEqual(self.branches(self.settle(p)), ["bx"])

        self.append(p, claude_call("cy", add_cmd("by", y_tree)) + "\n")
        self.assertEqual(self.branches(self.settle(p)), ["bx"])
        self.assertGreater(len(index._INDEX[p]["pending"]), 0, "Y 的待配对原文应在索引里")

        # 预算压力：别的未配对原文把全局 pending 预算顶爆，含 pending 的整条被逐出
        with mock.patch.object(index, "PENDING_BUDGET", 4096):
            for i in range(4):
                q = self.write(claude_call("cf%d" % i, add_cmd("bf%d" % i), pad=1500), "f%d.jsonl" % i)
                index.cached(q)
                self.drained()
            self.assertNotIn(p, index._INDEX, "预算压力应把这条含未配对原文的记录整条逐出")

            self.append(p, claude_ok("cy"))      # Y 的成功完成结果之后才落盘
            got = self.branches(self.settle(p))
        self.assertIn(got, (None, ["bx", "by"]),
                      "丢待配对后只留旧候选＝永久唯一化，实际得到 %r" % (got,))

    def branches(self, events):
        return None if events is None else sorted({e["branch"] for e in events})


class OverBudgetEntryTest(BudgetBase):
    """单条自身超预算：保守拒写 + 同 (path, stamp) 不重建 + stamp 变化可重试 + 标记有界。"""

    def test_single_entry_over_budget_is_rejected_without_busy_rebuild(self):
        text = "\n".join([claude_call("c%d" % i, add_cmd("feat/o%d" % i)) for i in range(index.MAX_EVENTS)]
                         + [claude_ok("c%d" % i) for i in range(index.MAX_EVENTS)]) + "\n"
        p = self.write(text, "big.jsonl")
        with mock.patch.object(index, "LIGHT_BUDGET", 2048), \
                mock.patch.object(index._read, "tail", side_effect=self.spy_tail()):
            index.cached(p)
            self.drained()
            self.assertIsNone(index.cached(p), "单条超预算应保守拒写并回落未决，而不是给出结果")
            self.assertNotIn(p, index._INDEX)
            self.assertEqual(self.tails[p], 1, "首次读取应只发生一次")

            for _ in range(20):
                index.cached(p)
            self.drained()
            self.assertEqual(self.tails[p], 1, "同 (path, stamp) 不该重复重建（忙循环）")

            self.append(p, json.dumps({"type": "turn_context", "payload": {"cwd": REPO}}))
            index.cached(p)
            self.drained()
            self.assertEqual(self.tails[p], 2, "stamp 变化后应允许重试一次")

    def test_giveup_marks_are_bounded(self):
        text = "\n".join([claude_call("c%d" % i, add_cmd("feat/o%d" % i)) for i in range(index.MAX_EVENTS)]
                         + [claude_ok("c%d" % i) for i in range(index.MAX_EVENTS)]) + "\n"
        with mock.patch.object(index, "LIGHT_BUDGET", 2048):
            for i in range(index.GIVEUP_CAP + 20):
                p = self.write(text, "g%03d.jsonl" % i)
                index.cached(p)
                self.drained()
        self.assertLessEqual(len(index._GIVEUP), index.GIVEUP_CAP,
                             "拒写标记必须自身有界（当前 %d）" % len(index._GIVEUP))


class EvictionNotGiveupTest(BudgetBase):
    """P1 回归：被 FIFO 逐出 / 唯一 pending 整条淘汰 ≠ 单条自身超限，不许记拒写标记。"""

    def test_rewriting_oldest_entry_that_gets_evicted_is_not_marked(self):
        """复审 aud5 场景：先有 3 条，条目上限压到 2 后重写最老那条 → 自己被 FIFO 逐出。

        这是"装不下"，不是"单条自身超限"：不许记 GIVEUP，下次请求必须能重建。
        """
        names = ["t0.jsonl", "t1.jsonl", "t2.jsonl"]
        paths = [self.write(claude_call("c0", add_cmd("feat/%s" % n[0:2])) + "\n" + claude_ok("c0") + "\n",
                            n) for n in names]
        for p in paths:
            self.settle(p)
        self.assertEqual(list(index._INDEX), paths, "三条都应有的顺序（t0 最老）")

        with mock.patch.object(index, "MAX_ENTRIES", 2), \
                mock.patch.object(index._read, "tail", side_effect=self.spy_tail()):
            self.append(paths[0], json.dumps({"type": "turn_context", "payload": {"cwd": REPO}}) + "\n")
            # 只触发一次重建再断言：settle 的第二次 cached() 未命中会再起一次后台重建，
            # 把 t0 重新放回索引，断言就和那个线程赛跑（合并前 main 上也是约 3/8 概率挂）
            index.cached(paths[0])
            self.drained()
            self.assertNotIn(paths[0], index._INDEX, "自逐这一次确实拿不到缓存")
            self.assertNotIn(paths[0], index._GIVEUP,
                             "被 FIFO 逐出不得记成单条超限（否则同 stamp 永久不再重建）")
            self.assertTrue(self.settle(paths[0]), "被淘汰后再次请求必须能重建，不能永久停在 indexing")

    def test_only_pending_holder_evicted_by_budget_is_not_marked(self):
        x_tree, y_tree = REPO + "/.claude/worktrees/wx", REPO + "/.claude/worktrees/wy"
        p = self.write(claude_call("cx", add_cmd("bx", x_tree)) + "\n" + claude_ok("cx") + "\n", "xy.jsonl")
        self.settle(p)
        self.append(p, claude_call("cy", add_cmd("by", y_tree)) + "\n")
        self.settle(p)
        self.assertTrue(index._INDEX[p]["pending"], "Y 的待配对原文应在索引里")
        with mock.patch.object(index, "PENDING_BUDGET", 4096):
            for i in range(4):
                q = self.write(claude_call("cf%d" % i, add_cmd("bf%d" % i), pad=1500) + "\n", "f%d.jsonl" % i)
                index.cached(q)
                self.drained()
            self.assertNotIn(p, index._INDEX, "唯一 pending 持有者应被整条淘汰")
            self.assertNotIn(p, index._GIVEUP, "整条淘汰不是单条超限，不许记拒写标记")
            self.append(p, claude_ok("cy") + "\n")
            got = self.branches(self.settle(p))
        self.assertEqual(got, ["bx", "by"], "淘汰后重建应恢复双候选，实际得到 %r" % (got,))

    def branches(self, events):
        return None if events is None else sorted({e["branch"] for e in events})


class PendingBytesTest(BudgetBase):
    """`_pending` 的单条上限必须与 budget 的硬预算同口径：按 UTF-8 字节，不按字符。"""

    def test_pending_cap_counts_utf8_bytes_not_characters(self):
        row = claude_call("c0", "echo " + "码" * 100)
        chars, octets = len(row), len(row.encode("utf-8"))
        self.assertGreater(octets, chars, "构造行：字节数应大于字符数（含中日韩字符）")
        with mock.patch.object(index, "PENDING_CAP", 700):
            kept = index._pending([row, row])
        self.assertEqual(len(kept), 1, "按字节只容 1 行（428 B），按字符会错留 2 行（各 228 字符）")


if __name__ == "__main__":
    unittest.main()
