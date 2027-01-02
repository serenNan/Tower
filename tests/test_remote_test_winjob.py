import unittest
from unittest.mock import Mock,patch

from tower_app.remote_test.winjob import WinJob


class JobTests(unittest.TestCase):
    def api(self):
        api = Mock()
        api.create_job.return_value = 11
        api.spawn_in_job.return_value = (22, 33)
        return api

    def test_configures_limits_before_atomic_create_and_resume(self):
        api = self.api()
        with WinJob(20, 2048, api=api) as job:
            job.spawn(["python", "-m", "unittest", "tests.ok"], ".", {}, "log")
            names = [c[0] for c in api.mock_calls]
            self.assertLess(names.index("set_cpu"), names.index("spawn_in_job"))
            self.assertLess(names.index("spawn_in_job"), names.index("resume"))
        api.assign.assert_not_called()
        api.set_cpu.assert_called_once_with(11, 2000)
        api.close.assert_any_call(11)
        api.close.assert_any_call(22)
        api.close.assert_any_call(33)

    def test_atomic_creation_failure_never_resumes_or_creates_unbound_child(self):
        api = self.api()
        api.spawn_in_job.side_effect = OSError("job attribute denied")
        with WinJob(20, 2048, api=api) as job:
            with self.assertRaises(OSError):
                job.spawn(["python"], ".", {}, "log")
        api.resume.assert_not_called()
        api.terminate_process.assert_not_called()
        api.assign.assert_not_called()

    def test_invalid_cpu_never_calls_native_api(self):
        api = self.api()
        for value in [0, 101, True]:
            with self.assertRaises(ValueError):
                WinJob(value, 2048, api=api)
        api.create_job.assert_not_called()

    def test_configuration_failure_closes_job(self):
        api = self.api()
        api.set_memory.side_effect = OSError("cannot limit")
        with self.assertRaises(OSError):
            WinJob(20, 2048, api=api)
        api.close.assert_called_once_with(11)

    def test_failed_descendant_wait_captures_post_stop_evidence(self):
        from unittest.mock import patch
        from tower_app.remote_test.winjob_evidence import UnconfirmedJob
        api=self.api();api.wait_empty.side_effect=OSError('pending IO termination')
        proof={'complete':True,'after_terminate':True,'members':[{'pid':42,'created':'identity'}]}
        with patch('tower_app.remote_test.winjob.capture',return_value=proof) as capture:
            with self.assertRaises(UnconfirmedJob) as raised:
                with WinJob(20,2048,api=api) as job:
                    job.spawn(['python'],'.',{},'log')
        self.assertEqual(raised.exception.proof,proof)
        capture.assert_called_once_with(api,11)
        api.stop.assert_called_once_with(11);api.close.assert_any_call(11)

    def test_named_job_existing_collision_is_closed_and_rejected_before_limits(self):
        from tower_app.remote_test import winjob
        native=winjob.Native.__new__(winjob.Native);native.k=Mock();native.ports={}
        native.k.CreateJobObjectW.return_value=11
        with patch.object(winjob.c,'set_last_error',create=True),patch.object(winjob.c,'get_last_error',return_value=183,create=True):
            with self.assertRaises(FileExistsError):native.create_job('Global\\tower-rt-owned')
        native.k.CloseHandle.assert_called_once_with(11)
        native.k.SetInformationJobObject.assert_not_called()
