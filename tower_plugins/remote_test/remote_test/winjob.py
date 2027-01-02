"""Windows 原生进程树限制；测试在加入 job 前保持 suspended。"""
import ctypes as c
import os
import subprocess
from ctypes import wintypes as w
from .winjob_evidence import UnconfirmedJob, capture


class BasicLimits(c.Structure):
    _fields_ = [("process_time", c.c_int64), ("job_time", c.c_int64),
                ("flags", w.DWORD), ("min_ws", c.c_size_t),
                ("max_ws", c.c_size_t), ("active_limit", w.DWORD),
                ("affinity", c.c_size_t), ("priority", w.DWORD),
                ("scheduling", w.DWORD)]


class ExtendedLimits(c.Structure):
    _fields_ = [("basic", BasicLimits), ("io", c.c_uint64 * 6),
                ("process_memory", c.c_size_t), ("job_memory", c.c_size_t),
                ("peak_process", c.c_size_t), ("peak_job", c.c_size_t)]


class CompletionPort(c.Structure):
    _fields_ = [('key', c.c_void_p), ('port', w.HANDLE)]


class JobAccounting(c.Structure):
    # JOBOBJECT_BASIC_ACCOUNTING_INFORMATION：4×LARGE_INTEGER + 4×DWORD。
    # cb 一律传 ctypes.sizeof()（跟 active_count 同口径），不写死字节数：
    # ctypes 在不同平台/字段链下的对齐宽度会让 sizeof 变。
    _fields_ = [('user', c.c_int64), ('kernel', c.c_int64),
                ('period_user', c.c_int64), ('period_kernel', c.c_int64),
                ('faults', w.DWORD), ('total', w.DWORD), ('active', w.DWORD),
                ('terminated', w.DWORD)]


class StartupInfo(c.Structure):
    _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR),
                ("desktop", w.LPWSTR), ("title", w.LPWSTR),
                ("x", w.DWORD), ("y", w.DWORD), ("xsize", w.DWORD),
                ("ysize", w.DWORD), ("xchars", w.DWORD), ("ychars", w.DWORD),
                ("fill", w.DWORD), ("flags", w.DWORD), ("show", w.WORD),
                ("reserved2_size", w.WORD), ("reserved2", c.c_void_p),
                ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE)]


class ProcessInfo(c.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE),
                ("pid", w.DWORD), ("tid", w.DWORD)]


class Native:
    def __init__(self):
        if os.name != "nt":
            raise OSError("CPU 硬限额只能在 Windows 上运行")
        self.k = c.WinDLL("kernel32", use_last_error=True)
        self.ports = {}
        signatures = {
            "CreateIoCompletionPort": ([w.HANDLE, w.HANDLE, c.c_size_t, w.DWORD], w.HANDLE),
            "GetQueuedCompletionStatus": ([w.HANDLE, c.POINTER(w.DWORD), c.POINTER(c.c_size_t),
                                           c.POINTER(c.c_void_p), w.DWORD], w.BOOL),
            "QueryInformationJobObject": ([w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.c_void_p], w.BOOL),
            "OpenJobObjectW": ([w.DWORD,w.BOOL,w.LPCWSTR],w.HANDLE),
            "CreateJobObjectW": ([c.c_void_p, w.LPCWSTR], w.HANDLE),
            "SetInformationJobObject": ([w.HANDLE, c.c_int, c.c_void_p, w.DWORD], w.BOOL),
            "AssignProcessToJobObject": ([w.HANDLE, w.HANDLE], w.BOOL),
            "ResumeThread": ([w.HANDLE], w.DWORD),
            "CloseHandle": ([w.HANDLE], w.BOOL),
            "TerminateJobObject": ([w.HANDLE, w.UINT], w.BOOL),
            "TerminateProcess": ([w.HANDLE, w.UINT], w.BOOL),
            "GetExitCodeProcess": ([w.HANDLE, c.POINTER(w.DWORD)], w.BOOL),
            "WaitForSingleObject": ([w.HANDLE, w.DWORD], w.DWORD),
            "CreateProcessW": ([w.LPCWSTR, w.LPWSTR, c.c_void_p, c.c_void_p,
                                w.BOOL, w.DWORD, c.c_void_p, w.LPCWSTR,
                                c.POINTER(StartupInfo), c.POINTER(ProcessInfo)], w.BOOL),
        }
        for name, (args, result) in signatures.items():
            fn = getattr(self.k, name)
            fn.argtypes, fn.restype = args, result

    @staticmethod
    def check(result):
        if not result:
            raise c.WinError(c.get_last_error())
        return result

    def create_job(self,name=None):
        c.set_last_error(0)
        job = self.check(self.k.CreateJobObjectW(None,name))
        if name and c.get_last_error()==183:
            self.k.CloseHandle(job)
            raise FileExistsError('named Job already exists; refusing reuse')
        port = None
        try:
            port = self.check(self.k.CreateIoCompletionPort(w.HANDLE(-1), None, 0, 1))
            info = CompletionPort(None, port)
            self.check(self.k.SetInformationJobObject(job, 7, c.byref(info), c.sizeof(info)))
            self.ports[job] = port
            return job
        except BaseException:
            if port:
                self.k.CloseHandle(port)
            self.k.CloseHandle(job)
            raise

    def open_job(self,name):
        handle=self.k.OpenJobObjectW(0x4|0x8,False,name)  # QUERY | TERMINATE
        if handle:
            return handle
        error=c.get_last_error()
        if error==2:  # ERROR_FILE_NOT_FOUND, not ACCESS_DENIED
            return None
        raise c.WinError(error)

    def set_cpu(self, job, rate):
        info = (w.DWORD * 2)(0x1 | 0x4, rate)  # ENABLE | HARD_CAP
        self.check(self.k.SetInformationJobObject(job, 15, c.byref(info), c.sizeof(info)))

    def set_memory(self, job, memory_mb):
        info = ExtendedLimits()
        info.basic.flags = 0x2000 | 0x200  # KILL_ON_JOB_CLOSE | JOB_MEMORY
        info.job_memory = memory_mb * 1024 * 1024
        self.check(self.k.SetInformationJobObject(job, 9, c.byref(info), c.sizeof(info)))

    def spawn_in_job(self,job,args,cwd,env,log):
        from .winprocess import spawn_in_job
        return spawn_in_job(self,job,args,cwd,env,log)

    def spawn_suspended(self, args, cwd, env, log):
        import msvcrt
        info, process = StartupInfo(), ProcessInfo()
        info.cb, info.flags = c.sizeof(info), 0x100  # STARTF_USESTDHANDLES
        pairs = sorted(env.items(), key=lambda item: item[0].upper())
        block = c.create_unicode_buffer("\0".join(f"{k}={v}" for k, v in pairs) + "\0\0")
        command = c.create_unicode_buffer(subprocess.list2cmdline(args))
        with open(log, "wb") as output, open(os.devnull, "rb") as null:
            handles = [msvcrt.get_osfhandle(f.fileno()) for f in (null, output)]
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            info.stdin, info.stdout, info.stderr = handles[0], handles[1], handles[1]
            flags = 0x4 | 0x400 | 0x8000000 | 0x4000  # suspended, Unicode, no window, low priority
            self.check(self.k.CreateProcessW(args[0], command, None, None, True,
                                            flags, block, str(cwd), c.byref(info), c.byref(process)))
        return process.process, process.thread

    def assign(self, job, process):
        self.check(self.k.AssignProcessToJobObject(job, process))

    def resume(self, thread):
        if self.k.ResumeThread(thread) == 0xffffffff:
            raise c.WinError(c.get_last_error())

    def poll(self, process):
        code = w.DWORD()
        self.check(self.k.GetExitCodeProcess(process, c.byref(code)))
        return None if code.value == 259 else code.value

    def terminate_process(self, process):
        self.check(self.k.TerminateProcess(process, 125))

    def stop(self, job):
        self.check(self.k.TerminateJobObject(job, 125))

    def memory_exceeded(self, job):
        message, key, overlapped = w.DWORD(), c.c_size_t(), c.c_void_p()
        exceeded = False
        for _ in range(256):
            if not self.k.GetQueuedCompletionStatus(self.ports[job], c.byref(message),
                    c.byref(key), c.byref(overlapped), 0):
                if c.get_last_error() == 258:
                    break
                raise c.WinError(c.get_last_error())
            exceeded = exceeded or message.value in (9, 10)
        return exceeded

    def active_count(self, job):
        info = JobAccounting()
        self.check(self.k.QueryInformationJobObject(job, 1, c.byref(info), c.sizeof(info), None))
        return info.active

    def cpu_time(self, job):
        """Job 内全部进程累计 CPU 秒数（TotalUserTime + TotalKernelTime，100ns 单位）。"""
        info = JobAccounting()
        self.check(self.k.QueryInformationJobObject(job, 1, c.byref(info), c.sizeof(info), None))
        return (info.user + info.kernel) / 1e7

    def wait_empty(self, job):
        import time
        deadline = time.monotonic() + 5
        while self.active_count(job):
            if time.monotonic() > deadline:
                raise OSError('Job 后代尚未清零')
            time.sleep(.05)

    def close(self, handle):
        port = self.ports.pop(handle, None)
        try:
            self.check(self.k.CloseHandle(handle))
        finally:
            if port:
                self.check(self.k.CloseHandle(port))

    def wait(self, process):
        if self.k.WaitForSingleObject(process, 5000) != 0:
            raise OSError("测试进程终止后未及时退出")


class WinJob:
    def __init__(self, percent, memory_mb, *, api=None, name=None):
        if type(percent) is not int or not 1 <= percent <= 100:
            raise ValueError("CPU 上限必须是 1–100 的整数")
        self.api, self.process = api or Native(), None
        self.descendants_confirmed = False
        self.job = self.api.create_job(name) if name else self.api.create_job()
        try:
            self.set_cpu(percent)
            self.api.set_memory(self.job, memory_mb)
        except BaseException:
            self.api.close(self.job)
            raise

    def set_cpu(self, percent):
        if type(percent) is not int or not 1 <= percent <= 100:
            raise ValueError("CPU 上限必须是 1–100 的整数")
        self.api.set_cpu(self.job, percent * 100)

    def spawn(self, args, cwd, env, log):
        spawn=getattr(self.api,'spawn_in_job',None)
        if not callable(spawn):
            raise OSError('atomic spawn_in_job API required; manual assignment disabled')
        self.process, thread = spawn(self.job,args,cwd,env,log)
        try:
            self.api.resume(thread)
        except BaseException:
            self.api.terminate_process(self.process)
            raise
        finally:
            self.api.close(thread)

    def poll(self):
        return self.api.poll(self.process)

    def cpu_time(self):
        return self.api.cpu_time(self.job)

    def stop(self):
        self.api.stop(self.job)

    def memory_exceeded(self):
        return self.api.memory_exceeded(self.job)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            try:
                self.api.stop(self.job)
                try:
                    self.api.wait_empty(self.job)
                    self.descendants_confirmed = True
                except OSError as exc:
                    try:
                        proof=capture(self.api,self.job)
                    except (OSError,AttributeError):
                        proof={'complete':False,'after_terminate':True,'members':[]}
                    raise UnconfirmedJob(str(exc),proof) from exc
            finally:
                self.api.close(self.job)  # KILL_ON_JOB_CLOSE even if confirmation fails
        finally:
            if self.process is not None:
                try:
                    self.api.wait(self.process)
                finally:
                    self.api.close(self.process)
