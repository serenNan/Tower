"""Canonical 回退标记、正文/旧页/图片同源与故障不回露物理旧支。"""
import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_mirror_codex_input import PANE, SID
import tower_plugins.ai_codex.history as history
import tower_app.features.web.core.mirror_transcript as transcript
import tower_app.features.web.chat.mirror_sessions as sessions
import tower_app.features.web.core.mirror_wait as mirror_wait


def item(text, ident='new', kind='agentMessage'):
    value = dict(type=kind, id=ident, text=text)
    if kind == 'userMessage':
        value['content'] = [dict(type='text', text=text)]
    return dict(turnId='turn', item=value, startedAtMs=1000)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, TOWER_CODEX_CANONICAL_DIR=self.tmp.name)
        self.env.start()
        history._CACHE.clear()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.env.stop)

    def test_marked_source_survives_reload_without_rollout(self):
        self.assertIsNone(history.source(PANE))
        history.mark(SID)
        importlib.reload(history)
        self.assertEqual(transcript.transcript_path(PANE), history.PREFIX + SID)
        history._file(SID).write_text('')
        self.assertEqual(transcript.transcript_path(PANE), history.PREFIX + SID)

    def test_canonical_messages_bypass_old_file_cache_and_last(self):
        history.mark(SID)
        path = transcript.transcript_path(PANE)
        with patch.object(history, '_load', return_value=history._parse(history.mirror_codex_items.records([item('SAFE')]))), patch.object(sessions.mc, 'get') as old:
            self.assertEqual(sessions.messages(path)[0][2], 'SAFE')
            self.assertEqual(sessions._last(path), 'SAFE')
        old.assert_not_called()

    def test_failure_preserves_only_same_revision_safe_cache(self):
        history.mark(SID)
        path = history.source(PANE)
        with patch.object(history, '_load', return_value=history._parse(history.mirror_codex_items.records([item('SAFE')]))):
            self.assertEqual(history.messages(path)[0][2], 'SAFE')
        with patch.object(history, '_load', side_effect=OSError()):
            self.assertEqual(history.messages(path, 600)[0][2], 'SAFE')
            history.mark(SID)
            self.assertIsNone(history.messages(path))

    def test_revision_changes_wait_token_and_old_page_never_falls_back(self):
        before = mirror_wait.token(PANE)
        history.mark(SID)
        self.assertNotEqual(mirror_wait.token(PANE), before)
        with patch.object(history, '_load', return_value=history._parse(history.mirror_codex_items.records([item('SAFE')]))):
            result = sessions._older(history.source(PANE), PANE, 'old-removed-id')
        self.assertEqual(result["msgs"], [])
        self.assertTrue(result["reload"])  # 回退使旧锚点失效，明确重载且不回露旧支。
        self.assertIn("error", result)

    def test_native_items_parse_images_and_tools_from_same_source(self):
        png = 'iVBORw0KGgo='
        rows = [item('hello', 'u', 'userMessage'), dict(item=dict(type='userMessage', id='image', content=[dict(type='image', url='data:image/png;base64,' + png)])),
                dict(item=dict(type='commandExecution', id='tool', command='printf safe', status='completed', exitCode=0, aggregatedOutput='SAFE')),
                item('done')]
        out = history._parse(history.mirror_codex_items.records(rows))
        self.assertTrue(any(m[4] for m in out))
        self.assertTrue(any(m[0] == 'tools' for m in out))
        self.assertTrue(any(m[2] == 'done' for m in out))

    def test_pagination_is_bounded_and_uses_exact_thread(self):
        history.mark(SID)
        class Client:
            def __init__(self, *args, **kwargs):
                self.calls, self.closed = [], False
            def _request(self, method, params):
                self.calls.append((method, params))
                return dict(data=[item('part' + str(len(self.calls)))], nextCursor='cursor' + str(len(self.calls)))
            def close(self):
                self.closed = True
        client = Client()
        with patch.object(history.rpc, 'Client', return_value=client):
            out = history.messages(history.source(PANE), 600)
        self.assertEqual(len(client.calls), 8)
        self.assertTrue(client.closed)
        self.assertTrue(all(p['threadId'] == SID and p['limit'] == 100 for _, p in client.calls))
        self.assertEqual(len(out), 8)

    def test_new_canonical_turn_appears_without_physical_file_change(self):
        history.mark(SID)
        path = history.source(PANE)
        one = history._parse(history.mirror_codex_items.records([item('SAFE')]))
        two = history._parse(history.mirror_codex_items.records([item('SAFE'), item('NEW', 'new2')]))
        with patch.object(history, '_load', side_effect=[one, two]), patch.object(history.time, 'monotonic', side_effect=[1, 3]):
            self.assertEqual(len(sessions.messages(path)), 1)
            self.assertEqual([m[2] for m in sessions.messages(path)], ['SAFE', 'NEW'])

    def test_feed_delta_carries_replacement_revision_and_removes_old_snapshot(self):
        import tower_app.features.web.chat.mirror_feed_delta as delta
        old = dict(tok='old', msgs=[dict(id='gone', html='REVERT_SENTINEL')], history_rev='')
        delta.pack(PANE['id'], old)
        history.mark(SID)
        new = dict(tok='new', msgs=[dict(id='safe', html='SAFE')], history_rev=history.revision(SID))
        update = delta.pack(PANE['id'], new, 'old')
        self.assertEqual(update['msgs'], new['msgs'])
        self.assertTrue(update['history_rev'])
        self.assertNotIn('REVERT_SENTINEL', json.dumps(update))

    def test_marked_list_summary_uses_canonical_latest_and_updated_time(self):
        history.mark(SID)
        pane = dict(PANE, updated_at=1792907473)
        out = history._parse(history.mirror_codex_items.records([item('CANONICAL LATEST')]))
        with patch.object(history, '_load', return_value=out):
            sessions._enrich([('Codex', [pane])])
        self.assertEqual(pane['sum'], 'CANONICAL LATEST')
        self.assertEqual(pane['mt'], 1792907473)
        self.assertTrue(pane['ago'])

    def test_native_local_image_rejects_special_file_before_open(self):
        import tower_plugins.ai_codex.items as items
        with patch.object(items.Path, 'stat', return_value=type('St', (), dict(st_size=0, st_mode=0o010000))()), patch.object(items.Path, 'open') as opened:
            rows = items._content([dict(type='localImage', path='/fake/fifo')], [100])
        self.assertEqual(rows, [])
        opened.assert_not_called()

    def test_failed_load_after_new_revert_cannot_return_previous_revision_cache(self):
        history.mark(SID)
        path = history.source(PANE)
        safe = history._parse(history.mirror_codex_items.records([item('OLD_BRANCH')]))
        with patch.object(history, '_load', return_value=safe):
            history.messages(path)
        def changed(*args):
            history.mark(SID)
            raise OSError('revert raced with read')
        with patch.object(history, '_load', side_effect=changed):
            self.assertIsNone(history.messages(path, 600))

    def test_canonical_reader_accepts_large_dataurl_under_its_bounded_cap(self):
        import struct
        from tests.test_mirror_codex_rpc import Socket, frame
        image = 'data:image/png;base64,' + 'A' * (3 * 1024 * 1024)
        response = json.dumps(dict(id=2, result=dict(data=[dict(item=dict(type='userMessage', id='image', content=[dict(type='image', url=image)]))], nextCursor=None))).encode()
        class FastSocket(Socket):
            def recv(self, n):
                out = bytes(self.data[:min(n, 65536)])
                del self.data[:len(out)]
                return out
        incoming = frame(dict(id=1, result={})) + b'\x81\x7f' + struct.pack('>Q', len(response)) + response
        sock = FastSocket(incoming)
        history.mark(SID)
        with patch.object(history.rpc.socket, 'socket', return_value=sock), patch.object(history.rpc.os, 'urandom', side_effect=lambda n: b'k' * n):
            result = history.messages(history.source(PANE))
        self.assertIsNotNone(result)
        self.assertTrue(result[0][4])
        self.assertTrue(sock.closed)

    def test_canonical_response_over_dedicated_cap_is_rejected_before_body(self):
        import struct
        from tests.test_mirror_codex_rpc import Socket, frame
        sock = Socket(frame(dict(id=1, result={})) + b'\x81\x7f' + struct.pack('>Q', 20 * 1024 * 1024 + 1))
        history.mark(SID)
        with patch.object(history.rpc.socket, 'socket', return_value=sock), patch.object(history.rpc.os, 'urandom', side_effect=lambda n: b'k' * n):
            self.assertIsNone(history.messages(history.source(PANE)))
        self.assertTrue(sock.closed)
