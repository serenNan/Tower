import ctypes as c
import unittest
from contextlib import nullcontext
from unittest.mock import Mock,patch
from tower_app.remote_test import winprocess
from tower_app.remote_test.winjob import ProcessInfo,StartupInfo,WinJob

class AtomicSpawnTests(unittest.TestCase):
    def native(self):
        native=Mock();native.k=Mock()
        def check(result):
            if not result:raise OSError('native API rejected')
            return result
        native.check.side_effect=check
        def initialize(buffer,count,flags,size):
            c.cast(size,c.POINTER(c.c_size_t))[0]=128
            return bool(buffer)
        native.k.InitializeProcThreadAttributeList.side_effect=initialize
        native.k.UpdateProcThreadAttribute.return_value=True
        def create(app,command,ps,ts,inherit,flags,env,cwd,startup,process):
            self.assertTrue(flags&0x4);self.assertTrue(flags&0x80000)
            info=c.cast(startup,c.POINTER(StartupInfo)).contents
            self.assertEqual(info.cb,c.sizeof(winprocess.StartupInfoEx))
            result=c.cast(process,c.POINTER(ProcessInfo)).contents
            result.process=22;result.thread=33
            return True
        native.k.CreateProcessW.side_effect=create
        return native
    def spawn(self,native):
        with patch.object(winprocess,'stdio',return_value=nullcontext()),patch.object(winprocess.c,'get_last_error',return_value=122,create=True):
            return winprocess.spawn_in_job(native,11,['python.exe'],'source',{},'log')
    def test_attribute_job_handle_precedes_suspended_bound_create(self):
        native=self.native()
        self.assertEqual(self.spawn(native),(22,33))
        calls=native.k.mock_calls;names=[call[0] for call in calls]
        self.assertLess(names.index('UpdateProcThreadAttribute'),names.index('CreateProcessW'))
        update=native.k.UpdateProcThreadAttribute.call_args.args
        self.assertEqual(update[2],0x2000D)
        self.assertEqual(c.cast(update[3],c.POINTER(c.c_void_p))[0],11)
        native.k.DeleteProcThreadAttributeList.assert_called_once()
    def test_attribute_initialization_or_update_failure_never_creates_child(self):
        for stage in ('initialize','update'):
            with self.subTest(stage=stage):
                native=self.native()
                if stage=='initialize':native.k.InitializeProcThreadAttributeList.side_effect=[False,False]
                else:native.k.UpdateProcThreadAttribute.return_value=False
                with self.assertRaises(OSError):self.spawn(native)
                native.k.CreateProcessW.assert_not_called()
    def test_legacy_manual_assign_api_is_not_a_production_fallback(self):
        api=Mock(spec=['create_job','set_cpu','set_memory','spawn_suspended','assign','stop','wait_empty','close'])
        api.create_job.return_value=11
        with WinJob(20,2048,api=api) as job:
            with self.assertRaises(OSError):job.spawn(['python'],'.',{},'log')
        api.spawn_suspended.assert_not_called();api.assign.assert_not_called()
    def test_limits_then_attribute_then_atomic_create_then_resume(self):
        native=self.native();native.create_job.return_value=11
        native.spawn_in_job.side_effect=lambda job,*args:winprocess.spawn_in_job(native,job,*args)
        with patch.object(winprocess,'stdio',return_value=nullcontext()),patch.object(winprocess.c,'get_last_error',return_value=122,create=True):
            with WinJob(20,2048,api=native) as job:job.spawn(['python.exe'],'source',{},'log')
        names=[call[0] for call in native.mock_calls]
        self.assertLess(names.index('set_cpu'),names.index('k.UpdateProcThreadAttribute'))
        self.assertLess(names.index('set_memory'),names.index('k.UpdateProcThreadAttribute'))
        self.assertLess(names.index('k.UpdateProcThreadAttribute'),names.index('k.CreateProcessW'))
        self.assertLess(names.index('k.CreateProcessW'),names.index('resume'))
        native.assign.assert_not_called();native.spawn_suspended.assert_not_called()
