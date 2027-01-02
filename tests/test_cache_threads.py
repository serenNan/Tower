"""几份小缓存会被多个请求线程同时写：清旧条目时别的线程插进来，不许抛 RuntimeError / KeyError。"""
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.session_children as park_children  # noqa: E402
import tower_app.features.sessions.session_evidence as park_evidence  # noqa: E402
import tower_plugins.ai_codex.model as codex_model  # noqa: E402
import tower_app.features.web.chat.mirror_effort_note as effort_note  # noqa: E402
import tower_plugins.live_progress.mirror_todo_tail as todo_tail  # noqa: E402


class Racy(dict):
    """刚拿到迭代器、还没取第一个键时，让另一个线程也来写一条：线上并发就是这么撞上的。"""

    def __init__(self, items, other):
        super().__init__(items)
        self.other, self.fired, self.errors = other, False, []

    def _run(self):
        try:
            self.other()
        except Exception as exc:  # 线程里的异常默认只打印，不接住测试就会误判通过
            self.errors.append(repr(exc))

    def __iter__(self):
        it = super().__iter__()
        if not self.fired:
            self.fired = True
            self.rival = threading.Thread(target=self._run, daemon=True)
            self.rival.start()
            self.rival.join(0.3)  # 有锁时它在等锁，这里超时放行
        elif threading.current_thread() is self.rival:
            time.sleep(0.5)  # 让它停在「已写入、还没清旧条目」，主线程这时去取第一个键
        return it


class CacheThreadsTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.paths = [str(tmp / f"{n}.jsonl") for n in "ab"]
        for p in self.paths:
            Path(p).write_text("{}\n", encoding="utf-8")

    def race(self, module, name, limit, call):
        cache = Racy({f"old{n}": (None, None) for n in range(limit)}, lambda: call(self.paths[1]))
        with mock.patch.object(module, name, cache):
            call(self.paths[0])
            self.assertTrue(cache.fired, "没走到清旧条目那一步，这条测试没测到东西")
            cache.rival.join(5)
            self.assertFalse(cache.rival.is_alive(), "另一个线程卡死了")
            self.assertEqual(cache.errors, [])
        self.assertLessEqual(len(cache), limit)

    def test_todo_tail(self):
        self.race(todo_tail, "_TURN", todo_tail.TURN_N, todo_tail.turn)

    def test_effort_note(self):
        self.race(effort_note, "_C", 256, effort_note.pending)

    def test_codex_model(self):
        self.race(codex_model, "_C", 256, codex_model.model)

    def test_park_evidence(self):
        self.race(park_evidence, "_SUMMARY", park_evidence.SUMMARY_MAX, park_evidence._summary)

    def test_park_children(self):
        with mock.patch.object(park_children, "children", return_value=[]):
            self.race(park_children, "_CACHE", park_children.MAX_KEYS, park_children.blocking)


if __name__ == "__main__":
    unittest.main()
