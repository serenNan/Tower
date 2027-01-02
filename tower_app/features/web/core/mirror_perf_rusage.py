"""mirror_perf_rusage.py — 直接向系统读进程的真实占用内存（phys_footprint，与活动监视器同口径），不起 footprint 命令。
footprint 会逐页清点，一个进程要 0.2 秒以上 CPU；这里几百个进程合计几毫秒。只读得到本用户的进程。"""
import ctypes
import struct


class _UsageV0(ctypes.Structure):  # sys/resource.h: struct rusage_info_v0
    _fields_ = [('uuid', ctypes.c_uint8 * 16)] + [(name, ctypes.c_uint64) for name in (
        'user_time', 'system_time', 'pkg_idle_wkups', 'interrupt_wkups', 'pageins', 'wired_size',
        'resident_size', 'phys_footprint', 'proc_start_abstime', 'proc_exit_abstime')]


def read_footprints(pids):
    """-> {pid: 字节}；已退出或无权读的 pid 不出现。系统库载入失败抛 OSError。"""
    lib, out = ctypes.CDLL('/usr/lib/libproc.dylib'), {}
    for pid in pids:
        usage = _UsageV0()
        if lib.proc_pid_rusage(pid, 0, ctypes.byref(usage)) == 0:
            out[pid] = usage.phys_footprint
    return out


def read_syscalls(pid):
    """进程启动到现在做过多少次系统调用；读不到给 None。空转的服务每秒次数很稳，有人来访就会多出一截。"""
    size = 96  # sys/proc_info.h: struct proc_taskinfo（6 个 uint64 + 12 个 int32），pti_syscalls_unix 是第 8 个 int32
    raw = ctypes.create_string_buffer(size)
    if ctypes.CDLL('/usr/lib/libproc.dylib').proc_pidinfo(pid, 4, ctypes.c_uint64(0), raw, size) != size:
        return None
    return struct.unpack('6Q12i', raw.raw)[13]
