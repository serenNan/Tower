"""同 boot 包含休眠的时钟与不可复用的进程身份。"""
import ctypes
import os
import subprocess
import time

def tick():
    if os.name == 'nt':
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetTickCount64.restype = ctypes.c_uint64
        return kernel.GetTickCount64() / 1000
    return time.clock_gettime(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC))

def boot_id():
    # 开机 UTC 以秒取整，在 Windows 用稳定的系统 BootId，而非墙钟推算。
    if os.name == 'nt':
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters') as key:
            return 'windows-' + str(winreg.QueryValueEx(key, 'BootId')[0])
    try:
        return open('/proc/sys/kernel/random/boot_id').read().strip()
    except FileNotFoundError:
        return subprocess.check_output(['sysctl', '-n', 'kern.boottime'], text=True).strip()

def process_identity(pid=None):
    pid = pid or os.getpid()
    if os.name == 'nt':
        from ctypes import wintypes as w
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        kernel.OpenProcess.restype = w.HANDLE
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            times = [ctypes.c_uint64() for _ in range(4)]
            kernel.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(ctypes.c_uint64)] * 4
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(v) for v in times)):
                return None
            return str(times[0].value)
        finally:
            kernel.CloseHandle.argtypes = [w.HANDLE]; kernel.CloseHandle(handle)
    try:
        return subprocess.check_output(['ps', '-o', 'lstart=', '-p', str(pid)], text=True).strip() or None
    except subprocess.CalledProcessError:
        return None

def process_evidence(pid):
    """无法打开/访问拒绝必须未知；只有原创建时间或已退出证据可用于回收。"""
    if os.name!='nt':
        return {'pid':pid,'created':process_identity(pid),'gone':False}
    from ctypes import wintypes as w
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];kernel.OpenProcess.restype=w.HANDLE
    kernel.CloseHandle.argtypes=[w.HANDLE]
    handle=kernel.OpenProcess(0x1000|0x100000,False,pid)
    if not handle:
        return {'pid':pid,'created':None,'gone':ctypes.get_last_error()==87}
    try:
        times=[ctypes.c_uint64() for _ in range(4)]
        kernel.GetProcessTimes.argtypes=[w.HANDLE]+[ctypes.POINTER(ctypes.c_uint64)]*4
        valid=kernel.GetProcessTimes(handle,*(ctypes.byref(v) for v in times))
        kernel.WaitForSingleObject.argtypes=[w.HANDLE,w.DWORD];kernel.WaitForSingleObject.restype=w.DWORD
        return {'pid':pid,'created':str(times[0].value) if valid else None,
                'gone':kernel.WaitForSingleObject(handle,0)==0}
    finally:
        kernel.CloseHandle(handle)

def identity_gone(member):
    if member.get('gone') is True:
        return True
    if not member.get('created'):
        return False
    current=process_evidence(member['pid'])
    return current['gone'] is True or (current['created'] is not None and current['created']!=member['created'])
