"""重测试入口：tower-test [--mac] [--solo] [--] <命令>

--solo 串行运行 Office / 真浏览器，排队超时返回 75。同类先来先跑，一个会话同时只跑一份。
个人会话跑 Tower 的 unittest / tests/run_all.py 会先送 Windows，过不了的才回本机（win_lane）；--mac 只在本机跑。

真浏览器一律用本机缓存的 Playwright headless shell（tests/tools/playwright_shell.mjs 解析）；
直接调日常 Chrome 且带独立 --headless 参数时拒跑，避免测试碰到用户日常浏览器。
"""
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

from tower_app.features.web.core import mirror_plugins
from .machine_tests.tower_machine_tests import budget, night_boost, priority

MAX_WORKERS = 2
LOAD_LIMIT = 20
LOG_LIMIT = 1024 * 1024
TIMEOUT_RC = 75
DAILY_CHROME_APP = '/Applications/Google Chrome.app'
HEADLESS_ARG = re.compile(r'^--headless(?:=\S*)?$')
ENV_ASSIGN = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
USAGE_RC = 2


class GateTimeout(RuntimeError):
    pass


def _is_pytest(argv):
    if Path(argv[0]).name == 'env' and len(argv) > 1:
        argv = argv[1:]
    return (Path(argv[0]).name in ('pytest', 'py.test')
            or (Path(argv[0]).name.startswith('python') and argv[1:3] == ['-m', 'pytest']))


def _cap(value, maximum):
    return str(maximum) if not value.isdigit() or int(value) > maximum else value


def clamp_workers(argv, maximum=MAX_WORKERS):
    if not any(Path(a).name in ('pytest', 'py.test') for a in argv[:3]):
        return argv
    out, i = [], 0
    while i < len(argv):
        arg = argv[i]
        if arg in ('-n', '--numprocesses') and i + 1 < len(argv):
            out += [arg, _cap(argv[i + 1], maximum)]
            i += 2
            continue
        match = re.fullmatch(r'(-n|--numprocesses=)(\S+)', arg)
        out.append(match.group(1) + _cap(match.group(2), maximum) if match else arg)
        i += 1
    return out


def wrap(argv, urgent=False):
    if urgent:  # 用户标了「急」：不进后台档，只排在界面之后
        return ['nice', '-n', '10', *argv]
    return ['taskpolicy', '-b', 'nice', '-n', '15', *argv]


def _command(argv, per_case, boosted, urgent=False):
    """普通路径原样包装、并发留给档位动态决定；提速只放开上限、不加 taskpolicy/nice。"""
    if boosted:
        return clamp_workers(argv, maximum=night_boost.MAX_UNTHROTTLED)
    return wrap(argv if per_case else clamp_workers(argv, maximum=1), urgent)


def daily_chrome_headless(argv):
    """直调日常 Chrome 可执行文件且带独立 --headless 参数时返回拒绝原因，否则 None。

    只看真实 argv：跳过 `env` 及其 `NAME=value` 前缀后判定，不解析 shell 字符串
    （`bash -c "…"` 整段不算），也不看参数值里的字样，宁可漏拦也不误伤正常命令。
    """
    argv = list(argv)
    while argv and Path(argv[0]).name == 'env':
        argv = argv[1:]
        while argv and ENV_ASSIGN.match(argv[0]):
            argv = argv[1:]
    if not argv:
        return None
    try:
        target = Path(argv[0]).resolve()
        root = Path(DAILY_CHROME_APP).resolve()
    except OSError:
        return None
    if target != root and root not in target.parents:
        return None
    if not any(HEADLESS_ARG.match(arg) for arg in argv[1:]):
        return None
    return ('tower-test 不接直调日常 Chrome 的 --headless 启动；'
            '改用 tests/tools/playwright_shell.mjs 解析出的专用 headless shell')


def release(fds):
    for fd in fds.values():
        os.close(fd)


def acquire(lock_dir, solo, max_wait, poll=2.0, loadavg=os.getloadavg, notify=lambda msg: None,
            per_case=False, wait=None):
    """Reserve all resources together; waiting commands never hold a partial bundle."""
    lock_dir = Path(lock_dir)
    deadline = time.monotonic() + max_wait
    previous = None
    wait = wait or priority.Wait()
    wait.gated = True
    try:
        while True:
            load = loadavg()[0]
            if per_case or load > LOAD_LIMIT:
                if budget.check_load(lock_dir, wait, load > LOAD_LIMIT):
                    return {}
                reason = f'Mac load {load:.0f} > {LOAD_LIMIT}'
            else:
                fds = budget.try_command(lock_dir, solo, wait)
                if fds is not None:
                    return fds
                reason = wait.reason or '本机额度或互斥资源已占用'
            if wait.since is not None:
                reason = wait.notice
            if reason != previous:
                notify(f'tower-test 排队：{reason}')
                previous = reason
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise GateTimeout(reason)
            time.sleep(wait.poll_delay(min(poll, remaining)))
    except BaseException:
        wait.close()
        raise


def _log(line):
    path = Path(os.environ.get('TOWER_TEST_LOG', Path.home() / 'Library/Logs/tower-test.log'))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_LIMIT:
            path.replace(path.with_suffix('.log.1'))
        with path.open('a', encoding='utf-8') as fh:
            fh.write(time.strftime('%Y-%m-%d %H:%M:%S ') + line + '\n')
    except OSError as exc:
        print(f'tower-test 写日志失败: {exc}', file=sys.stderr)


def _run(argv, env, fds, slot=None):
    child, pending = None, []

    def forward(sig, _frame):
        child.send_signal(sig) if child else pending.append(sig)

    old = {s: signal.signal(s, forward) for s in (signal.SIGTERM, signal.SIGHUP)}
    try:
        child = subprocess.Popen(argv, env=env, pass_fds=fds.values())
        if slot is not None:
            slot['pid'] = child.pid
        for sig in pending:
            child.send_signal(sig)
        while True:
            try:
                rc = child.wait()
                return 128 - rc if rc < 0 else rc
            except KeyboardInterrupt:  # Ctrl-C 已同时发给子进程组，等它收尾
                continue
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def _environment(per_case):
    env = dict(os.environ)
    source = str(Path(__file__).parent / 'machine_tests')
    env['PYTHONPATH'] = os.pathsep.join(filter(None, [source, env.get('PYTHONPATH')]))
    if per_case:
        env['PYTEST_ADDOPTS'] = '-p tower_machine_tests.plugin ' + env.get('PYTEST_ADDOPTS', '')
    else:
        # Scripts that invoke pytest inherit explicit plugin discovery even in
        # a bare venv. Literal passthrough args also have a one-lane fallback.
        env['PYTEST_PLUGINS'] = ','.join(filter(None, [env.get('PYTEST_PLUGINS'), 'tower_machine_tests.plugin']))
        if env.get('PYTEST_ADDOPTS'):
            env['PYTEST_ADDOPTS'] = shlex.join(clamp_workers(['pytest', *shlex.split(env['PYTEST_ADDOPTS'])], maximum=1)[1:])
    return env


def _launch(argv, solo, per_case, boosted, run_id, fds, wait):
    start = wait.start
    waited = time.monotonic() - start
    env = _environment(per_case)
    env.pop('TOWER_TEST_TICKET', None)
    if wait.ticket:
        env['TOWER_TEST_TICKET'] = str(wait.ticket.path)
    if not per_case:  # 占着位子的命令里再起的测试；pytest 由插件自己标
        env['TOWER_TEST_NESTED'] = '1'
    env.update(TOWER_TEST_HUB=wait.hub, TOWER_TEST_URGENT=str(int(wait.urgent)), TOWER_TEST_QUEUE_START=str(start),
               TOWER_TEST_RUN_ID=run_id)
    command = _command(argv, per_case, boosted, wait.urgent)
    boost = None
    child = {}
    if boosted:
        # 临时目录只在拿到执行位后创建；排队超时、起步失败都不留残留。
        boost = night_boost.start(budget._limit(), on_release=lambda: night_boost.demote(
            child.get('pid'), log=lambda line: _log(f'[{run_id}] {line}')),
            log=lambda line: _log(f'[{run_id}] {line}'))
        boosted = boost is not None and boost.check()
        if boosted:
            env.update(boost.env(), TOWER_TEST_BOOSTED='1')
        else:
            # 排队跨过窗口、用户回来或起步失败：还原原 MODE_FILE，按普通额度跑。
            if boost:
                boost.stop()
            boost = None
            command = _command(argv, per_case, False, wait.urgent)
    _log(f'[{run_id}] start waited={waited:.0f}s boosted={boosted} urgent={wait.urgent} '
         f'hub={wait.hub} yielded={wait.yielded:.3f}s cmd={" ".join(command)}')
    try:
        if per_case and solo:
            env['TOWER_TEST_WRAPPED_SOLO'] = '1'
        if not per_case:
            env['TOWER_TEST_PARENT_TICKET'] = json.dumps(budget.lend_command(fds))
        rc = _run(command, env, fds, child)
    except OSError as exc:
        _log(f'[{run_id}] launch failed: {exc}')
        print(f'tower-test 启动失败: {exc}', file=sys.stderr)
        return 127
    finally:
        if boost:
            boost.stop()
    _log(f'[{run_id}] done rc={rc} ran={time.monotonic() - start - waited:.0f}s')
    return rc


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] in (['-h'], ['--help']):
        print(__doc__)
        return 0
    flags = set()
    while argv[:1] in (['--mac'], ['--solo']):
        flags.add(argv.pop(0))
    solo = '--solo' in flags
    argv = argv[1:] if argv[:1] == ['--'] else argv
    if not argv:
        print(__doc__, file=sys.stderr)
        return USAGE_RC
    run_id = uuid.uuid4().hex[:8]
    refusal = daily_chrome_headless(argv)
    if refusal:
        print(refusal, file=sys.stderr)
        _log(f'[{run_id}] refused: 直调日常 Chrome 的 --headless 启动')
        return USAGE_RC
    if not flags:
        got = mirror_plugins.ask(
            'offload.run', argv, priority.resolve_hub(), priority.is_urgent(),
            lambda line: _log(f'[{run_id}] {line}'), default=(argv, {}), safe=True,
        )
        argv, extra = got if isinstance(got, tuple) and len(got) == 2 else (argv, {})
        if argv is None:
            return 0
        os.environ.update(extra)
    per_case = _is_pytest(argv)
    boosted = per_case and night_boost.requested() and night_boost.eligible()
    max_wait = float(os.environ.get('TOWER_TEST_MAX_WAIT', 1800))
    wait = priority.Wait(start=time.monotonic())
    _log(f'[{run_id}] queue solo={solo} cwd={os.getcwd()} hub={wait.hub} yielded=0.000s cmd={" ".join(argv)}')
    try:
        fds = acquire(budget.lock_dir(), solo and not per_case, max_wait, per_case=per_case, wait=wait,
                      notify=lambda msg: print(msg, file=sys.stderr, flush=True))
    except GateTimeout as exc:
        _log(f'[{run_id}] timeout after {time.monotonic() - wait.start:.0f}s: {exc} '
             f'hub={wait.hub} yielded={wait.yielded:.3f}s')
        print(f'tower-test 排队超时（{exc}），本次没跑', file=sys.stderr)
        return TIMEOUT_RC
    try:
        return _launch(argv, solo, per_case, boosted, run_id, fds, wait)
    finally:
        wait.close()
        wait.free()
        release(fds)
