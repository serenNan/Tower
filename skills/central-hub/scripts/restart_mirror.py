#!/usr/bin/env python3
"""重启 8792 镜像：flock 互斥，等新 PID 且返回 200 才算成功。

每次重启后开着的页面都要重载、缓存要重读，接连合并就会一直卡。所以离上次重启不满 10 分钟的先攒着，到点一起重启一次：
真正在等的是另起的进程，这条命令被中断也照样重启。急用加 --force。经过记在 .local/mirror-restart.log。"""
import argparse
import fcntl
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import uuid

sys.path.append(str(Path(__file__).resolve().parents[3]))  # 仓库根：import tower_app
from tower_app.features.web.core import fail_log  # noqa: E402

LABEL = "com.tower.ipad-mirror"
TARGET = f"gui/{os.getuid()}/{LABEL}"
URL = "http://127.0.0.1:8792/"
MIN_ALIVE = 600
WAIT = 45
WARM_WAIT = 40
VOICE_WAIT = 6
VOICE_ACTIVE_S = 15
LOCK_WAIT = WARM_WAIT + VOICE_WAIT + WAIT + 30  # 比别人重启一次最慢的情况还长，免得它成了这边却报没成
DONE = "排队的结束，退出码 "
RUN = os.environ.get("TOWER_RESTART_RUN") or uuid.uuid4().hex[:8]


def repo_root():
    """主仓库根：worktree 里跑也要落到主树，锁不能按 worktree 分家。"""
    env = os.environ.get("TOWER_REPO")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve().parents[3]
    p = subprocess.run(["git", "-C", str(here), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                       capture_output=True, text=True)
    if p.returncode == 0 and p.stdout.strip():
        return Path(p.stdout.strip()).parent
    return here


@contextmanager
def locked(path, wait=0):
    """拿重启锁；wait 秒内反复试，到点还拿不到就退 3。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a")
    try:
        end = time.time() + wait
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() >= end:
                    say("别人正在重启")
                    raise SystemExit(3)
                time.sleep(1)
        yield
    finally:
        handle.close()


def note(text):
    """记一行：谁要的、做到哪步。写不进去不耽误重启。"""
    who = os.environ.get("HERDR_PANE_ID") or "-"
    try:
        with (repo_root() / ".local" / "mirror-restart.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | run={RUN} | from={who} | {text}\n")
    except OSError:
        pass


def say(text):
    print(text, flush=True)
    note(text)


def queue(first, hold):
    """另起一个进程等到点再重启，自己陪着等结果。用主仓库那份脚本：任务线等的时候可能已经把自己的工作树删了。
    隔着一层 sh 起，让它挂到系统名下：直接当子进程的话，停掉后台任务会顺着进程树把它一起杀掉。"""
    script = repo_root() / "skills/central-hub/scripts/restart_mirror.py"
    p = subprocess.run(["/bin/sh", "-c", '"$@" </dev/null >/dev/null 2>&1 &', "sh", sys.executable, str(script), "--queued", str(first)],
                       cwd=repo_root(), env={**os.environ, "TOWER_RESTART_RUN": RUN}, start_new_session=True)
    if p.returncode:
        say(f"没排上（退出码 {p.returncode}），没有重启；可以加 --force 立刻重启")
        return 1
    say(f"上次重启还不满 {MIN_ALIVE // 60} 分钟，攒到 {time.strftime('%H:%M:%S', time.localtime(time.time() + hold))} 一起重启。"
        "已经排上，这条命令可以放后台等结果，被中断也照样重启；急用加 --force")
    code = queued_result(time.time() + hold + LOCK_WAIT + WARM_WAIT + WAIT + 30)
    if code is None:
        print("没等到结果，不知道重启成没成，经过见 .local/mirror-restart.log", flush=True)
        return 1
    print(f"已重启 {first} -> {service_pid()}" if not code else f"重启没成（退出码 {code}），经过见 .local/mirror-restart.log", flush=True)
    return code


def queued_result(deadline):
    """按运行号从日志里等排队那个进程的退出码；到点还没有就返回 None。"""
    mark = f"| run={RUN} |"
    while time.time() < deadline:
        try:
            lines = (repo_root() / ".local" / "mirror-restart.log").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        for line in lines:
            code = line.rpartition(DONE)[2]
            if mark in line and DONE in line and code.isdigit():
                return int(code)
        time.sleep(2)
    return None


def service_pid():
    p = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{LABEL}"],
                       capture_output=True, text=True)
    if p.returncode:
        return None
    for line in p.stdout.splitlines():
        key, _, value = line.strip().partition("=")
        if key.strip() == "pid":
            try:
                return int(value.strip()) or None
            except ValueError:
                return None
    return None


def parse_etime(raw):
    raw = raw.strip()
    if not raw:
        return None
    days = 0
    if "-" in raw:
        head, _, raw = raw.partition("-")
        try:
            days = int(head)
        except ValueError:
            return None
    parts = raw.split(":")
    try:
        nums = [int(x) for x in parts]
    except ValueError:
        return None
    if len(nums) == 3:
        return days * 86400 + nums[0] * 3600 + nums[1] * 60 + nums[2]
    if len(nums) == 2:
        return days * 86400 + nums[0] * 60 + nums[1]
    return days * 86400 + nums[0]


def running_seconds(pid):
    p = subprocess.run(["ps", "-o", "etime=", "-p", str(pid)], capture_output=True, text=True)
    if p.returncode:
        return None
    return parse_etime(p.stdout)


def fresh_for(pid):
    """离上次重启不久就返回还差几秒满 MIN_ALIVE；够久了、没在跑或读不到都是 0。"""
    seconds = running_seconds(pid) if pid else None
    return max(0, MIN_ALIVE - seconds) if seconds is not None else 0


def broken(pid):
    """过了启动时间还连着三次打不开：多半在等修复，不能再攒。"""
    seconds = running_seconds(pid)
    if seconds is None or seconds < WAIT:
        return False
    for _ in range(3):
        if healthy():
            return False
        time.sleep(1)
    return True


def restarted_since(pid, first, asked):
    """提出重启之后服务有没有换过进程；换过就已经带上这次的代码。来的时候正赶上没进程，就看现在这个是不是之后才起的。"""
    if not pid or first:
        return bool(pid and pid != first)
    seconds = running_seconds(pid)
    return seconds is not None and seconds + 1 <= time.time() - asked


def healthy():
    try:
        with urllib.request.urlopen(URL, timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False


def voice_active(root):
    """当前是否有语音客户端在连着；超过 15 秒没活跃就不多等。"""
    try:
        return time.time() - (root / ".local" / "voice-active").stat().st_mtime <= VOICE_ACTIVE_S
    except OSError:
        return False


def announce_restart(root):
    """重启前写一条短期公告，让在线语音前台先跟用户说一声再停服。"""
    now = time.time()
    rid = uuid.uuid4().hex[:12]
    path = root / ".local" / "voice-restarting.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"id": rid, "at": now, "until": now + 25}), encoding="utf-8")
    except OSError:
        return None, now
    return rid, now


def wait_voice_ack(root, rid, started):
    """有语音端在线时最多等 VOICE_WAIT 秒让它领走播报，领到立刻继续；没人连着直接返回。"""
    if not rid or not voice_active(root):
        return
    ack = root / ".local" / "voice-restarting.ack"
    deadline = started + VOICE_WAIT
    while time.time() < deadline:
        try:
            if ack.read_text(encoding="utf-8").strip() == rid:
                return
        except OSError:
            pass
        time.sleep(0.25)


def warm():
    """旧服务还在跑时先用新代码把缓存读热存盘，新服务启动直接接着用；失败或超时只是启动慢一点。"""
    root = Path(__file__).resolve().parents[3]
    try:
        p = subprocess.run([sys.executable, "-W", "ignore", "-c",
                            "import tower_app.features.web.core.mirror_warm_state as w; w.main()"],
                           cwd=root, env={**os.environ, "PYTHONPATH": f"{root}:{root / 'skills/central-hub/scripts'}"},
                           capture_output=True, text=True, timeout=WARM_WAIT)
    except (OSError, subprocess.SubprocessError) as e:
        say(f"预读缓存失败，照常重启：{e!r}"[:300])
        return
    if p.returncode:
        say(f"预读缓存失败（退出码 {p.returncode}），照常重启：{' '.join((p.stderr or '').split())[-300:]}")
    elif p.stdout.strip():
        say(p.stdout.strip().splitlines()[-1])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="不攒，立刻重启")
    parser.add_argument("--queued", type=int, metavar="PID", help=argparse.SUPPRESS)  # 另起的那个：到点真重启；PID 是提出时的服务进程
    parser.add_argument("--dry-run", action="store_true", help="只打印要做的事")
    args = parser.parse_args(argv)
    asked = time.time()
    if args.queued:
        code = 1
        try:
            time.sleep(fresh_for(args.queued))  # 等的时候不占锁，别人照样能重启
            code = restart(args.queued, asked, LOCK_WAIT)
        except SystemExit as e:
            code = e.code
        finally:
            note(f"{DONE}{code}")
        return code
    first = None if args.force else service_pid()
    hold = fresh_for(first)
    if hold and broken(first):
        say("现在这个服务打不开，不攒，直接重启")
        hold = 0
    if args.dry_run:
        with locked(repo_root() / ".local" / "mirror-restart.lock"):
            print(f"{f'先等 {hold} 秒，再' if hold else '将'}执行 launchctl kickstart -k {TARGET}（旧 pid {service_pid()}），再等新 pid 且 {URL} 返回 200", flush=True)
        return 0
    if hold:  # 不能跳过：刚合进来的代码它可能还没加载
        return queue(first, hold)
    return restart(first, asked, 0 if args.force else LOCK_WAIT, force=args.force)


def restart(first, asked, wait, force=False):
    """拿锁重启并等它就绪。正赶上别人在重启就等它放锁，已经带上本次的代码便不再重启第二遍。"""
    with locked(repo_root() / ".local" / "mirror-restart.lock", wait=wait):
        old = service_pid()
        if not force and restarted_since(old, first, asked):
            old = first  # 只等它就绪
            note("别人已经重启过，搭上了")
        else:
            root = repo_root()
            rid, announced_at = announce_restart(root)
            warm()
            wait_voice_ack(root, rid, announced_at)
            p = subprocess.run(["launchctl", "kickstart", "-k", TARGET], capture_output=True, text=True)
            note(f"launchctl kickstart 退出码 {p.returncode} {(p.stderr or '').strip()[:200]}".strip())
        end = time.time() + WAIT
        while time.time() < end:
            new = service_pid()
            if new and new != old and healthy():
                say(f"已重启 {old} -> {new}")
                return 0
            time.sleep(1)
        say(f"重启失败：{WAIT} 秒内未拿到新 pid 或 {URL} 未返回 200")
        return 1


if __name__ == "__main__":
    fail_log.watch()
    sys.exit(main())
