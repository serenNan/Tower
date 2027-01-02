"""任务清单 owner 标签的数据源：herdr agent list → 名字/pane → 忙闲；2 秒缓存；herdr 挂了给空表。"""
import json
import unittest
from unittest import mock

from tower_plugins.live_progress import mirror_todo_owner as own

AGENTS = {"result": {"agents": [
    {"pane_id": "w3J:pRP", "name": "todo-card", "agent": "pi", "agent_status": "working"},
    {"pane_id": "w3J:pRA", "name": "todo-fix", "agent": "codex", "agent_status": "done"},
]}}


def herdr(payload=None, boom=None):
    """假 term._hd：返回一次 agent list 的输出，并记下被调了几次。"""
    calls = []

    def _hd(*args, **kwargs):
        calls.append(args)
        if boom:
            raise boom
        return mock.Mock(stdout=json.dumps(payload))
    return _hd, calls


class TestPanes(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(own, "_CACHE", [0.0, {}]))
        self.now = self.enterContext(mock.patch.object(own.time, "monotonic", return_value=100.0))

    def test_lookup_by_name_and_pane_id(self):
        """agent 名和 pane id 都能查到同一个人；跑没跑看 agent_status。"""
        _hd, calls = herdr(AGENTS)
        with mock.patch.object(own.term, "_hd", _hd):
            tab = own.panes()
        self.assertEqual(len(calls), 1)
        self.assertEqual(tab["todo-card"]["run"], True)
        self.assertEqual(tab["w3J:pRP"], tab["todo-card"])
        self.assertEqual(tab["todo-fix"]["run"], False)  # 做完 = 不转圈
        self.assertEqual(tab["todo-fix"]["agent"], "codex")
        self.assertEqual(tab["w3J:pRA"]["pane"], "w3J:pRA")

    def test_cache_hits_twice_within_ttl(self):
        """2 秒内重复问不重起 herdr 子进程。"""
        _hd, calls = herdr(AGENTS)
        with mock.patch.object(own.term, "_hd", _hd):
            own.panes()
            self.now.return_value = 101.9
            own.panes()
            self.assertEqual(len(calls), 1)
            self.now.return_value = 103.0
            own.panes()
            self.assertEqual(len(calls), 2)

    def test_cli_error_gives_empty_table(self):
        """herdr 没跑/超时/JSON 变了：给空表，不抛、不缓存旧值。"""
        _hd, _ = herdr(boom=OSError("herdr 没跑"))
        with mock.patch.object(own.term, "_hd", _hd):
            self.assertEqual(own.panes(), {})

    def test_owner_without_name_keyed_by_pane(self):
        """agent 没名字时按 pane id 记，标签上退化成 pane 号。"""
        _hd, _ = herdr({"result": {"agents": [{"pane_id": "w3J:p1", "agent": "pi", "agent_status": "working"}]}})
        with mock.patch.object(own.term, "_hd", _hd):
            self.assertEqual(own.panes()["w3J:p1"]["name"], "w3J:p1")


class TestOwners(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(own, "_CACHE", [0.0, {}]))

    def test_owners_filters_missing(self):
        """清单里写的人找得到就带上，找不到的不出现（前端画灰标签）。"""
        _hd, _ = herdr(AGENTS)
        with mock.patch.object(own.term, "_hd", _hd):
            got = own.owners(["todo-card", "nobody"])
        self.assertEqual(list(got), ["todo-card"])
        self.assertTrue(got["todo-card"]["run"])

    def test_owners_empty_names_skips_cli(self):
        """清单里没有 owner 项就根本别问 herdr。"""
        _hd, calls = herdr(AGENTS)
        with mock.patch.object(own.term, "_hd", _hd):
            self.assertEqual(own.owners([]), {})
        self.assertEqual(calls, [])
