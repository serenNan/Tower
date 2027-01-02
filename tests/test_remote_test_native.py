"""Windows 短测：不压力测试；文件均在执行器隔离的 TEMP。"""
import ctypes as c
import os
import sys
import tempfile
import time
import unittest
from ctypes import wintypes as w
from pathlib import Path

from tower_app.remote_test.winjob import WinJob


@unittest.skipUnless(os.name == "nt", "Windows 原生 Job Object 验证")
class NativeTests(unittest.TestCase):
    def test_real_job_limits_update_and_tree_termination(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            output = root / "child.log"
            with WinJob(20, 256) as job:
                code = ("import subprocess,sys,time; "
                        "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(10)']); "
                        "print(p.pid,flush=True); time.sleep(10)")
                job.spawn([sys.executable, "-c", code], root, os.environ.copy(), output)
                query = job.api.k.QueryInformationJobObject
                query.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p]
                query.restype = w.BOOL
                cpu = (w.DWORD * 2)()
                self.assertTrue(query(job.job, 15, c.byref(cpu), c.sizeof(cpu), None))
                self.assertEqual((cpu[0] & 5, cpu[1]), (5, 2000))
                before = job.cpu_time()
                self.assertGreaterEqual(before, 0.0)
                self.assertLess(before, 600.0)
                job.set_cpu(30)
                self.assertTrue(query(job.job, 15, c.byref(cpu), c.sizeof(cpu), None))
                self.assertEqual(cpu[1], 3000)
                deadline = time.monotonic() + 3
                while not output.read_text().strip() and time.monotonic() < deadline:
                    time.sleep(0.05)
                child_pid = int(output.read_text().strip())
                open_process = job.api.k.OpenProcess
                open_process.argtypes = [w.DWORD, w.BOOL, w.DWORD]
                open_process.restype = w.HANDLE
                child = open_process(0x100000, False, child_pid)  # SYNCHRONIZE
                self.assertTrue(child)
                try:
                    job.stop()
                    self.assertEqual(job.api.k.WaitForSingleObject(child, 3000), 0)
                finally:
                    job.api.close(child)
