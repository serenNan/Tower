"""授权收尾只操作临时夹具，不接触真实 pane。"""
import hashlib
import json
import tempfile
import unittest
from tests.task_close_fixture import block_external_actions
from pathlib import Path
from unittest import mock
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
from tower_plugins.hub.ledger import task_close_finish as finish


class FinishTests(unittest.TestCase):
    def setUp(self):
        block_external_actions(self)

    def test_archive_terminated_and_cleanup_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            resource = root / 'scratch'
            resource.write_text('scratch')
            task = dict(id='E', pane='wTEST:p2', created='c', state='running')
            source = root / 'review.md'; source.write_text('用户终止，未解决。')
            manifest = dict(identity={k:task[k] for k in ('id','pane','created')},
                            outcome='terminated', user_words='关掉本会话',
                            review=dict(source=str(source)),
                            finish=dict(background=[], cleanup=[dict(path=str(resource),
                                sha256=hashlib.sha256(b'scratch').hexdigest(), authorized=True)]))
            finish.run(root, dict(tasks=[task]), task, manifest, lambda:None)
            finish.run(root, dict(tasks=[task]), task, manifest, lambda:None)
            self.assertFalse(resource.exists())
            files=list((root/'.local/close-line').glob('*.json'))
            self.assertEqual(len(files),1)
            self.assertEqual(json.loads(files[0].read_text())['outcome'],'terminated')

    def test_background_without_real_ownership_protocol_blocks_even_self_declared(self):
        parent = dict(id='K', pane='wTEST:p1', created='c')
        child = dict(id='E', pane='wTEST:p2', created='d', state='running',
                     kind='background', parent_identity=parent)
        manifest = dict(identity=parent, finish=dict(background=[child], cleanup=[]))
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as close:
                with self.assertRaisesRegex(ValueError, '后台.*可信'):
                    finish.run(Path(directory), dict(tasks=[parent, child]), parent, manifest, lambda: None)
            self.assertEqual(child['state'], 'running')

    def test_cleanup_rejects_changed_or_unauthorized_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve(); file=root/'kept'; file.write_text('work')
            for authorized in (False,True):
                manifest=dict(finish=dict(cleanup=[dict(path=str(file),sha256='wrong',authorized=authorized)]))
                with self.assertRaises(ValueError):
                    finish.run(root,dict(tasks=[]),{},manifest,lambda:None)
                self.assertEqual(file.read_text(),'work')

    def test_archive_conflict_preserves_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory); task=dict(id='E',pane='wTEST:p2',created='c')
            finish.archive(root,task,dict(outcome='terminated'))
            report=next((root/'.local/close-line').glob('*.json')); before=report.read_bytes()
            with self.assertRaisesRegex(ValueError,'冲突'):
                finish.archive(root,task,dict(outcome='completed'))
            self.assertEqual(report.read_bytes(),before)

    def test_archive_failure_preserves_cleanup_resource(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            resource = root / 'scratch'; resource.write_text('scratch')
            manifest = dict(finish=dict(cleanup=[dict(path=str(resource), authorized=True,
                sha256=hashlib.sha256(resource.read_bytes()).hexdigest())]))
            with mock.patch.object(finish, 'archive', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    finish.run(root, dict(tasks=[]), {}, manifest, lambda: None)
            self.assertTrue(resource.exists())

    def test_cleanup_never_removes_review_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / 'review'; source.write_text('evidence')
            manifest = dict(review=dict(source=str(source)), finish=dict(cleanup=[dict(
                path=str(source), authorized=True, sha256=hashlib.sha256(source.read_bytes()).hexdigest())]))
            with self.assertRaisesRegex(ValueError, '来源'):
                finish.cleanup({}, manifest, lambda: None)
            self.assertTrue(source.exists())

    def test_cleanup_protects_source_hardlink_and_case_alias(self):
        import os
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / 'Review.md'; source.write_text('evidence')
            alias = root / 'alias'; os.link(source, alias)
            for target in (alias, root / 'review.md'):
                if not target.exists():
                    continue  # 大小写敏感卷仍覆盖真实硬链接别名。
                manifest = dict(review=dict(source=str(source)), finish=dict(cleanup=[dict(
                    path=str(target), authorized=True, sha256=hashlib.sha256(target.read_bytes()).hexdigest())]))
                with self.subTest(target=target), self.assertRaisesRegex(ValueError, '来源'):
                    finish.cleanup({}, manifest, lambda: None)
                self.assertTrue(target.exists())

    def test_archive_binds_full_manifest_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); task = dict(id='E', pane='wTEST:p2', created='c')
            manifest = dict(mode='no-code', outcome='terminated', review=dict(no_code='诊断'))
            finish.archive(root, task, manifest)
            report = json.loads(next((root / '.local/close-line').glob('*.json')).read_text())
            self.assertEqual(report['manifest'], manifest)
            self.assertEqual(report['manifest_digest'], hashlib.sha256(json.dumps(
                manifest, sort_keys=True, ensure_ascii=False).encode()).hexdigest())

    def test_cleanup_never_removes_temp_git_work(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory).resolve(); (root/'.git').write_text('gitdir: fixture')
            work=root/'work'; work.write_text('saved work')
            manifest=dict(finish=dict(cleanup=[dict(path=str(work),authorized=True,
                            sha256=hashlib.sha256(work.read_bytes()).hexdigest())]))
            with self.assertRaisesRegex(ValueError,'Git 工作目录'):
                finish.cleanup({},manifest,lambda:None)
            self.assertTrue(work.exists())


class FlowFinishTests(unittest.TestCase):
    def setUp(self):
        block_external_actions(self)

    def test_failed_cleanup_retries_same_manifest_before_parent_pane(self):
        from tests.task_close_fixture import CloseFixture
        from tower_app import tasks
        import close_line
        import contextlib, io, os
        fixture = CloseFixture(); fixture.addCleanup = self.addCleanup; fixture.setUp()
        scratch = fixture.root / 'scratch'; scratch.write_text('scratch')
        fixture.manifest['finish'] = dict(cleanup=[dict(path=str(scratch), authorized=True,
            sha256=hashlib.sha256(scratch.read_bytes()).hexdigest())])
        fixture.save_manifest()
        def invoke():
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = tasks.main(fixture.argv())
            return code, output.getvalue()
        original = os.unlink
        def fail_once(path, *args, **kwargs):
            if path == scratch and not getattr(fail_once, 'failed', False):
                fail_once.failed = True
                raise OSError('busy')
            return original(path, *args, **kwargs)
        with mock.patch.dict(os.environ, fixture.env), \
             mock.patch.object(close_line.git, 'verify', return_value='已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_finish.os.unlink', fail_once), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane') as pane:
            code, out = invoke(); self.assertEqual(code, 4, out)
            pane.assert_not_called()
            self.assertEqual(json.loads(fixture.ledger.read_text())['tasks'][0]['state'], 'running')
            self.assertTrue(scratch.exists())
            code, out = invoke(); self.assertEqual(code, 0, out)
            self.assertFalse(scratch.exists()); pane.assert_called_once()
            code, out = invoke(); self.assertEqual(code, 0, out)
            pane.assert_called_once()

    def test_import_error_is_reported_before_closing_task(self):
        from tower_plugins.hub.ledger.task_close_flow import CloseFlow
        import close_line
        progress = dict(done=[])
        task = dict(id='K', pane='wTEST:p1', created='c', state='running')
        api = mock.Mock()
        flow = CloseFlow(api, Path('/unused'), dict(tasks=[task]), task, {}, 'K')
        with mock.patch.object(finish, 'run', side_effect=ImportError('missing dependency')):
            result = flow.run(progress)
        self.assertEqual(result['exit_code'], 4)
        self.assertIn('missing dependency', result['error'])
        self.assertEqual(task['state'], 'running')
