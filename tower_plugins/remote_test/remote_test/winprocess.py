"""Windows10+：CreateProcess时原子入已限额Job，消除创建/手工Assign间的强杀窗口。"""
import ctypes as c
import os
import subprocess
from contextlib import contextmanager
from ctypes import wintypes as w
from .winjob import StartupInfo,ProcessInfo

JOB_LIST=0x2000D  # WinBase.h ProcThreadAttributeValue(JobList=13,FALSE,TRUE,FALSE)
EXTENDED_STARTUPINFO_PRESENT=0x80000

class StartupInfoEx(c.Structure):
    _fields_=[('startup',StartupInfo),('attributes',c.c_void_p)]

class Attributes:
    def __init__(self,native,job):
        self.native=native;self.jobs=(w.HANDLE*1)(job);self.initialized=False
        signatures={
            'InitializeProcThreadAttributeList':([c.c_void_p,w.DWORD,w.DWORD,c.POINTER(c.c_size_t)],w.BOOL),
            'UpdateProcThreadAttribute':([c.c_void_p,w.DWORD,c.c_size_t,c.c_void_p,c.c_size_t,c.c_void_p,c.c_void_p],w.BOOL),
            'DeleteProcThreadAttributeList':([c.c_void_p],None)}
        try:
            for name,(args,result) in signatures.items():
                function=getattr(native.k,name);function.argtypes=args;function.restype=result
        except AttributeError as exc:
            raise OSError('Windows10+ atomic Job-list process creation required') from exc

    def __enter__(self):
        kernel=self.native.k;size=c.c_size_t()
        kernel.InitializeProcThreadAttributeList(None,1,0,c.byref(size))
        if c.get_last_error()!=122 or not 0<size.value<=1024*1024:
            raise OSError('Job attribute size query failed; child not created')
        self.buffer=c.create_string_buffer(size.value)
        self.native.check(kernel.InitializeProcThreadAttributeList(self.buffer,1,0,c.byref(size)))
        self.initialized=True
        try:
            self.native.check(kernel.UpdateProcThreadAttribute(self.buffer,0,JOB_LIST,
                c.byref(self.jobs),c.sizeof(self.jobs),None,None))
            return self
        except BaseException:
            self.__exit__(None,None,None)
            raise

    def __exit__(self,*_):
        if self.initialized:
            self.native.k.DeleteProcThreadAttributeList(self.buffer)
            self.initialized=False

@contextmanager
def stdio(info,log):
    import msvcrt
    with open(log,'wb') as output,open(os.devnull,'rb') as null:
        handles=[msvcrt.get_osfhandle(stream.fileno()) for stream in (null,output)]
        for handle in handles:os.set_handle_inheritable(handle,True)
        info.startup.stdin,info.startup.stdout,info.startup.stderr=handles[0],handles[1],handles[1]
        yield


def spawn_in_job(native,job,args,cwd,env,log):
    # 属性建立/校验成功前绝不调用CreateProcess；不支持时没有manual-Assign降级。
    with Attributes(native,job) as attributes:
        info=StartupInfoEx();process=ProcessInfo()
        info.startup.cb=c.sizeof(info);info.startup.flags=0x100
        info.attributes=c.cast(attributes.buffer,c.c_void_p)
        block=c.create_unicode_buffer('\0'.join(f'{k}={v}' for k,v in
              sorted(env.items(),key=lambda item:item[0].upper()))+'\0\0')
        command=c.create_unicode_buffer(subprocess.list2cmdline(args))
        flags=0x4|0x400|0x8000000|0x4000|EXTENDED_STARTUPINFO_PRESENT
        with stdio(info,log):
            native.check(native.k.CreateProcessW(args[0],command,None,None,True,flags,
                block,str(cwd),c.cast(c.byref(info),c.POINTER(StartupInfo)),c.byref(process)))
        return process.process,process.thread
