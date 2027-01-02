"""停放存档：uuid 目录内只许一份 handover.md，元信息是标准库可读写的 JSON 块。"""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.parking.park_store as ps


def meta(park_id='11111111-2222-3333-4444-555555555555', **over):
    base = {
        'schema': 1, 'id': park_id, 'created': '2026-11-13T10:00:00', 'stage': 'doc', 'generation': 'abc123def456',
        'task': {'id': 7, 'hub': 'work', 'space': 'w3J', 'company': '乙方', 'cat': 'fix', 'title': '货代规则修复', 'quadrant': 'q2'},
        'origin': {'pane': 'w3J:p1', 'terminal_id': 't1', 'workspace_id': 'w3J', 'session': 'sess-1',
                   'runtime': 'claude', 'model': 'opus', 'effort': 'medium', 'role': '未配置', 'cwd': '/repo/wt',
                   'branch': 'fix-x', 'worktree': '/repo/wt', 'parent_pane': 'w3J:p0', 'parent_session': 'sess-0',
                   'transcript': '/tmp/rec.jsonl'},
        'evidence': {'head': 'deadbeef', 'dirty': True, 'unmerged': 2, 'captured_at': '2026-11-13T09:59:00'},
    }
    base.update(over)
    return base


class ParkStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / 'parking'
        # 作业根一起绑：漏绑会让写作业的用例落到真仓库 .local/parking-jobs
        self._old = {k: os.environ.get(k) for k in ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS')}
        os.environ['TOWER_PARKING_ROOT'] = str(self.root)
        os.environ['TOWER_PARKING_JOBS'] = str(Path(self._tmp.name) / 'jobs')

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def write(self, m=None, body='## 目标\n读文档\n## 已做\n无\n'):
        m = m or meta()
        return ps.write(m, body)

    def test_new_id_is_uuid_and_never_repeats(self):
        ids = {ps.new_id() for _ in range(300)}
        self.assertEqual(len(ids), 300)
        for i in ids:
            self.assertRegex(i, r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')

    def test_write_then_load_round_trip(self):
        m = meta()
        path = self.write(m)
        self.assertEqual(path, self.root / m['id'] / 'handover.md')
        self.assertEqual({p.name for p in path.parent.iterdir()}, {'handover.md'})
        got, text, got_path = ps.load(m['id'])
        self.assertEqual(got, m)
        self.assertIn('## 目标', text)
        self.assertTrue(path.read_text(encoding='utf-8').startswith('# 原#7 货代规则修复 · 停放 ' + m['id'][:6]))

    def test_meta_block_is_std_lib_json(self):
        path = self.write()
        text = path.read_text(encoding='utf-8')
        block = re.search(r'<!-- session-parking-meta\n(.*?)\n-->', text, re.S)
        self.assertIsNotNone(block)
        self.assertEqual(json.loads(block.group(1))['id'], meta()['id'])

    def test_second_file_in_record_dir_is_rejected(self):
        path = self.write()
        (path.parent / 'notes.log').write_text('x', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '只能有一份 handover.md'):
            ps.load(meta()['id'])

    def test_id_must_match_dir_name(self):
        m = meta()
        path = self.write(m)
        other = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        path.rename(path.parent / 'handover.md')
        (self.root / other).mkdir()
        path.rename(self.root / other / 'handover.md')
        with self.assertRaisesRegex(ValueError, '目录名'):
            ps.load(other)

    def test_missing_required_key_is_named(self):
        m = meta()
        m['origin'].pop('cwd')
        with self.assertRaisesRegex(ValueError, 'cwd'):
            ps.write(m, '## 目标\nx\n')

    def test_unconfigured_role_is_valid(self):
        m = meta()
        m['origin']['role'] = '未配置'
        path = self.write(m)
        got, _, _ = ps.load(path.parent.name)
        self.assertEqual(got['origin']['role'], '未配置')

    def test_corrupt_json_is_rejected(self):
        d = self.root / meta()['id']
        d.mkdir(parents=True)
        (d / 'handover.md').write_text('# 原#7 x\n\n<!-- session-parking-meta\n{not json\n-->\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '元信息'):
            ps.load(meta()['id'])

    def test_missing_meta_block_is_rejected(self):
        d = self.root / meta()['id']
        d.mkdir(parents=True)
        (d / 'handover.md').write_text('# 随便写点\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '元信息'):
            ps.load(meta()['id'])

    def test_list_all_isolates_broken_record(self):
        good = self.write()
        broken = self.root / 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
        broken.mkdir()
        (broken / 'handover.md').write_text('没有元信息\n', encoding='utf-8')
        rows = ps.list_all()
        ids = {r['id'] for r in rows if not r.get('error')}
        self.assertEqual(ids, {meta()['id']})
        bad = [r for r in rows if r.get('error')]
        self.assertEqual(len(bad), 1)
        self.assertIn('元信息', bad[0]['error'])
        self.assertEqual(good.parent.name, meta()['id'])

    def test_default_roots_are_under_repo_local_without_env(self):
        """不依赖 env 的默认路径：必须是仓库根下的 .local/parking，不能落到 skills/ 里。"""
        old_root, old_jobs = os.environ.pop('TOWER_PARKING_ROOT', None), os.environ.pop('TOWER_PARKING_JOBS', None)
        try:
            repo = Path(ps.__file__).resolve().parents[2]
            if '/.claude/worktrees/' in str(repo):
                repo = Path(str(repo).split('/.claude/worktrees/')[0])
            self.assertEqual(ps.root(), repo / '.local' / 'parking')
            self.assertEqual(ps.jobs_root(), repo / '.local' / 'parking-jobs')
            self.assertTrue(str(ps.root()).endswith('/.local/parking'))
            self.assertNotIn('/skills/', str(ps.root()))
        finally:
            if old_root is not None:
                os.environ['TOWER_PARKING_ROOT'] = old_root
            if old_jobs is not None:
                os.environ['TOWER_PARKING_JOBS'] = old_jobs

    def test_meta_round_trip_keeps_awkward_strings(self):
        """标题/模型名带换行、-->、三引号、非 ASCII 都要原样往返（不能被块边界截断）。"""
        m = meta()
        m['task']['title'] = '带 --> 和\n换行 的标题 🚢'
        m['origin']['model'] = 'wb-local/workbuddy/deepseek-v4.1-flash'
        m['origin']['role'] = '""\'\' 引号'
        body = '## 目标\n有 --> 也要留着\n```\n代码块\n```\n'
        path = self.write(m, body)
        got, got_body, _ = ps.load(path.parent.name)
        self.assertEqual(got['task']['title'], m['task']['title'])
        self.assertEqual(got['origin']['model'], m['origin']['model'])
        self.assertEqual(got['origin']['role'], m['origin']['role'])
        self.assertEqual(got_body.strip(), body.strip())

    def test_oversized_document_is_refused_before_reading(self):
        path = self.write()
        path.write_text(path.read_text(encoding='utf-8') + ('x' * (ps.MAX_DOC_BYTES + 1)), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '太大'):
            ps.load(path.parent.name)

    def test_unknown_schema_is_refused(self):
        path = self.write()
        m = meta()
        m['schema'] = 2
        ps.write(m, '## 目标\nx\n') if False else None
        with self.assertRaisesRegex(ValueError, 'schema'):
            ps.write(m, '## 目标\nx\n')

    def test_symlinked_record_dir_is_refused(self):
        outside = Path(self._tmp.name) / 'outside'
        outside.mkdir()
        p = self.write()
        target = outside / 'handover.md'
        target.write_text(p.read_text(encoding='utf-8'), encoding='utf-8')
        (p.parent / 'handover.md').unlink()
        (p.parent / 'handover.md').symlink_to(target)
        with self.assertRaisesRegex(ValueError, '符号链接'):
            ps.load(meta()['id'])

    def test_symlinked_root_dir_is_refused(self):
        real = Path(self._tmp.name) / 'realroot'
        real.mkdir()
        link = Path(self._tmp.name) / 'linkroot'
        link.symlink_to(real, target_is_directory=True)
        os.environ['TOWER_PARKING_ROOT'] = str(link)
        with self.assertRaisesRegex(ValueError, '符号链接'):
            ps.record_dir(meta()['id'])

    def test_path_traversal_id_is_refused(self):
        for bad in ('../etc', 'x/../../y', '..', '', 'a' * 40):
            with self.assertRaises(ValueError):
                ps.record_dir(bad)

    def test_jobs_dir_is_separate_from_records(self):
        self.write()
        self.assertNotEqual(ps.jobs_root(), ps.root())
        self.assertFalse(str(ps.jobs_root()).startswith(str(ps.root()) + os.sep))

    def test_read_job_missing_is_empty_but_corrupt_raises(self):
        pid = '11111111-2222-3333-4444-555555555555'
        self.assertEqual(ps.read_job(pid), {})
        ps.write_job(pid, {'status': 'running'})
        self.assertEqual(ps.read_job(pid), {'status': 'running'})
        ps.job_path(pid).write_text('', encoding='utf-8')
        with self.assertRaises(ValueError):
            ps.read_job(pid)
        ps.job_path(pid).write_text('[1]', encoding='utf-8')
        with self.assertRaises(ValueError):
            ps.read_job(pid)

    def test_set_stage_corrupt_job_raises_before_touching_doc(self):
        pid = '11111111-2222-3333-4444-555555555555'
        self.write()
        ps.job_path(pid).parent.mkdir(parents=True, exist_ok=True)
        ps.job_path(pid).write_text('[1]', encoding='utf-8')
        before = ps.load(pid)[0]['stage']
        with self.assertRaises(ValueError):
            ps.set_stage(pid, 'verify')
        self.assertEqual(ps.load(pid)[0]['stage'], before)
        self.assertEqual(ps.job_path(pid).read_text(encoding='utf-8'), '[1]')

    def test_write_job_fsyncs_before_replace(self):
        pid = '11111111-2222-3333-4444-555555555555'
        calls = []
        real = os.fsync
        os.fsync = lambda fd: (calls.append(fd), real(fd))[1]
        try:
            ps.write_job(pid, {'status': 'running'})
        finally:
            os.fsync = real
        self.assertTrue(calls)


if __name__ == '__main__':
    unittest.main()
