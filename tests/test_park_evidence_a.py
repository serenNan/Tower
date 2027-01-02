import json
import os
import time
from unittest.mock import patch
from tests.park_self_fixture import SelfFixture
import tower_app.features.sessions.session_evidence as pe
import tower_plugins.parking.park_record as park_record


class EvidenceATest(SelfFixture):
    def test_cut_all_runtimes_paired_and_unpaired(self):
        rows = {'pi': [{'type': 'model_change'}],
                'claude': [{'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'done'}]}}],
                'codex': [{'type': 'event_msg', 'payload': {'type': 'task_started', 'turn_id': 'a'}},
                          {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 'a'}}]}
        for runtime, events in rows.items():
            with self.subTest(runtime=runtime):
                self.assertIs(pe.background_running('', runtime, rows=events, cut=True), False)
        self.assertIs(pe.background_running('', 'codex', rows=rows['codex'][:1], cut=True), True)
        c = [{'type': 'user', 'message': {'content': [{'type': 'tool_result', 'tool_use_id': 'a',
               'content': 'Async agent launched'}]}}]
        self.assertIs(pe.background_running('', 'claude', rows=c, cut=True), True)
        self.assertEqual(pe.TAIL, 8 * 1024 * 1024)

    def test_mtime_threshold_both_readers(self):
        path = self.tmp / 'rec.jsonl'
        sub = self.tmp / 'rec/subagents'
        sub.mkdir(parents=True)
        child = sub / 'agent-a.jsonl'
        child.write_text('{}')
        for seconds, expected in ((299, True), (300, True), (301, False), (-1, True)):
            with patch('time.time', return_value=1000):
                os.utime(child, (1000 - seconds, 1000 - seconds))
                self.assertIs(pe._subagents_after(path, None), expected)
                self.assertIs(park_record.subagents_running(path, None), expected)
        with patch('os.path.getmtime', side_effect=OSError()):
            self.assertIsNone(pe._subagents_after(path, None))
            self.assertIsNone(park_record.subagents_running(path, None))

    def test_real_corrupt_line_refuses_but_cut_first_line_is_skipped(self):
        path = self.tmp / 'rec.jsonl'
        row = json.dumps({'type': 'model_change'}) + '\n'
        path.write_text('broken\n' + row)
        self.assertEqual(pe.check({'transcript': str(path), 'runtime': 'pi'})['verdict'], 'refuse')
        path.write_text('x' * 100 + '\n' + row)
        parsed, cut = pe._rows(path, 40)
        self.assertTrue(cut)
        self.assertIsNotNone(parsed)
