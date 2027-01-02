"""Codex 中断后续写会新建 rollout-<时间戳>-<父sid>_<forkId>.jsonl：
transcript 定位要按父 sid 精确认这个新文件并跟进，不能锁死在旧文件上（缓存、pane.transcript 都不许压住）。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.ai_codex.lineage as lin
import tower_plugins.ai_codex.meta as meta_mod
import tower_app.features.web.core.mirror_transcript as tr
import tower_app.features.web.core.mirror_locate as loc
import tower_plugins.ai_codex.history as mch
import tower_plugins.ai_codex.owned as codex_owned
import tower_app.features.web.core.mirror_wait as wait

SID = '01a1ddea-05cb-7610-9eb3-1f3aab74eb07'
FORK = '01a1de8f-2ab8-7652-a86b-59e0d4515600'
OTHER = '01a1de00-1111-2222-3333-444455556666'
OLD = f'rollout-2026-11-15T14-34-24-{SID}.jsonl'
FORKED = f'rollout-2026-11-15T17-34-46-{SID}_{FORK}.jsonl'


class CodexForkTranscriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CODEX_SESSIONS': self.tmp.name}))
        self.enterContext(mock.patch.dict(tr._TP, clear=True))

    def make(self, name, mtime=None):
        path = Path(self.tmp.name) / '2026' / '11' / '15' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"type":"session_meta","payload":{"id":"%s"}}\n' % SID)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def pane(self, **kw):
        return dict(sid=SID, agent='codex', **kw)

    def test_legacy_rollout_still_found(self):
        old = self.make(OLD)
        self.assertEqual(tr.transcript_path(self.pane()), str(old.resolve()))

    def test_fork_named_after_parent_sid_is_found(self):
        self.make(OLD, mtime=1000)
        forked = self.make(FORKED, mtime=2000)
        self.assertEqual(tr.transcript_path(self.pane()), str(forked.resolve()))

    def test_other_sid_never_selected(self):
        self.make(f'rollout-2026-11-15T14-34-24-{OTHER}.jsonl')
        self.make(f'rollout-2026-11-15T17-34-46-{OTHER}_{FORK}.jsonl')
        self.make(f'rollout-2026-11-15T17-34-46-{SID}0_{FORK}.jsonl')  # 只是 sid 前缀，不是同一个会话
        self.assertIsNone(tr.transcript_path(self.pane()))

    def test_newest_mtime_wins(self):
        forked = self.make(FORKED, mtime=3000)
        self.make(OLD, mtime=4000)
        self.assertEqual(tr.transcript_path(self.pane()), str((Path(self.tmp.name) / '2026/11/15' / OLD).resolve()))

    def test_cache_picks_up_later_fork(self):
        """旧文件还在、缓存已命中，之后新建的父 sid fork 文件也必须被跟上。"""
        self.make(OLD, mtime=1000)
        self.assertEqual(tr.transcript_path(self.pane()).rsplit('/', 1)[-1], OLD)
        forked = self.make(FORKED, mtime=2000)
        with mock.patch.dict(os.environ, {'TOWER_TRANSCRIPT_TTL': '0'}):
            self.assertEqual(tr.transcript_path(self.pane()), str(forked.resolve()))

    def test_cache_does_not_rescan_within_ttl(self):
        self.make(OLD, mtime=1000)
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_TRANSCRIPT_TTL': '600'}))
        with mock.patch.object(lin, 'candidates', wraps=lin.candidates) as spy:
            for _ in range(5):
                tr.transcript_path(self.pane())
        self.assertEqual(spy.call_count, 1)

    def test_pane_transcript_field_does_not_lock_old_file(self):
        old = self.make(OLD, mtime=1000)
        forked = self.make(FORKED, mtime=2000)
        pane = self.pane(transcript=str(old))
        self.assertEqual(tr.transcript_path(pane), str(forked.resolve()))

    def test_pane_transcript_outside_root_ignored(self):
        self.make(FORKED, mtime=2000)
        outside = Path(self.tmp.name) / 'outside' / OLD
        outside.parent.mkdir(parents=True)
        outside.write_text('')
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CODEX_SESSIONS': str(Path(self.tmp.name) / '2026' / '11')}))
        self.assertIsNone(tr.transcript_path(self.pane(transcript=str(outside))))

    def test_canonical_still_first(self):
        self.make(FORKED)
        # find 的调用点在 mirror_locate（transcript_path 只是转发），必须 patch 那里才真的拦得住
        with mock.patch.object(mch, 'source', return_value='codex-canonical:' + SID), \
                mock.patch.object(loc, 'find', side_effect=AssertionError('canonical 命中不该再扫目录')):
            self.assertEqual(tr.transcript_path(self.pane()), 'codex-canonical:' + SID)

    def test_canonical_first_assertion_really_fires(self):
        """证明上一条真的测到了：source 返回 None 时 find 必须被调用，patch 的断言才会触发。"""
        self.make(FORKED)
        with mock.patch.object(mch, 'source', return_value=None), \
                mock.patch.object(loc, 'find', side_effect=AssertionError('扫目录了')):
            with self.assertRaises(AssertionError):
                tr.transcript_path(self.pane())

    def test_wait_token_follows_source_switch(self):
        """换了源文件，wait token 必须变，否则长轮询永远不醒。"""
        old = self.make(OLD, mtime=1000)
        with mock.patch.object(wait, 'todo_stamp', return_value='t'), \
                mock.patch.object(codex_owned, 'stamp', return_value=''), \
                mock.patch.object(wait.sa, 'agent_dir', return_value=None):
            before = wait.token(self.pane(), 'st')
            with mock.patch.dict(os.environ, {'TOWER_TRANSCRIPT_TTL': '0'}):
                self.make(FORKED, mtime=2000)
                after = wait.token(self.pane(), 'st')
        self.assertNotEqual(before, after)
        self.assertNotEqual(old, tr.transcript_path(self.pane()))


class OtherRuntimeUnchangedTests(unittest.TestCase):
    """claude / pi 仍按原规则定位、单文件读取，缓存也不跟着 Codex 变。"""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CLAUDE_PROJECTS': self.tmp.name,
                                                      'TOWER_PI_SESSIONS': self.tmp.name}))
        self.enterContext(mock.patch.dict(tr._TP, clear=True))

    def test_claude_path_rule_unchanged(self):
        path = Path(self.tmp.name) / 'proj' / (SID + '.jsonl')
        path.parent.mkdir(parents=True)
        path.write_text('')
        self.assertEqual(tr.transcript_path(dict(sid=SID, agent='claude')), str(path))
        self.assertIsNone(tr.chain(str(path)))  # 非 Codex rollout 不走段落链

    def test_pi_path_rule_unchanged(self):
        path = Path(self.tmp.name) / 'proj' / ('2026-11-15T10-00-00_' + SID + '.jsonl')
        path.parent.mkdir(parents=True)
        path.write_text('')
        self.assertEqual(tr.transcript_path(dict(sid=SID, agent='pi')), str(path))
        self.assertIsNone(tr.chain(str(path)))


class NarrowScanTests(unittest.TestCase):
    """候选按文件名收窄：几百个无关段不许逐个读 header。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name) / 'sess'
        self.day = self.base / '2026' / '11' / '15'
        self.day.mkdir(parents=True, exist_ok=True)
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CODEX_SESSIONS': str(self.base)}))
        self.enterContext(mock.patch.dict(tr._TP, clear=True))
        meta_mod._META.clear()
        self.addCleanup(meta_mod._META.clear)

    def make(self, name, sid=SID, mtime=None):
        path = self.day / name
        path.write_text('{"type":"session_meta","payload":{"id":"%s"}}\n' % sid)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def test_active_reads_headers_only_for_matching_sid(self):
        for i in range(400):
            (self.day / f'rollout-{i:04d}-{OTHER}.jsonl').write_text('')
        mine = self.make(FORKED, mtime=2000)
        with mock.patch.object(meta_mod, 'read_meta', wraps=meta_mod.read_meta) as spy:
            got = lin.active(str(self.base), SID)
        self.assertEqual(got, str(mine.resolve()))
        self.assertEqual(spy.call_count, 1, '400 个无关段一个 header 都不该读')

    def test_meta_cache_is_lru_not_cleared(self):
        with mock.patch.object(meta_mod, 'read_meta', wraps=meta_mod.read_meta) as spy:
            for i in range(meta_mod.META_N):
                (self.day / f'f{i}.jsonl').write_text('')
                lin.meta(str(self.day / f'f{i}.jsonl'))
            before = spy.call_count
            for i in range(meta_mod.META_N // 2, meta_mod.META_N):  # 表满后最近用过的一半必须还在缓存里
                lin.meta(str(self.day / f'f{i}.jsonl'))
        self.assertEqual(spy.call_count, before, '热条目不该因表满被整体清空重读')


class DefaultTtlTests(unittest.TestCase):
    """默认 2 秒 TTL：不配置环境变量时，新 fork 也必须在 2 秒内被发现。"""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CODEX_SESSIONS': self.tmp.name}, clear=False))
        os.environ.pop('TOWER_TRANSCRIPT_TTL', None)
        self.enterContext(mock.patch.dict(tr._TP, clear=True))

    def test_default_ttl_is_two_seconds(self):
        self.assertEqual(tr._ttl(), 2.0)

    def test_fork_found_within_default_ttl(self):
        now = [1000.0]
        self.enterContext(mock.patch.object(loc.time, 'monotonic', side_effect=lambda: now[0]))
        old = Path(self.tmp.name) / '2026/11/15' / OLD
        old.parent.mkdir(parents=True)
        old.write_text('')
        pane = dict(sid=SID, agent='codex')
        self.assertEqual(tr.transcript_path(pane), str(old.resolve()))
        forked = Path(self.tmp.name) / '2026/11/15' / FORKED
        forked.write_text('')
        self.assertEqual(tr.transcript_path(pane), str(old.resolve()), 'TTL 内不该重扫目录')
        now[0] += 2.1
        self.assertEqual(tr.transcript_path(pane), str(forked.resolve()))


class MissingFileToleranceTests(unittest.TestCase):
    """候选被删、stat 报错都不能让整条链路挂。"""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CODEX_SESSIONS': self.tmp.name}))
        self.enterContext(mock.patch.dict(tr._TP, clear=True))

    def test_deleted_cached_path_rebuilds(self):
        path = Path(self.tmp.name) / '2026/11/15' / OLD
        path.parent.mkdir(parents=True)
        path.write_text('')
        pane = dict(sid=SID, agent='codex')
        self.assertEqual(tr.transcript_path(pane), str(path.resolve()))
        path.unlink()
        self.assertIsNone(tr.transcript_path(pane))

    def test_stat_error_skips_candidate(self):
        good = Path(self.tmp.name) / '2026/11/15' / FORKED
        good.parent.mkdir(parents=True)
        good.write_text('')
        bad = good.parent / OLD
        bad.write_text('')
        real_stat = os.stat

        def flaky(p):
            if str(p).endswith(OLD):
                raise OSError('作废候选')
            return real_stat(p)
        with mock.patch.object(loc.os, 'stat', side_effect=flaky):
            self.assertEqual(tr.transcript_path(dict(sid=SID, agent='codex')), str(good.resolve()))
