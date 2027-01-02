"""终止Job后捕获完整成员身份；根PID消失不能证明后代清零。"""
import ctypes as c
from ctypes import wintypes as w
from . import lifetime

class UnconfirmedJob(OSError):
    def __init__(self,message,proof):
        super().__init__(message)
        self.proof=proof

def capture(native,job):
    maximum=1024
    class Members(c.Structure):
        _fields_=[('assigned',w.DWORD),('listed',w.DWORD),('ids',c.c_size_t*maximum)]
    info=Members()
    okay=native.k.QueryInformationJobObject(job,3,c.byref(info),c.sizeof(info),None)
    if not okay or info.assigned!=info.listed or info.listed>maximum:
        return {'after_terminate':True,'complete':False,'members':[]}
    members=[lifetime.process_evidence(int(info.ids[n])) for n in range(info.listed)]
    complete=all(member.get('created') is not None or member.get('gone') is True for member in members)
    return {'after_terminate':True,'complete':complete,'members':members}

def job_name(request_id):
    import re
    if not re.fullmatch(r'\d{1,16}-[0-9a-f-]{32,36}',request_id):
        raise ValueError('invalid job request id')
    return 'Global\\tower-rt-'+request_id

def recover_named(record,*,api=None):
    """仅已持久owned名字可重开；不存在据Job生命周期证明全部关联进程已终止。

    Microsoft: /windows/win32/procthread/job-objects (Managing Job Objects).
    Global跨会话仍受DACL；访问拒绝未知，不以根PID消失作证据。
    """
    name=record.get('job_name')
    if name!=job_name(record['request_id']):
        return {'confirmed':False,'proof':{}}
    try:
        if api is None:
            from .winjob import Native
            api=Native()
        handle=api.open_job(name)
        if handle is None:
            return {'confirmed':True,'proof':{'named_job_absent':True}}
        try:
            api.stop(handle)
            if api.active_count(handle)==0:
                return {'confirmed':True,'proof':{'active_processes':0}}
            return {'confirmed':False,'proof':capture(api,handle)}
        finally:
            api.close(handle)
    except OSError:
        return {'confirmed':False,'proof':{}}
