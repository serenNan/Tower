import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from tower_app.remote_test import environment

class EnvironmentEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.python=self.root/'venvs'/'profile'/'python.exe'
        self.python.parent.mkdir(parents=True);self.python.write_bytes(b'python')
        self.binary=self.root/'Office'/'soffice.exe';self.binary.parent.mkdir();self.binary.write_bytes(b'approved-tool')
        self.profile={'python':str(self.python),'dependencies':{},'plugins':[],
                      'tools':{'office':'approved-1.2.3'},
                      'tool_checks':{'office':{'path':str(self.binary),'sha256':hashlib.sha256(self.binary.read_bytes()).hexdigest()}}}
    def verify(self):
        with patch.object(environment,'AI_TOOLS',self.root,create=True):return environment.verify(self.profile)
    def test_approved_binary_hash_binds_version_without_running_tool(self):
        result=Mock(stdout=json.dumps({'versions':{'pytest':'9.0'},'python':'3.12'}))
        with patch.object(environment.subprocess,'run',return_value=result) as run:
            facts=self.verify()
        self.assertEqual(run.call_count,1)
        self.assertEqual(run.call_args.args[0][0],str(self.python))
        self.assertEqual(facts['tools']['office'],'approved-1.2.3')
        self.assertEqual(facts['tool_evidence']['office']['method'],'approved_sha256')
    def test_legacy_version_args_without_readonly_evidence_rejects_before_any_process(self):
        self.profile['tool_checks']['office'].pop('sha256')
        self.profile['tool_checks']['office']['version_args']=['--version']
        with patch.object(environment.subprocess,'run') as run:
            with self.assertRaisesRegex(ValueError,'sha256'):self.verify()
        run.assert_not_called()
    def test_tampered_binary_rejected_and_probe_never_runs(self):
        self.binary.write_bytes(b'changed')
        with patch.object(environment.subprocess,'run') as run:
            with self.assertRaisesRegex(ValueError,'sha256'):self.verify()
        run.assert_not_called()
    def test_python_probe_uses_distribution_metadata_without_plugin_imports(self):
        self.assertNotIn('find_spec',environment.PROBE)
        self.assertNotIn('import_module',environment.PROBE)

    def test_metadata_probe_cannot_inherit_main_control_stdin(self):
        result=Mock(stdout=json.dumps({'versions':{'pytest':'9.2.0'},'python':'3.12.10'}))
        with patch.object(environment.subprocess,'run',return_value=result) as run:
            self.verify()
        self.assertIs(run.call_args.kwargs.get('stdin'),environment.subprocess.DEVNULL)

    def test_wire_stays_open_across_probe_until_explicit_client_eof(self):
        import io,queue,threading
        from tower_app.remote_test import wire,wire_frames,protocol
        frames=queue.Queue();source=Mock();source.readline.side_effect=lambda size:frames.get(timeout=1)
        probed=threading.Event();heartbeat=threading.Event();release=threading.Event();lost=threading.Event()
        errors=[];verify=self.verify
        class Service:
            def reserve(self,request):return {'code':'accepted','token':'opaque'}
            def execute(self,rid,token,archive):
                verify();release.wait(1)
                return protocol.envelope(rid,'cancelled',ran=False)
            def heartbeat(self,rid,token,seq):heartbeat.set()
            def channel_lost(self,rid,token):lost.set()
        def metadata(*args,**kwargs):
            # Model the observed Windows EOF only when a child inherits channel stdin.
            if kwargs.get('stdin')!=environment.subprocess.DEVNULL:frames.put('')
            probed.set()
            return Mock(stdout=json.dumps({'versions':{'pytest':'9.2.0'},'python':'3.12.10'}))
        def serve():
            try:wire.channel(Service(),source,io.StringIO())
            except Exception as error:errors.append(error)
        request={key:'x' for key in wire_frames.REQUEST_FIELDS}
        request.update(request_id='same-id',manifest={},timeout=30)
        with patch.object(environment.subprocess,'run',side_effect=metadata):
            thread=threading.Thread(target=serve);thread.start()
            frames.put(wire_frames.encode({'action':'reserve','request':request}))
            frames.put(wire_frames.encode({'action':'execute','request_id':'same-id','token':'opaque','archive':'owned'}))
            alive=False
            try:
                self.assertTrue(probed.wait(1))
                frames.put(wire_frames.encode({'action':'heartbeat','request_id':'same-id','token':'opaque','seq':1}))
                alive=heartbeat.wait(.05) and not lost.is_set() and thread.is_alive()
            finally:
                release.set();frames.put('');thread.join(1)
        self.assertTrue(alive,'metadata child stole the live control channel before heartbeat')
        self.assertEqual(errors,[])
        self.assertTrue(lost.is_set())
