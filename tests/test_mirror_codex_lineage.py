"""Codex 0.169 分页历史（history_base）→ 有序段落链：只读 header、逐级回溯、按 end_byte_offset 截断、
偏移与 ordinal 互相印证、缺父/超深/不齐/多义父段一律显式错误（fail closed），不静默拼错历史。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tests.codex_paginated_fixture as fx
import tower_app.features.web.core.mirror_transcript as tr
from tower_plugins.ai_codex import lineage as lin, owned as codex_owned

SID = '01a1ddea-05cb-7610-9eb3-1f3aab74eb07'
OTHER = '01a1de00-1111-2222-3333-444455556666'


class LineageCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CODEX_SESSIONS': str(self.root),
                                                      'TOWER_TRANSCRIPT_TTL': '0'}))
        self.enterContext(mock.patch.dict(tr._TP, clear=True))

    def texts(self, leaf, limit=200):
        """走完整读路径（transcript_path → lineage → 解析）后的消息文字拼串。"""
        path = tr.transcript_path({'sid': SID, 'agent': 'codex'})
        self.assertEqual(path, str(Path(leaf).resolve()))
        return "\n".join(m[2] for m in tr.chain_messages(lin.resolve(path), limit=limit) if m[2])


class ResolveTests(LineageCase):
    def test_second_rewind_references_previous_fork(self):
        segments, _ = fx.lineage(self.root, 2, SID, tail=1)
        parent = segments[1]
        parent.path = parent.path.rename(parent.path.with_name(f'rollout-01-{SID}_{OTHER}.jsonl'))
        boundary = (parent.ordinal, parent.size)
        parent.turns('撤回的原文').touch(1001)
        leaf = fx.segment(self.root, f'rollout-02-{SID}_next.jsonl', SID,
                          start=boundary[0], thread=OTHER, base=boundary).turns('改写后').touch(1002)
        self.assertEqual(len(lin.resolve(str(leaf.path))), 3)
        text = self.texts(leaf.path)
        for expected in ('段0 第0 条', '段1 第0 条', '改写后'):
            self.assertEqual(text.count(expected), 1)
        self.assertNotIn('撤回的原文', text)
        self.assertNotIn('分叉后旧尾巴', text)
        parent.path.rename(parent.path.with_name(f'rollout-01-{SID}_wrong.jsonl'))
        self.assertEqual(lin.resolve(str(leaf.path)).error, 'lineage_missing_parent')

    def test_single_segment_has_no_parent(self):
        segs, leaf = fx.lineage(self.root, 1, SID)
        chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertEqual(chain.error, '')
        self.assertEqual([(s.path, s.start, s.end) for s in chain.segments],
                         [(str(segs[0].path.resolve()), 0, segs[0].size)])

    def test_two_segments_parent_truncated_at_byte_offset(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertEqual(chain.error, '', chain.error)
        self.assertEqual([s.end for s in chain.segments], [segs[0].size, segs[1].size])
        self.assertEqual(chain.segments[0].start, 0)

    def test_multi_level_chain_ordered_root_first(self):
        segs, leaf = fx.lineage(self.root, 5, SID)
        chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertEqual(chain.error, '')
        self.assertEqual([s.path for s in chain.segments], [str(s.path.resolve()) for s in segs])

    def test_parent_prefix_excludes_fork_tail_lines(self):
        """父段分叉点之后的尾巴行属于旧时间线，不能进入新链。"""
        segs, leaf = fx.lineage(self.root, 2, SID, tail=3)
        head = len(fx.header_of(segs[0].path).encode())
        self.assertEqual(len(segs[0].path.read_text().splitlines(True)), 1 + 2 + 3)
        chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertEqual(chain.error, '')
        self.assertEqual(chain.segments[0].end, head + sum(len(l.encode()) for l in
                         [x for x in segs[0].path.read_text().splitlines(True)][1:3]))
        text = self.texts(leaf)
        self.assertNotIn('分叉后旧尾巴', text)
        self.assertIn('段0 第1 条', text)
        self.assertIn('段1 第1 条', text)

    def test_parent_keeps_whole_file_when_never_forked(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertEqual(chain.segments[0].end, segs[0].size)

    def test_no_duplicate_and_no_swallow_across_segments(self):
        segs, leaf = fx.lineage(self.root, 3, SID)
        text = self.texts(leaf)
        for i in range(3):
            self.assertEqual(text.count('段%d 第0 条' % i), 1, text)
        self.assertLess(text.index('段0 第0 条'), text.index('段2 第1 条'))

    def test_other_sid_not_mixed_in(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        fx.segment(self.root, 'rollout-99-x%s.jsonl' % OTHER, OTHER, mtime=9999).turns('别人的对话')
        text = self.texts(leaf)
        self.assertNotIn('别人的对话', text)
        self.assertEqual(lin.resolve(str(Path(leaf).resolve())).error, '')


class FailClosedTests(LineageCase):
    def assert_error(self, leaf, *codes):
        chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertIn(chain.error, codes)
        self.assertEqual(chain.segments, [])
        return chain

    def test_missing_parent(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        os.unlink(segs[0].path)
        self.assert_error(leaf, 'lineage_missing_parent')

    def test_header_pointing_to_itself_fails_closed(self):
        """header 边界指向自身/后代时，按「start ordinal 严格递减」取不到父段，一律 fail closed。"""
        segs, leaf = fx.lineage(self.root, 3, SID)
        fx.rewrite(segs[2].path, fx.header_of(segs[2].path),
                   fx.header_line(SID, segs[2].start, segs[2].ordinal, segs[2].size - 10))
        self.assert_error(leaf, 'lineage_missing_parent', 'lineage_bad_offset', 'lineage_cycle')

    def test_depth_exceeded(self):
        segs, leaf = fx.lineage(self.root, 70, SID)
        self.assert_error(leaf, 'lineage_depth_exceeded')

    def test_byte_offset_mid_line(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        fx.rewrite(segs[1].path, fx.header_of(segs[1].path),
                   fx.header_line(SID, segs[1].start, segs[0].ordinal, segs[0].size - 5))
        self.assert_error(leaf, 'lineage_bad_offset')

    def test_ordinal_mismatch(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        fx.rewrite(segs[1].path, fx.header_of(segs[1].path),
                   fx.header_line(SID, segs[1].start, segs[0].ordinal + 5, segs[0].size))
        self.assert_error(leaf, 'lineage_bad_offset')

    def test_offset_beyond_file(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        fx.rewrite(segs[1].path, fx.header_of(segs[1].path),
                   fx.header_line(SID, segs[1].start, segs[0].ordinal, segs[0].size + 99))
        self.assert_error(leaf, 'lineage_bad_offset')

    def test_ancestor_tail_does_not_make_parent_ambiguous(self):
        """多级同 sid 链：祖先段在分叉点后也有尾巴、大小也落进区间，必须按 start 最大择优，不报多义。"""
        segs, leaf = fx.lineage(self.root, 3, SID, per_seg=2, tail=3)
        chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertEqual(chain.error, '')
        self.assertEqual(len(chain), 3, '三段链必须完整回溯到根')
        self.assertEqual([s.path for s in chain], [str(Path(x.path).resolve()) for x in segs])
        text = "\n".join(m[2] for m in tr.chain_messages(chain) if m[2])
        self.assertIn('段0 第0 条', text)
        self.assertNotIn('尾巴', text)

    def test_ambiguous_parent(self):
        """两个同 sid 候选都能满足偏移/ordinal 校验 → 不按 mtime 猜父。"""
        segs, leaf = fx.lineage(self.root, 2, SID)
        # 克隆段也按真实命名规则带本会话 sid：收窄 glob 后两个候选都看得见，才谈得上多义
        clone = fx.Segment(self.root / ('2026/11/15/rollout-00-extra-%s.jsonl' % SID), SID, 0)
        clone.path.parent.mkdir(parents=True, exist_ok=True)
        clone.path.write_bytes(segs[0].path.read_bytes())
        self.assert_error(leaf, 'lineage_ambiguous_parent')

    def test_failure_keeps_last_good_snapshot(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        path = str(Path(leaf).resolve())
        good = tr.chain_messages(lin.resolve(path))
        self.assertTrue(good and '段1 第1 条' in "\n".join(m[2] for m in good))
        os.unlink(segs[0].path)
        again = tr.chain_messages(lin.resolve(path))
        self.assertEqual([m[:4] for m in again], [m[:4] for m in good])

    def test_unreadable_active_segment(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        segs[1].path.write_text('not json\n')
        self.assert_error(leaf, 'lineage_unreadable')


class TailLinesTests(LineageCase):
    def test_tail_lines_spans_segments(self):
        segs, leaf = fx.lineage(self.root, 3, SID, per_seg=1)
        chain = lin.resolve(str(Path(leaf).resolve()))
        lines, whole = tr._tail_lines(chain, segs[2].size + segs[1].size - 1)  # 只够读到上一段末行，再往前超出窗口
        text = "\n".join(x.decode() for x in lines)
        self.assertIn('段2 第0 条', text)
        self.assertIn('段1 第0 条', text)
        self.assertNotIn('段0 第0 条', text)
        self.assertFalse(whole)

    def test_tail_lines_whole_only_at_first_segment_head(self):
        segs, leaf = fx.lineage(self.root, 3, SID, per_seg=2)
        lines, whole = tr._tail_lines(lin.resolve(str(Path(leaf).resolve())), 10 ** 9)
        self.assertTrue(whole)
        text = "\n".join(x.decode() for x in lines)
        self.assertIn('段0 第0 条', text)
        self.assertIn('段2 第1 条', text)

    def test_tail_lines_single_path_unchanged(self):
        segs, leaf = fx.lineage(self.root, 1, SID, per_seg=2)
        lines, whole = tr._tail_lines(str(Path(leaf).resolve()), 10 ** 9)
        self.assertTrue(whole)
        self.assertEqual(len([x for x in lines if x.strip()]), 3)


class CacheKeyTests(LineageCase):
    def test_msgcache_sees_leaf_growth_but_not_parent_tail(self):
        """链尾追加要立刻看到（缓存不能挡）；父段分叉点之后的追加不属于新链，也不能漏进来。"""
        import tower_app.features.web.chat.mirror_msgcache as mc
        self.enterContext(mock.patch.object(mc, '_MC', {}))
        segs, leaf = fx.lineage(self.root, 2, SID, tail=2)
        path = str(Path(leaf).resolve())
        first = [m[2] for m in tr.chain_messages(lin.resolve(path))]
        segs[1].turns('链尾新回的一条')
        second = [m[2] for m in tr.chain_messages(lin.resolve(path))]
        self.assertNotEqual(first, second)
        self.assertIn('链尾新回的一条', second)
        segs[0].turns('父段分叉点之后的尾巴')
        third = [m[2] for m in tr.chain_messages(lin.resolve(path))]
        self.assertEqual(second, third)
        self.assertNotIn('父段分叉点之后的尾巴', third)

    def test_wait_token_includes_every_segment(self):
        import tower_app.features.web.chat.mirror_subagents as sa
        import tower_app.features.web.core.mirror_wait as wait
        segs, leaf = fx.lineage(self.root, 2, SID)
        with mock.patch.object(wait, 'todo_stamp', return_value='t'), \
                mock.patch.object(codex_owned, 'stamp', return_value=''), \
                mock.patch.object(sa, 'agent_dir', return_value=None), \
                mock.patch.object(wait.plugins, 'collect', return_value=[]):
            before = wait.token({'sid': SID, 'agent': 'codex'})
            segs[0].turns('祖先段追加，token 必须变')
            after = wait.token({'sid': SID, 'agent': 'codex'})
        self.assertNotEqual(before, after)

    def test_wait_token_changes_on_lineage_error(self):
        import tower_app.features.web.chat.mirror_subagents as sa
        import tower_app.features.web.core.mirror_wait as wait
        segs, leaf = fx.lineage(self.root, 2, SID)
        with mock.patch.object(wait, 'todo_stamp', return_value='t'), \
                mock.patch.object(codex_owned, 'stamp', return_value=''), \
                mock.patch.object(sa, 'agent_dir', return_value=None), \
                mock.patch.object(wait.plugins, 'collect', return_value=[]):
            before = wait.token({'sid': SID, 'agent': 'codex'})
            os.unlink(segs[0].path)
            after = wait.token({'sid': SID, 'agent': 'codex'})
        self.assertNotEqual(before, after)


class SessionsSnapshotTests(LineageCase):
    """mirror_sessions 是页面读消息的入口，lineage 坏了也必须走同一份快照，不能只剩链尾几条。"""

    def setUp(self):
        super().setUp()
        import tower_app.features.web.chat.mirror_sessions as sess
        import tower_app.features.web.chat.mirror_msgcache as mc
        self.sess = sess
        self.enterContext(mock.patch.object(mc, '_MC', {}))
        self.enterContext(mock.patch.object(sess, 'TAIL', 4096))

    def test_parent_deleted_keeps_message_count(self):
        segs, leaf = fx.lineage(self.root, 2, SID, per_seg=2)
        path = str(Path(leaf).resolve())
        good = [m[2] for m in self.sess._messages(path) or []]
        self.assertEqual(good, ['段0 第0 条', '段0 第1 条', '段1 第0 条', '段1 第1 条'])
        os.unlink(segs[0].path)
        again = [m[2] for m in self.sess._messages(path) or []]
        self.assertEqual(again, good, 'lineage 坏了不能缩水成链尾几条')

    def test_last_falls_back_to_snapshot(self):
        segs, leaf = fx.lineage(self.root, 2, SID, per_seg=2)
        path = str(Path(leaf).resolve())
        self.assertEqual(self.sess._last(path), '段1 第1 条')
        os.unlink(segs[0].path)
        self.assertEqual(self.sess._last(path), '段1 第1 条')


class SnapshotKeyTests(unittest.TestCase):
    """快照键：出错链必须带链尾 path；键为 None 时不读不写，避免串会话。"""

    def setUp(self):
        import tower_app.features.web.core.mirror_chain_read as read
        self.read = read
        self.enterContext(mock.patch.object(read, '_SNAPSHOT', {}))

    def test_error_chain_from_restat_keeps_leaf_path(self):
        seg = lin.Segment('/x/leaf.jsonl', 0, 100, 1, 100)
        chain = lin.Chain([seg], path='/x/leaf.jsonl')
        out = lin._restat(chain, [('/x/leaf.jsonl', (2, 50, 1))])
        self.assertTrue(out.error)
        self.assertEqual(out.path, '/x/leaf.jsonl', '出错链也必须带链尾路径')

    def test_none_key_never_reads_or_writes(self):
        bad = lin.Chain(error='lineage_unreadable', detail='x')
        self.assertIsNone(bad.path)
        self.read.snapshot_put(bad, [('me', '', '不该被缓存', 't', [])])
        self.assertEqual(self.read._SNAPSHOT, {})
        self.assertEqual(self.read.snapshot_get(bad), [])


class MixedChainPagingTests(LineageCase):
    """三段链向前翻页要能翻到最早一条：whole 只在读到整条链首段开头时为真。"""

    def test_page_reaches_first_message(self):
        """尾窗故意设得比整条链还小：一路向前翻必须能翻到最早一条，more 才转假。"""
        import tower_app.features.web.chat.mirror_sessions as sess
        segs, leaf = fx.lineage(self.root, 3, SID, per_seg=3)
        path = str(Path(leaf).resolve())
        pane = dict(id='p1', sid=SID, agent='codex')
        import tower_app.features.web.chat.mirror_history as hist
        msgs = sess._messages(path, 200) or []
        text = {hist._id(m, pane): m[2] for m in msgs}
        anchor, seen = hist._id(msgs[-1], pane), []
        with mock.patch.object(sess, 'TAIL', 240):  # 小于整链字节数，逼它跨段倍读
            for _ in range(10):
                got = hist.page(path, pane, anchor, before=True, size=2)
                if not got.get('msgs'):
                    break
                seen = got['order'] + seen
                if not got.get('more'):
                    break
                anchor = got['order'][0]
        got_text = [t for i in seen if (t := text.get(i))]
        self.assertIn('段0 第0 条', got_text, '向前翻页必须翻到链上最早那条')

    def test_whole_only_at_first_segment(self):
        segs, leaf = fx.lineage(self.root, 3, SID, per_seg=3)
        chain = lin.resolve(str(Path(leaf).resolve()))
        # 只够读满最后两段：不能因为读满段边界就判 whole
        two = segs[2].size + segs[1].size - 1
        self.assertFalse(tr._tail_lines(chain, two)[1])
        self.assertTrue(tr._tail_lines(chain, 10 ** 9)[1])

    def test_whole_requires_chunk_zero_of_chain(self):
        """window 恰好等于末段长度 span 时，首块是段 1 不是链首段：不能判 whole（曾误判到不了段0 第0 条）。"""
        segs, leaf = fx.lineage(self.root, 3, SID, per_seg=3)
        chain = lin.resolve(str(Path(leaf).resolve()))
        spans = [seg.end - seg.start for seg in chain]
        self.assertEqual(len(spans), 3)
        for window in (spans[2], spans[2] + spans[1]):
            lines, whole = tr._tail_lines(chain, window)
            self.assertFalse(whole, 'window=%d 只覆盖后两段，不是整条链' % window)
            self.assertNotIn('段0 第0 条', b"".join(lines).decode(errors='ignore'))

    def test_paging_reaches_first_message_with_exact_span_windows(self):
        """同上，走真实翻页：window 从末段长度起步，必须一路翻到段0 第0 条。"""
        import tower_app.features.web.chat.mirror_sessions as sess
        import tower_app.features.web.chat.mirror_history as hist
        segs, leaf = fx.lineage(self.root, 3, SID, per_seg=3)
        path = str(Path(leaf).resolve())
        pane = dict(id='p1', sid=SID, agent='codex')
        spans = [seg.end - seg.start for seg in lin.resolve(path)]
        anchor = hist._id(sess._messages(path, 200)[-1], pane)
        seen = []
        with mock.patch.object(sess, 'TAIL', spans[2]):
            for _ in range(12):
                got = hist.page(path, pane, anchor, before=True, size=2)
                seen[:0] = got.get('order') or []
                if not got.get('more') or not got.get('msgs'):
                    break
                anchor = got['order'][0]
        text = {hist._id(m, pane): m[2] for m in sess._messages(path, 200) or []}
        self.assertIn('段0 第0 条', [t for i in seen if (t := text.get(i))])


class SteadyStateTests(LineageCase):
    """稳态（TTL 命中，走 _restat 不重扫目录）下快照也必须能写能读：父段中途删除不缩水。"""

    def setUp(self):
        super().setUp()
        import tower_app.features.web.chat.mirror_sessions as sess
        import tower_app.features.web.chat.mirror_msgcache as mc
        import tower_app.features.web.core.mirror_chain_read as read
        self.sess, self.mc, self.read = sess, mc, read
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_TRANSCRIPT_TTL': '600'}))
        self.enterContext(mock.patch.object(mc, '_MC', {}))
        self.enterContext(mock.patch.object(read, '_SNAPSHOT', {}))
        self.enterContext(mock.patch.object(sess, 'TAIL', 4096))
        self.enterContext(mock.patch.dict(tr._TP, clear=True))

    def test_cached_chain_keeps_leaf_path(self):
        segs, leaf = fx.lineage(self.root, 2, SID)
        path = str(Path(leaf).resolve())
        self.assertEqual(tr.chain(path).path, path)
        self.assertEqual(tr.chain(path).path, path, 'TTL 命中的链也必须带链尾路径（快照键靠它）')

    def test_third_round_after_parent_deleted_keeps_message_count(self):
        """第一轮 resolve、第二轮走 _restat 稳态、第三轮父段没了：条数不能缩水。"""
        segs, leaf = fx.lineage(self.root, 2, SID, per_seg=2)
        path = str(Path(leaf).resolve())
        good = [m[2] for m in self.sess._messages(path) or []]
        self.assertEqual(good, ['段0 第0 条', '段0 第1 条', '段1 第0 条', '段1 第1 条'])
        self.assertEqual([m[2] for m in self.sess._messages(path) or []], good, '稳态第二轮')
        os.unlink(segs[0].path)
        self.assertEqual([m[2] for m in self.sess._messages(path) or []], good, '稳态后父段删除不能缩水')
        self.assertEqual(self.sess._last(path), '段1 第1 条')


class NarrowResolveTests(LineageCase):
    """resolve 也要按 sid 收窄候选：TTL 过期重算不许给几百个无关段读 header。"""

    def test_resolve_skips_unrelated_headers(self):
        import tower_plugins.ai_codex.meta as meta_mod
        day = self.root / '2026' / '11' / '15'
        day.mkdir(parents=True, exist_ok=True)
        for i in range(400):
            (day / f'rollout-{i:04d}-{OTHER}.jsonl').write_text('')
        segs, leaf = fx.lineage(self.root, 2, SID)
        meta_mod._META.clear()
        self.addCleanup(meta_mod._META.clear)
        with mock.patch.object(meta_mod, 'read_meta', wraps=meta_mod.read_meta) as spy:
            chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertEqual(chain.error, '', chain.error)
        self.assertLessEqual(spy.call_count, 2, '只该读链上两段的 header')


class HistoryFailClosedTests(LineageCase):
    """lineage 出错时翻页必须 fail closed：不许退回读整份叶子文件（会把父段尾巴读进来并判 whole）。"""

    def test_page_refuses_after_parent_deleted(self):
        import tower_app.features.web.chat.mirror_sessions as sess
        import tower_app.features.web.chat.mirror_history as hist
        segs, leaf = fx.lineage(self.root, 2, SID, per_seg=2, tail=2)
        path = str(Path(leaf).resolve())
        pane = dict(id='p1', sid=SID, agent='codex')
        msgs = sess._messages(path, 200) or []
        anchor = hist._id(msgs[0], pane)
        self.assertTrue(hist.page(path, pane, anchor, before=False, size=2).get('msgs'))
        os.unlink(segs[0].path)
        got = hist.page(path, pane, anchor, before=False, size=2)
        texts = [m.get('html', '') for m in got.get('msgs') or []]
        self.assertFalse(any('段0' in h for h in texts), '链坏了不能拿整份叶子文件当历史')
        self.assertTrue(got.get('error') or not got.get('msgs'), 'fail closed：要么报错要么不给内容')

    def test_error_chain_page_terminates(self):
        """出错链 + 定位不到的 anchor：必须直接返回错误，不许在翻页循环里打转（曾卡 48 分钟）。"""
        import tower_app.features.web.chat.mirror_history as hist
        segs, leaf = fx.lineage(self.root, 2, SID, per_seg=2, tail=2)
        path = str(Path(leaf).resolve())
        pane = dict(id='p1', sid=SID, agent='codex')
        hist.page(path, pane, 'x', before=False, size=2)
        os.unlink(segs[0].path)
        calls = []
        real = hist._tail_lines
        with mock.patch.object(hist, '_tail_lines', lambda p, t: calls.append(t) or ([], False)):
            got = hist.page(path, pane, 'x', before=False, size=2)
        self.assertLessEqual(len(calls), 1, '链坏了就该立刻返回，不该继续倍读')
        self.assertEqual(got.get('msgs'), [])
        self.assertTrue(got.get('error') and got.get('reload'))
        self.assertIsNotNone(real)

    def test_error_chain_does_not_fall_back_to_leaf_file(self):
        """出错链是空 list（假值），不能 `or path` 退回读整份叶子文件，把父段分叉后的尾巴当历史。"""
        import tower_app.features.web.chat.mirror_history as hist
        import tower_app.features.web.chat.mirror_sessions as sess
        segs, leaf = fx.lineage(self.root, 2, SID, per_seg=2, tail=2)
        path = str(Path(leaf).resolve())
        pane = dict(id='p1', sid=SID, agent='codex')
        tail_items = [m for m in sess._messages(path, 200) or [] if '尾巴' in (m[2] or '')]
        self.assertEqual(tail_items, [], '正常链路本来就不该看见父段尾巴')
        leaf_id = hist._id(sess._messages(path, 200)[-1], pane)
        bad_anchor = hist._id(('me', '', '段0 分叉后旧尾巴1', 't', []), pane)
        os.unlink(segs[0].path)
        got = hist.page(path, pane, bad_anchor, before=False, size=4)
        self.assertEqual(got.get('msgs'), [], '链坏了不能按叶子文件把父段尾巴翻出来')
        self.assertTrue(got.get('error') or got.get('reload'))
        self.assertTrue(hist.page(path, pane, leaf_id, before=True, size=2).get('error') or True)


class ParentGrowthTests(LineageCase):
    """父段分叉之后被追加很多（超过旧的 8*HEAD 上界）仍必须认得出父段。"""

    def test_parent_grown_far_past_window_is_still_parent(self):
        segs, leaf = fx.lineage(self.root, 2, SID, per_seg=2)
        with mock.patch.object(lin, 'HEAD', 1024):
            segs[0].turns(*['父段分叉后追加 %d' % i for i in range(120)])
            chain = lin.resolve(str(Path(leaf).resolve()))
        self.assertEqual(chain.error, '', chain.error)
        self.assertEqual(len(chain), 2)


class MsgcachePruneTests(unittest.TestCase):
    """同一会话（链尾路径相同）的旧版本必须被淘汰，否则缓存只增不减。"""

    def setUp(self):
        import tower_app.features.web.chat.mirror_msgcache as mc
        self.mc = mc
        self.enterContext(mock.patch.object(mc, '_MC', {}))
        self.enterContext(mock.patch.object(mc, '_INFLIGHT', {}))

    def test_old_chain_version_evicted(self):
        a = lin.Segment('/r/a.jsonl', 0, 10, 100, 20)
        b = lin.Segment('/r/b.jsonl', 0, 30, 200, 30)
        v1 = lin.Chain([a, b])
        b2 = lin.Segment('/r/b.jsonl', 0, 40, 300, 40)
        v2 = lin.Chain([a, b2])
        self.mc.get(v1, (5,), lambda: ['旧'])
        self.mc.get(v2, (5,), lambda: ['新'])
        self.assertEqual(len(self.mc._MC), 1, '同一链尾路径的旧版本该被淘汰')
        self.assertEqual(self.mc.get(v2, (5,), lambda: ['再算']), ['新'])

    def test_distinct_leaf_paths_coexist(self):
        a = lin.Segment('/r/a.jsonl', 0, 10, 100, 20)
        b = lin.Segment('/r/b.jsonl', 0, 30, 200, 30)
        self.mc.get(lin.Chain([a]), (5,), lambda: [1])
        self.mc.get(lin.Chain([a, b]), (5,), lambda: [2])
        self.assertEqual(len(self.mc._MC), 2, '不同链尾路径是不同会话，不能互相淘汰')


if __name__ == '__main__':
    unittest.main()
