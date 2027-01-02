"""重活自动降级：没走排队工具（tower-test）的测试、Office 转换、无头浏览器，连同它们的子进程，自动降到后台优先级。

只降优先级（taskpolicy -b，进程照跑，只是让出 CPU 给前台），不停、不杀；只碰本用户进程，不碰看板自己。
只会杀两种父进程已退出、没人回收的：满 10 分钟的 LibreOffice 无头转换（卡死后会一直占 CPU、写满磁盘、堆 Dock 图标）；
满 1 分钟、控制通道也断了的 Playwright 无窗口日常 Chrome（残留时点 Dock 图标只会切到它，用户打不开 Chrome）。
用户标了「急」的任务线优先：它干活时别的任务线的命令也临时让路，它自己的重活不进后台，见 mirror_urgent_first。
这台电脑要念话时调 speaking(秒数)：那几秒各任务线的命令和模拟手机都让路，马上就办，念完下一轮恢复。
同一进程只降一次；进程没了就忘掉。TOWER_HEAVY_GUARD=0 关掉。日志 .local/heavy-guard.log（只记降级和清理动作，超 1MB 轮转）。"""
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

from tower_app.features.web.core.mirror_urgent_first import FIRST, LOW, PHONE, SIMULATOR, UNSURE, YIELD, Planner

INTERVAL = 5.0
ORPHAN_LIMIT = 600.0
CHROME_LIMIT = 60.0
CHROME_GRACE = 30.0  # 先 TERM，过这么久还在才 -9
LOG_MAX = 1024 * 1024
HEAVY = re.compile(
    r"-m\s+(?:pytest|unittest)\b|(?:^|/)(?:pytest|py\.test)(?:\s|$)"  # Python 测试
    r"|exec\(eval\(sys\.stdin\.readline\(\)\)\)"  # pytest-xdist 工作进程
    r"|/soffice(?:\.bin)?(?:\s|$)|(?:^|/)x2t(?:\s|$)"  # Office 转换
    r"|playwright/driver|chrome-headless-shell|Google Chrome for Testing"  # 无头浏览器
    r"|(?i:chrom|firefox|webkit)\S*\s.*--headless(?:=|\s|$)")  # 只认浏览器带 --headless（别的程序也有这个参数）
# 从命令开头认可执行文件：开着窗口的没有这两个参数，常驻服务没有 --convert-to，shell 里提到的不算
ORPHAN_CONVERT = re.compile(r"^\S*/soffice(?:\.bin)?\s(?=.*--headless\b)(?=.*--convert-to\b)")
# 日常 Chrome 本体 + 无窗口 + Playwright 临时数据目录 + 管道控制，四样齐才算；用户的和运营页的 Chrome 都没有
ORPHAN_CHROME = re.compile(r"^/Applications/Google Chrome\.app/Contents/MacOS/Google Chrome\s(?=.*\s?--headless\b)"
                           r"(?=.*--user-data-dir=\S*/playwright_chromiumdev_profile-)(?=.*--remote-debugging-pipe\b)")
ROW = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(?:(\d+)\s+)?(\S.*)$", re.M)
_thread = None
_speech = 0.0  # 念话念到什么时候
_wake = threading.Event()


def _log_path():
    env = os.environ.get("TOWER_HEAVY_GUARD_LOG")
    if env:
        return Path(env)
    import tower_app.features.web.core.mirror_docs as docs
    return docs.main_repo() / ".local" / "heavy-guard.log"


def _log(run_id, msg):
    path = _log_path()
    try:
        if path.exists() and path.stat().st_size > LOG_MAX:
            path.replace(path.with_suffix(".log.1"))
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%m-%d %H:%M:%S')} {run_id} {msg}\n")
    except OSError:
        pass


def parse(text):
    """`ps -axo pid=,ppid=,uid=,pgid=,command=` -> [(pid, ppid, uid, command, pgid)]；没有 pgid 那列就当自成一组。"""
    return [(int(pid), int(ppid), int(uid), cmd, int(pgid or pid)) for pid, ppid, uid, pgid, cmd in ROW.findall(text)]


def pick(rows, uid, me):
    """命中重活的本用户进程及其全部子孙；排除自己（看板）。"""
    mine = [r for r in rows if r[2] == uid]
    picked = {r[0] for r in mine if HEAVY.search(r[3])}
    kids = {}
    for pid, ppid, *_ in mine:
        kids.setdefault(ppid, []).append(pid)
    todo = list(picked)
    while todo:
        for kid in kids.get(todo.pop(), ()):
            if kid not in picked:
                picked.add(kid)
                todo.append(kid)
    picked.discard(me)
    return picked


def _background(pid, on):
    """setpriority 的参数：PRIO_DARWIN_PROCESS=4、PRIO_DARWIN_BG=0x1000，和 `taskpolicy -b/-B -p` 等效。"""
    return 4, pid, 0x1000 if on else 0


class Guard:
    def __init__(self, run=subprocess.run, me=None, clock=time.monotonic, lines=None, setpriority=os.setpriority):
        self.run, self.me, self.state = run, os.getpid() if me is None else me, {}  # state：进程 -> 现在哪一档
        self.lines, self.setpriority = lines, setpriority
        self.planner = Planner(run, clock, self._lines, lambda: _log_path().with_name("urgent-yield.json"))
        self.uid, self.run_id = os.getuid(), uuid.uuid4().hex[:6]
        self.clock, self.orphans = clock, {}  # (pid, 命令) -> 头一次看到它没人管的时刻
        self.asked = {}  # (pid, 命令) -> 已用 TERM 请无窗口 Chrome 退出的时刻

    def _reap_orphans(self, rows):
        now = self.clock()
        seen = [(pid, cmd) for pid, ppid, uid, cmd, _ in rows
                if ppid == 1 and uid == self.uid and (ORPHAN_CONVERT.search(cmd) or ORPHAN_CHROME.search(cmd))]
        self.orphans = {key: self.orphans.get(key, now) for key in seen}
        self.asked = {key: at for key, at in self.asked.items() if key in self.orphans}
        for (pid, cmd), since in list(self.orphans.items()):
            chrome, age = ORPHAN_CHROME.search(cmd), now - since
            if age < (CHROME_LIMIT if chrome else ORPHAN_LIMIT):
                continue
            if (pid, cmd) in self.asked and now - self.asked[(pid, cmd)] < CHROME_GRACE:
                continue  # 刚请它退出，等一等
            if chrome and not self._pipe_closed(pid):
                self.orphans[(pid, cmd)] = now  # 还有人连着或没查清：不关，重新计时再看
                continue
            sig = "-9" if not chrome or (pid, cmd) in self.asked else "-TERM"
            if chrome:
                self.asked[(pid, cmd)] = now
            r = self.run(["kill", sig, str(pid)], capture_output=True, text=True, timeout=5)
            err = "" if r.returncode == 0 else " err=" + (r.stderr or "").strip()[:200]
            what = "无窗口 Chrome" if chrome else "转换"
            _log(self.run_id, f"没人管的{what}已 {int(age)} 秒 kill {sig} {pid} rc={r.returncode}{err} cmd={cmd[:200]}")

    def _pipe_closed(self, pid):
        """Playwright 用 3、4 号管道控制浏览器；两头对端都没了才算没人用。"""
        r = self.run(["lsof", "-a", "-p", str(pid), "-d", "3,4", "-F", "n"], capture_output=True, text=True, timeout=5)
        ends = [line for line in r.stdout.splitlines() if line.startswith("n")]
        closed = ends == ["n->(none)"] * 2
        if not closed:
            _log(self.run_id, f"无窗口 Chrome {pid} 先不关：lsof rc={r.returncode} {ends} {(r.stderr or '').strip()[:200]}")
        return closed

    def _lines(self):
        try:
            return self.lines()
        except Exception as exc:  # 会话状态读不到不能拖垮原有的降级
            _log(self.run_id, f"读会话状态失败，优先级保持现状：{type(exc).__name__}: {str(exc)[:200]}")
            return None

    def _lower(self, pid, cmd):
        r = self.run(["taskpolicy", "-b", "-p", str(pid)], capture_output=True, text=True, timeout=5)
        if r.returncode and "No such process" in (r.stderr or ""):
            return  # 扫描到降级之间进程已退出（短命的浏览器子进程），不算失败
        err = "" if r.returncode == 0 else " err=" + " | ".join((r.stderr or "").strip().splitlines()[:2])
        _log(self.run_id, f"taskpolicy -b -p {pid} rc={r.returncode}{err} cmd={cmd[:120]}")

    def _move(self, pid, now, goal, cmd):
        """now -> goal（None 是原速）。让路和恢复一次几十个，直接用 taskpolicy 背后那个系统调用，不逐个起命令。"""
        if goal == LOW:
            if now != YIELD:
                self._lower(pid, cmd)
        elif goal == YIELD:
            self.setpriority(*_background(pid, True))
        elif goal != UNSURE and (goal == FIRST or now in (YIELD, UNSURE)):  # 新冒出来的急活也可能继承了后台档，一律先解除
            self.setpriority(*_background(pid, False))
            if goal == FIRST:
                try:
                    self.setpriority(os.PRIO_PROCESS, pid, 10)
                except PermissionError:
                    pass  # 自己已经排得更后，普通用户调不回来

    def _apply(self, want, cmd, speech=False):
        moved = {}
        for pid in sorted(set(want) | set(self.state)):
            now, goal = self.state.get(pid), want.get(pid)
            if now == goal:
                continue
            try:
                self._move(pid, now, goal, cmd.get(pid, ""))
            except ProcessLookupError:
                continue
            except (OSError, subprocess.SubprocessError) as exc:  # 只跳过这一个，下一轮再试
                _log(self.run_id, f"调 {pid} 的优先级失败 {now} -> {goal}：{type(exc).__name__}")
                if now:
                    want[pid] = now
                else:
                    want.pop(pid, None)
                continue
            if goal in (YIELD, FIRST) or (goal is None and now == YIELD):
                moved.setdefault(goal, []).append(pid)
        self.state = want
        title = {YIELD: "给念话让路" if speech else "给急的让路", FIRST: "急的先跑", None: "恢复原速"}
        for goal, pids in moved.items():  # 命令行里可能有密钥：只记窗格、程序名和进程号
            names = [f"{self.planner.owned.get(pid) or (PHONE if SIMULATOR.search(cmd[pid]) else '脱离会话')} {Path(cmd[pid].split(' ', 1)[0]).name}({pid})" for pid in pids]
            _log(self.run_id, f"{title[goal]} {len(pids)} 个：{'、'.join(names)[:600]}")

    def scan(self, speech=False):
        out = self.run(["ps", "-axo", "pid=,ppid=,uid=,pgid=,command="], capture_output=True, text=True, timeout=5,
                       errors="replace")  # 命令行里会有被截断的汉字
        rows = parse(out.stdout)
        self._reap_orphans(rows)
        cmd = {r[0]: r[3] for r in rows}
        self.state = {pid: level for pid, level in self.state.items() if pid in cmd}
        heavy = pick(rows, self.uid, self.me)
        if self.lines is None:
            want = {**dict.fromkeys(heavy, LOW), **self.state}
        else:
            want = self.planner.plan(rows, self.uid, self.me, heavy, self.state, speech)
        self._apply(want, cmd, speech)
        self.planner.save()


def speaking(seconds):
    """这台电脑要念一句话，大约念这么久：马上叫醒守护线程让别的活让路，不等下一轮。"""
    global _speech
    _speech = max(_speech, time.monotonic() + seconds)
    _wake.set()


def _loop(guard):
    while True:
        _wake.clear()
        try:
            guard.scan(speech=time.monotonic() < _speech)
        except Exception as exc:  # 线程死了没人重启：任何错都只记一行，下一轮照扫
            _log(guard.run_id, f"scan 失败：{type(exc).__name__}: {str(exc)[:200]}")
        _wake.wait(INTERVAL)


def start(lines=None):
    """看板 main 调一次；幂等。lines：读各任务线标记和忙闲的函数。返回是否在跑。"""
    global _thread
    if os.environ.get("TOWER_HEAVY_GUARD") == "0":
        return False
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_loop, args=(Guard(lines=lines),), daemon=True, name="heavy-guard")
        _thread.start()
    return True
