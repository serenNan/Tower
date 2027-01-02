"""受控 Job 生命周期；准备阶段与实际 resume 的 ran 分开记录。"""
import json
import os
import time
from pathlib import Path
from . import policy, runner
from .winjob import WinJob
from .winjob_evidence import UnconfirmedJob,job_name

CONTROL = {'cancelled','timeout','gui_lost','client_lost','resource_limit','limit_apply_failed'}
PENDING = object()  # 还没发布过任何值


class CpuMeter:
    """按墙钟差分 Job 累计 CPU 时间，换算整机占用率（与 Job CPU Rate Control 同口径）。"""

    def __init__(self, interval=1.0):
        self.interval, self.last = interval, None

    def due(self, now):
        """距上次采样是否已满 interval 秒（默认每秒最多一次）。"""
        return self.last is None or now - self.last[1] >= self.interval

    def sample(self, cpu_time, cores, now):
        """返回 0–100 整数；首次采样或数据无效返回 None。"""
        if cpu_time is None:
            return None
        previous, self.last = self.last, (cpu_time, now)
        if previous is None:
            return None
        spent, elapsed = cpu_time - previous[0], now - previous[1]
        if not cores or elapsed <= 0 or spent < 0:
            return None
        return min(100, max(0, round(spent / (elapsed * cores) * 100)))

def execute(store, record, source, profile, *, emit=lambda data: None):
    source=Path(source).resolve()
    rid=record['request_id']; request=record['request']; root=store.root
    run=source.parent; report=run/'report.json'; log=run/'output.log'
    env=run_environment(source,run,rid,request['test'])
    config=pytest_config(request,source,run,profile)
    args=[profile['python'], '-P','-s',str(Path(__file__).with_name('pytest_entry.py').resolve()),
          '-p','no:cacheprovider','--rootdir',str(source),'--confcutdir',str(source),
          '-c',str(config),'-q',runner.pytest_target(request['test'])]
    for plugin in profile.get('plugins',[]):
        args.extend(['-p',plugin if isinstance(plugin,str) else plugin['module']])
    name=job_name(rid)
    store.phase(rid,'launch_pending',ran=False,job_name=name)
    ran=False;job=None
    try:
        initial=policy.read(root)
        with WinJob(initial['cpu_percent'],2048,name=name) as job:
            latest=store.result(rid)
            code=store.guard(latest)
            if code:
                return {'code':code,'ran':False}
            store.phase(rid,'launch_pending',ran=None)
            job.spawn(args,source,env,log)
            ran=True
            store.phase(rid,'running',ran=True)
            outcome=monitor(store,rid,job,initial,log,emit)
        outcome.update(ran=ran,descendants_confirmed=True)
    except UnconfirmedJob as exc:
        return {'code':'runner_error','ran':ran,'reason':str(exc),
                'descendants_confirmed':False,'descendant_proof':exc.proof}
    except OSError as exc:
        return {'code':'runner_error' if ran else 'limit_apply_failed','ran':ran,'reason':str(exc),
                'descendants_confirmed':not ran or getattr(job,'descendants_confirmed',False) is True}
    if outcome['code'] in CONTROL or outcome['code']=='runner_error':
        return outcome
    from .reporting import classify
    try:
        if report.stat().st_size>16*1024*1024:
            raise ValueError('report exceeds 16 MiB')
        data=json.loads(report.read_text('utf-8'))
        if data.get('request_id')!=rid:
            raise ValueError('report request_id')
        result=classify(data,outcome['pytest_exit_code'],target=runner.pytest_target(request['test']))
        outcome.update(result)
        outcome['report']=data
    except (OSError,ValueError,TypeError,AttributeError,KeyError) as exc:
        outcome.update(code='report_invalid',reason=str(exc))
    return outcome

def run_environment(source,run,rid,test):
    env=runner.environment(run/'home')
    package=__package__
    env.update(PYTHONSAFEPATH='1', PYTHONPATH=os.pathsep.join((str(source),str(Path(__file__).resolve().parents[len(package.split('.'))]))),
               TOWER_REMOTE_TEST_REPORT=str(run/'report.json'), TOWER_REMOTE_TEST_REQUEST_ID=rid,
               TOWER_REMOTE_TEST_TARGET=runner.pytest_target(test))
    return env


def pytest_config(request,source,run,profile):
    from .pytest_config import select
    if request['manifest'].get('transport')=='git':
        profile={k:v for k,v in profile.items() if k!='allowlists'}
        chosen=select(source,profile)
    else:
        chosen=select(source,profile,files=request['manifest'].get('config_set',[]))
    if chosen:
        return source/chosen
    empty=run/'empty-pytest.ini'
    empty.write_text('[pytest]\n',encoding='utf-8')
    return empty


def publish(store,rid,actual):
    """把采样值并进 admission 记录（不动 phase/ran）。"""
    try:
        store.note(rid,cpu_actual=actual)
    except (OSError,KeyError,ValueError):
        pass  # 采样只是观测值，写入失败不得影响运行/停止判定


def sample_cpu(store,rid,job,meter,shown):
    """每秒最多一次采样 + 最多一次写盘；值没变不写。"""
    now=time.monotonic()
    if not meter.due(now):
        return shown  # 节流窗口内：不读 Job、不抢 admission 锁
    read=getattr(job,'cpu_time',None)
    try:
        value=read() if callable(read) else None
    except Exception:
        value=None  # 观测值读失败不得中止 monitor
    actual=meter.sample(value,os.cpu_count(),now)
    if shown is PENDING or actual!=shown:
        publish(store,rid,actual)
        return actual
    return shown


def monitor(store,rid,job,initial,log,emit):
    position=0; cpu=initial['cpu_percent']; start=store.tick();sharing_failures=0
    meter=CpuMeter();shown=PENDING
    while True:
        if log.exists():
            with log.open('rb') as stream:
                stream.seek(position); chunk=stream.read(min(65536,max(0,10*1024*1024-position)))
            position+=len(chunk)
            if chunk:
                emit(chunk)
        try:
            record=store.snapshot(rid)
            control=store.guard(record)
            current=policy.read(store.root)
            sharing_failures=0
        except PermissionError:
            sharing_failures+=1
            if sharing_failures<3:
                time.sleep(.25);continue
            control='runner_error';current=initial
        except (OSError,ValueError):
            control='runner_error'; current=initial
        if control or (log.exists() and log.stat().st_size>10*1024*1024):
            job.stop()
            return {'code':control or 'runner_error','reason':control or 'log_limit',
                    'pytest_exit_code':None,'elapsed_s':store.tick()-start}
        if current['cpu_percent']!=cpu:
            try:
                job.set_cpu(current['cpu_percent']);cpu=current['cpu_percent']
            except OSError as exc:
                job.stop()
                return {'code':'limit_apply_failed','reason':str(exc),'pytest_exit_code':None}
        shown=sample_cpu(store,rid,job,meter,shown)
        memory=getattr(job,'memory_exceeded',lambda:False)()
        if memory is True:
            job.stop()
            return {'code':'resource_limit','reason':'job_memory_limit','pytest_exit_code':None}
        exit_code=job.poll()
        if exit_code is not None:
            if log.exists():
                with log.open('rb') as stream:
                    stream.seek(position); tail=stream.read(max(0,10*1024*1024-position))
                if tail:
                    emit(tail)
            return {'code':'completed','pytest_exit_code':exit_code,'elapsed_s':store.tick()-start}
        time.sleep(.25)
