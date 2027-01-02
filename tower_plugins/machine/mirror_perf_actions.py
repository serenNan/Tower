"""机器状态弹窗的一键白名单运维操作（POST /perf/action）。

安全约束：
- 仅允许 post() 里列出的 action；
- chrome_close 只关浏览器主进程（SIGTERM 正常退出，你的 Chrome 下次可恢复标签）；
- fseventsd 归系统所有：只能经系统密码框授权后跑一条写死的命令，见 mirror_perf_fsevents；
- 其余 kill 动作执行前二次核验目标进程 uid == os.getuid() 与实际进程名/命令行，发完信号再核对是否真退出；
- 全程写入 .local/checkup/perf-actions.log（不吞异常，记录运行号、动作与结果）。
"""
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from tower_app.features.coordination.machine_tests.tower_machine_tests import budget
from tower_app.features.web.core import mirror_plugins as plugins
import tower_plugins.machine.mirror_perf as mirror_perf
from tower_plugins.machine import mirror_perf_actions_smart as smart_actions
from tower_plugins.machine import mirror_perf_apps as perf_apps
from tower_plugins.machine import mirror_perf_fsevents as fsevents
from tower_plugins.machine import mirror_perf_verify as verify
from tower_plugins.machine.mirror_perf_alerts import _PYTEST_HIGH_N_RE
import tower_app.features.web.core.mirror_docs as docs

BODY_MAX = 1024
CHROME_OPEN_ARGV = ("/usr/bin/open", "-n", "/Applications/Google Chrome.app", "--args", "--new-window")
_HEADLESS_RE = re.compile(r"(?:^|\s)--headless(?:=\S*)?(?=\s|$)")
AUTO_RESPAWN = {
    "finder": ("访达", "Finder", True),
    "chronod": ("小组件服务", "chronod", False),
}


def _log_path():
    override = os.environ.get("TOWER_PERF_ACTIONS_LOG")
    return Path(override) if override else docs.main_repo() / ".local" / "checkup" / "perf-actions.log"


def _log(run_id, msg):
    try:
        path = _log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] run={run_id} {msg}\n")
    except OSError:
        pass


def _ps_query(pid, field):
    return subprocess.run(["ps", "-ww", "-p", str(pid), "-o", field], capture_output=True, text=True, timeout=3, check=True).stdout.strip()


def _own_pids_by_match(pattern):
    return _pgrep("-f", pattern)


def _own_pids_by_name(name):
    return _pgrep("-x", name)


def _pgrep(flag, value):
    res = subprocess.run(["pgrep", "-u", str(os.getuid()), flag, value], capture_output=True, text=True, timeout=5)
    if res.returncode == 1:
        return []
    res.check_returncode()
    return [int(x) for x in res.stdout.splitlines() if x.strip().isdigit() and int(x) > 1]


def _matches_auto(pid, proc_name):
    executable = _ps_query(pid, "comm=")
    if proc_name == "Finder":
        matches = executable == "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder"
    else:
        matches = Path(executable).name == proc_name
    return matches and int(_ps_query(pid, "uid=")) == os.getuid()


def _auto_pids(proc_name):
    """本用户名下、可执行文件也对得上的同名进程。"""
    found = []
    for pid in _own_pids_by_name(proc_name):
        try:
            if _matches_auto(pid, proc_name):
                found.append(pid)
        except (ProcessLookupError, subprocess.CalledProcessError):
            continue
    return found


def _restart_auto(run_id, label, proc_name, must_return):
    """结束系统会自动拉起的服务；4 秒不退才强杀，旧的确认没了、新的确认有了才报重启好。"""
    old = _auto_pids(proc_name)
    if not old:
        _log(run_id, f"SKIP {proc_name} not_running")
        return 200, {"ok": True, "skipped": True, "message": f"已跳过 {label}：当前未运行"}
    before = verify.memory(old)
    for pid in old:
        verify.send(pid, signal.SIGTERM)
    stuck = verify.wait_gone(old, 4)
    for pid in set(stuck).intersection(_auto_pids(proc_name) if stuck else ()):
        verify.send(pid, signal.SIGKILL)
    left = verify.wait_gone(sorted(stuck), 2) if stuck else {}
    if left:
        _log(run_id, f"TERM {proc_name} failed=still_running pids={old} left={left}")
        return 500, {"ok": False, "error": f"{label} 没退出，强制结束也没用"}
    fresh = smart_actions.settled(lambda: [pid for pid in _auto_pids(proc_name) if pid not in old])
    if fresh:
        after = verify.memory(fresh)
        _log(run_id, f"TERM {proc_name} pids={old} kill9={list(stuck)} before={verify.size(before)} after={verify.size(after)}")
        return 200, {"ok": True, "message": smart_actions.restarted(label, before, after)}
    _log(run_id, f"TERM {proc_name} pids={old} kill9={list(stuck)} before={verify.size(before)} not_back")
    if must_return:
        return 500, {"ok": False, "error": f"{label} 已退出，但没看到重新打开"}
    return 200, {"ok": True, "message": f"{label} 已退出，腾出 {verify.size(before)}，需要时系统会自动打开"}


def _stop_pytest_high_n(run_id, pid, started):
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return 400, {"ok": False, "error": "缺少有效 pid"}
    try:
        uid = int(_ps_query(pid, "uid="))
        args = _ps_query(pid, "args=")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return 404, {"ok": False, "error": f"进程不存在或不可读：{exc}"}
    if uid != os.getuid():
        return 403, {"ok": False, "error": "拒绝：目标进程不属于当前用户"}
    if not perf_apps.is_pytest(args) or not _PYTEST_HIGH_N_RE.search(args):
        return 400, {"ok": False, "error": "拒绝：目标进程不是高并发 pytest"}
    if wrong := verify.identity_error(pid, started, allow_session=True):  # 测试本来就是会话起的
        return 409, {"ok": False, "error": f"没停：{wrong}"}
    before = mirror_perf.family_memory(pid)
    os.kill(pid, signal.SIGTERM)
    _log(run_id, f"STOP_PYTEST pid={pid}")
    return smart_actions.confirm_stop(run_id, pid, "这组测试", before, _log)


def _user_procs():
    """当前用户的完整进程列表 {pid: 命令行}；用 -ww 避免长命令行被截断。

    读不到（非零退出、超时、解析为空）一律抛错，由调用方保守拒绝；不猜、不降级。
    """
    res = subprocess.run(["ps", "-ww", "-axo", "pid=,uid=,args="], capture_output=True, text=True, timeout=5)
    if res.returncode != 0:
        raise ValueError(f"ps exit={res.returncode} {res.stderr.strip()[:120]}")
    uid, procs = os.getuid(), {}
    for line in res.stdout.splitlines():
        try:
            pid, owner, args = line.split(None, 2)
        except ValueError:
            continue
        if not pid.isdigit() or not owner.isdigit() or int(owner) != uid:
            continue
        procs[int(pid)] = args
    if not procs:
        raise ValueError("ps output empty")
    return procs


def _app_root(args):
    """浏览器主进程所属的 .app 包路径；不是主进程或取不到返回 None。"""
    if not perf_apps.is_browser_root(args):
        return None
    root, sep, _ = args.partition("/Contents/MacOS/")
    return root if sep else None


def _headless_conflicts(procs, pid, args):
    """同一 .app 里其他带独立 --headless 参数的主进程 pid 列表。"""
    root = _app_root(args)
    if root is None:
        return []
    return sorted(other for other, cmd in procs.items()
                  if other != pid and _app_root(cmd) == root and _HEADLESS_RE.search(cmd))


def _chrome_open(run_id):
    """只提交固定命令；退出码非零或超时就报失败，不假装窗口已出现。"""
    try:
        res = subprocess.run(list(CHROME_OPEN_ARGV), capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        _log(run_id, f"CHROME_OPEN failed: {exc}")
        return 500, {"ok": False, "error": f"请求失败：{exc}"}
    if res.returncode != 0:
        _log(run_id, f"CHROME_OPEN exit={res.returncode} stderr={res.stderr.strip()[:120]}")
        return 500, {"ok": False, "error": f"请求失败：open 退出码 {res.returncode}"}
    _log(run_id, f"CHROME_OPEN exit=0 argv={' '.join(CHROME_OPEN_ARGV)}")
    return 200, {"ok": True, "message": "已请求打开日常 Chrome"}


def _chrome_close(run_id, pid, started, restart=False):
    """执行时重新核对：本用户的浏览器主进程；只 SIGTERM 主进程（Chrome 走正常退出），子进程随之退出。

    目标是日常 Chrome、且同一 .app 还有无窗口实例（带独立 --headless 的其他主进程）时拒绝关闭并解释。
    发信号前用同一份快照确认目标仍在、仍属同一用户、仍是浏览器主进程。
    """
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return 400, {"ok": False, "error": "缺少有效 pid"}
    try:
        uid = int(_ps_query(pid, "uid="))
        args = _ps_query(pid, "args=")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return 404, {"ok": False, "error": f"进程不存在或不可读：{exc}"}
    if uid != os.getuid():
        return 403, {"ok": False, "error": "拒绝：目标进程不属于当前用户"}
    if not perf_apps.is_browser_root(args):
        return 400, {"ok": False, "error": "拒绝：目标进程不是浏览器主进程"}
    kind = perf_apps.chrome_kind(args)
    if restart and kind != "main":
        return 400, {"ok": False, "error": "拒绝：只有日常 Chrome 能在这里重启"}
    try:
        procs = _user_procs()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        _log(run_id, f"CHROME_CLOSE pid={pid} kind={kind} refused=ps_error {exc}")
        return 503, {"ok": False, "error": "无法核对其他 Chrome 实例，这次没关；稍后再试"}
    if procs.get(pid, "").strip() != args.strip():
        _log(run_id, f"CHROME_CLOSE pid={pid} kind={kind} refused=target_gone")
        return 409, {"ok": False, "error": "没关：目标进程状态已变，刷新后再看"}
    if not _HEADLESS_RE.search(args) and _headless_conflicts(procs, pid, args):
        _log(run_id, f"CHROME_CLOSE pid={pid} kind={kind} refused=headless")
        return 409, {"ok": False, "error": ("没关：同一 Chrome 还有无窗口测试在跑，这可能导致点图标没窗口。"
                                             "等这些测试结束，或在「工具」页打开日常 Chrome，新开一个窗口")}
    if wrong := verify.identity_error(pid, started):
        _log(run_id, f"CHROME_CLOSE pid={pid} kind={kind} refused=identity {wrong}")
        return 409, {"ok": False, "error": f"没动：{wrong}"}
    name, before = perf_apps.LABELS[kind], mirror_perf.family_memory(pid)
    os.kill(pid, signal.SIGTERM)
    left = verify.wait_gone([pid], smart_actions.EXIT_WAIT)
    _log(run_id, f"CHROME_CLOSE pid={pid} kind={kind} restart={restart} before={verify.size(before)} left={left}")
    if left:
        return 409, {"ok": False, "error": f"{name} 没退出，可能有网页在问要不要离开；切过去看一眼"}
    if restart:
        root = _app_root(args)
        return smart_actions.relaunch(
            run_id, root, name, before, _log, new_instance=True, memory=verify.family_memory,
            mains=lambda: [other for other, cmd in _user_procs().items()
                           if other not in procs and _app_root(cmd) == root and perf_apps.chrome_kind(cmd) == "main"])
    return 200, {"ok": True, "message": f"已关掉 {name}，腾出 {verify.size(before)}"}


_DEVICE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{3,63}$")


def _start_ios_reinstall(run_id, device=None):
    if device is not None and device != "":
        if not isinstance(device, str) or not _DEVICE_RE.fullmatch(device):
            return 400, {"ok": False, "error": "设备标识格式无效"}
    else:
        device = ""
    if _own_pids_by_match("ios_reinstall.py"):
        _log(run_id, "SKIP ios_reinstall already_running")
        return 200, {"ok": True, "message": "iOS 续签重装正在后台运行中，请稍候"}
    repo = docs.main_repo()
    script = repo / "skills" / "central-hub" / "scripts" / "ios_reinstall.py"
    if not script.is_file():
        return 404, {"ok": False, "error": f"未找到续签脚本：{script}"}
    log_file = repo / ".local" / "ios-reinstall-manual.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(script), "--force"]
    if device:
        cmd += ["--device", device]
    with open(log_file, "a", encoding="utf-8") as lf:
        proc = subprocess.Popen(
            cmd,
            cwd=str(repo),
            stdout=lf,
            stderr=lf,
            start_new_session=True,
        )
    _log(run_id, f"START ios_reinstall pid={proc.pid} device={device or 'all'}")
    who = "该设备" if device else "全部设备"
    return 200, {"ok": True, "message": f"已后台启动{who}续签（pid {proc.pid}，保持设备解锁并连网，失败会推通知）"}


def _trigger_refresh():
    threading.Thread(target=mirror_perf.refresh_now, daemon=True, name="mirror-perf-action-refresh").start()


def post(body):
    """处理 POST /perf/action -> (http_code, json_text)。"""
    if not isinstance(body, dict):
        return 400, json.dumps({"ok": False, "error": "body 必须是 JSON 对象"}, ensure_ascii=False)
    action = body.get("action")
    run_id = int(time.time())
    try:
        if action == "test_mode":
            try:
                budget.set_limit(body.get("limit"))
            except ValueError as exc:
                return 400, json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
            _log(run_id, f"TEST_MODE limit={body['limit']}")
            return 200, json.dumps({"ok": True, "message": "已切换测试档位"}, ensure_ascii=False)
        if action in ("offload_on", "offload_off", "offload_limit", "win_close"):  # 不碰本机进程，不用重读内存
            res = plugins.ask("offload.action", action, body, run_id, _log)
            if res is None:
                return 404, json.dumps({"ok": False, "error": "Windows 分担插件未开启"}, ensure_ascii=False)
            code, payload = res
            return code, json.dumps(payload, ensure_ascii=False)
        if action in AUTO_RESPAWN:
            code, payload = _restart_auto(run_id, *AUTO_RESPAWN[action])
        elif action == "fseventsd":
            code, payload = fsevents.restart(run_id, _log)
        elif action == "pytest_high_n":
            code, payload = _stop_pytest_high_n(run_id, body.get("pid"), body.get("started"))
        elif action in ("chrome_close", "chrome_restart"):
            code, payload = _chrome_close(run_id, body.get("pid"), body.get("started"), restart=action == "chrome_restart")
        elif action == "chrome_open":
            code, payload = _chrome_open(run_id)
        elif action == "ios_reinstall":
            if not plugins.ask("iosbuild.enabled", default=False, safe=True):
                return 404, json.dumps({"ok": False, "error": "手机 App 安装插件未开启"}, ensure_ascii=False)
            code, payload = _start_ios_reinstall(run_id, device=body.get("device"))
        elif action == "simulators_shutdown":
            code, payload = smart_actions.simulators_shutdown(run_id, _log)
        elif action == "app_quit":
            code, payload = smart_actions.app_quit(run_id, body.get("bundle"), _log)
        elif action == "app_restart":
            code, payload = smart_actions.app_restart(run_id, body.get("bundle"), _log)
        elif action == "proc_stop":
            code, payload = smart_actions.proc_stop(run_id, body.get("pid"), body.get("expected_comm"), body.get("started"), _log)
        else:
            return 400, json.dumps({"ok": False, "error": f"不支持的操作：{action!r}"}, ensure_ascii=False)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        _log(run_id, f"ERROR action={action} exc={exc}")
        busy = isinstance(exc, subprocess.TimeoutExpired)
        error = "电脑太忙，没核对完；稍等刷新后看结果，再决定要不要重点" if busy else str(exc)
        _trigger_refresh()
        return 500, json.dumps({"ok": False, "error": error}, ensure_ascii=False)
    if code in (200, 409, 500) and not payload.get("skipped"):  # 没停掉也要重读，免得还显示旧样子
        _trigger_refresh()
    return code, json.dumps(payload, ensure_ascii=False)
