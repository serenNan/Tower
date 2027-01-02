"""v2 CLI dispatch/output tests: mock native execution, retain main's coverage."""
import io
import json
import tempfile
import time
import unittest
from contextlib import redirect_stderr,redirect_stdout
from pathlib import Path
from unittest.mock import Mock,patch

from tower_app.remote_test import admission,client,execution,policy,protocol
from tower_app.remote_test.__main__ import main
from tower_app.remote_test.service import WindowsService as ControlledService


def call(argv):
    out,err=io.StringIO(),io.StringIO()
    with redirect_stdout(out),redirect_stderr(err):
        try:code=main(argv)
        except SystemExit as error:code=error.code
    return code,out.getvalue(),err.getvalue()


def reserved_service(root):
    store=admission.Admission(root,boot='test',tick=lambda:100)
    policy.heartbeat(root,'gui',boot='test',tick=100)
    policy.update(root,enabled=True)
    service=ControlledService.__new__(ControlledService)
    service.root=root;service.registry=root;service.store=store
    manifest={'project_id':'test','profile_id':'test','profile_revision':1,'test':'tests/x.py','files':[]}
    from tower_app.remote_test.manifest import digest
    now=time.time()
    request={'request_id':protocol.new_request_id(),'manifest':manifest,'identity_digest':digest(manifest),
             'content_digest':'b'*64,'archive_digest':'c'*64,'project_id':'test','profile_id':'test',
             'profile_revision':1,'test':'tests/x.py','timeout':300,
             'reserve_send_at_utc':now,'reserve_not_after_utc':now+60}
    record=store.reserve(request,now=now)
    owned=Path(record['upload_path']);owned.write_bytes(b'archive')
    return service,record,owned


class LocalActionTests(unittest.TestCase):
    def setUp(self):
        self.service=Mock()
        patcher=patch('tower_app.remote_test.service.WindowsService',return_value=self.service)
        self.factory=patcher.start();self.addCleanup(patcher.stop)

    def test_status(self):
        self.service.status.return_value={'enabled':False}
        code,out,_=call(['status'])
        self.assertEqual((code,json.loads(out)),(0,{'enabled':False}))
        self.service.status.assert_called_once_with(git_heads=True)

    def test_stop_passes_reason_and_wait(self):
        self.service.stop.return_value={'stopped':True}
        code,out,_=call(['stop','--reason','原因','--wait','1.5'])
        self.service.stop.assert_called_once_with(reason='原因',wait=1.5)
        self.assertEqual((code,json.loads(out)),(0,{'stopped':True}))

    def test_actions_limit_is_clamped(self):
        with patch.object(policy,'actions',return_value=[]) as actions:
            call(['actions','--limit','999']);call(['actions','--limit','0'])
        self.assertEqual([c.kwargs['limit'] for c in actions.call_args_list],[50,1])

    def test_gui_runs_gui_main(self):
        with patch('tower_app.remote_test.gui.main') as gui:
            self.assertEqual(call(['gui'])[0],0)
        gui.assert_called_once_with(minimized=False)

    def test_run_success_records_action_and_removes_archive(self):
        """v1 action-log assertion becomes v2 durable result + owned cleanup."""
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);service,record,owned=reserved_service(root)
            self.factory.return_value=service
            cache=service.store.state/'snapshots/test';cache.mkdir(parents=True);(cache/'x.py').write_text('pass')
            profile={'profile_id':'test','revision':1,'python':'approved'}
            result={'code':'test_failed','ran':True,'pytest_exit_code':3,'reason':'failed','elapsed_s':1.0}
            with patch('tower_app.remote_test.registry.profile',return_value=profile), \
                 patch('tower_app.remote_test.environment.verify',return_value={}), \
                 patch('tower_app.remote_test.storage.receive',return_value=cache), \
                 patch.object(execution,'execute',return_value=result) as run:
                service.execute(record['request_id'],record['token'],owned)
            code,out,_=call(['result','--request-id',record['request_id']])
            stored=json.loads(out)
            self.assertEqual(code,0)  # query transport succeeded; pytest itself failed
            self.assertEqual({k:stored[k] for k in result},result)
            self.assertEqual(stored['test'],'tests/x.py')
            run.assert_called_once();self.assertFalse(owned.exists())
            self.assertFalse((service.store.state/'runs'/record['request_id']).exists())

    def test_run_refused_when_switch_off_still_removes_archive(self):
        """After a valid reservation, stop refuses execution and cleans its archive."""
        with tempfile.TemporaryDirectory() as temp:
            service,record,owned=reserved_service(Path(temp))
            with patch.object(service,'status',return_value={'active':None}):service.stop(wait=0)
            with patch('tower_app.remote_test.storage.receive') as receive:
                result=service.execute(record['request_id'],record['token'],owned)
            self.assertEqual(result['code'],'cancelled');self.assertFalse(result['ran'])
            receive.assert_not_called();self.assertFalse(owned.exists())

    def test_legacy_run_cannot_touch_unowned_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            archive=Path(temp)/'other.zip';archive.write_bytes(b'keep')
            self.assertEqual(call(['run','tests.x','--archive',str(archive),'--digest','d'*64])[0],2)
            self.assertEqual(archive.read_bytes(),b'keep')
        self.factory.assert_not_called()


class RemoteActionTests(unittest.TestCase):
    def test_remote_prepare_and_status(self):
        """Preparation now emits install-plan; it never installs through CLI."""
        with patch('tower_app.remote_test.install_bundle.build',return_value={'dry_run':True}) as build, \
             patch.object(client,'status',return_value={'enabled':True}):
            self.assertEqual(json.loads(call(['remote','install-plan'])[1]),{'dry_run':True})
            self.assertEqual(json.loads(call(['remote','status'])[1]),{'enabled':True})
        build.assert_called_once_with()
        self.assertEqual(call(['remote','prepare'])[0],2)

    def test_remote_run_dispatches_and_maps_exit_code(self):
        manager=Mock()
        with patch('tower_app.remote_test.orchestrator.Manager',return_value=manager):
            manager.submit.return_value={'code':'accepted','request_id':'same-id'}
            for ok,code in [(True,'passed'),(False,'test_failed')]:
                manager.result.return_value={'ok':ok,'code':code,'request_id':'same-id'}
                actual,out,_=call(['remote','run','tests/x.py','--repo','/r','--source','a',
                                    '--source','b','--timeout','7','--wait'])
                self.assertEqual(actual,0 if ok else 1);self.assertEqual(json.loads(out)['code'],code)
            self.assertEqual(manager.submit.call_args.args,('/r','tests/x.py',['a','b'],[],[],7,None))
            self.assertTrue(all(c.args[0]=='same-id' for c in manager.result.call_args_list))
            self.assertEqual(manager.close.call_count,2)

    def test_remote_run_requires_test_and_source(self):
        """v2 requires target/repo/owner --wait, then manifest checks source completeness."""
        with patch('tower_app.remote_test.orchestrator.Manager') as factory:
            for argv in [['remote','run','tests/x.py'],['remote','run','--repo','/r','--wait'],
                         ['remote','run','tests/x.py','--repo','/r']]:
                code,_,err=call(argv);self.assertEqual(code,2)
                self.assertIn('显式 --repo、test 和 --wait',err)
        factory.return_value.submit.assert_not_called()

    def test_runtime_error_is_125(self):
        with patch.object(client,'stop',side_effect=RuntimeError('boom')):
            code,_,err=call(['remote','stop'])
        self.assertEqual(code,125);self.assertIn('远程测试失败：boom',err)


if __name__=='__main__':unittest.main()
