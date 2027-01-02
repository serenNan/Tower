"""用完没人关的两样东西，闲够半小时自动关：

1. iPhone 模拟器：没有测试或命令在用它、也没人开着模拟器窗口，且半小时内没装过、没打开过 App、没人对它发过命令。
   下次测试会自己再开机。
2. 会话关掉后留下的预览服务：会话窗口已不在、父进程已退出、目录是工作树或临时目录、连续半小时没人连也没在干活。

只收看板启动后亲眼见过又消失的会话。台账里没关的线（含停放）、会话换了窗口接着跑、同一工作树还有人在，都不收；
浏览器、数据库、共用代理一律不碰，哪怕是预览自己带起来的。
每 5 分钟看一次。TOWER_IDLE_SWEEP=0 关掉。日志 .local/idle-sweep.log（只记程序名、端口、目录，超 1MB 轮转）。"""
import json
import os
import re
import signal
import subprocess
import time
import uuid
from pathlib import Path

from tower_app.features.web.core import background, safe_save
from tower_app.features.web.core.mirror_perf_rusage import read_syscalls

EVERY = 300
IDLE = 1800
LOG_MAX = 1024 * 1024
ROW = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\S+)\s+(\S.*)$", re.M)
SIM = re.compile(r"^launchd_sim (.*/Devices/([0-9A-F-]{36}))/data/")
SIM_USED = re.compile(r"(?:^|/)(?:xcodebuild|simctl)(?:\s|$)|/Simulator\.app/Contents/MacOS/Simulator")
SIM_LOG = Path.home() / "Library/Logs/CoreSimulator/CoreSimulator.log"  # 每条 simctl、xcodebuild 命令都会在这留一行
SIM_LINE = re.compile(r"^(\w{3} +\d+ [\d:]{8}) \S+ com\.apple\.(?:CoreSimulator\.simctl|dt\.xcodebuild)\[", re.M)
SIM_APPS = "/data/Containers/Bundle/Application/"
RUNTIMES = re.compile(r"^(?:python[\d.]*|node|bun|deno|ruby|php|uvicorn|gunicorn|npm|npx|pnpm|yarn)$", re.I)
SHARED = re.compile(r"cdp-proxy|mirror_server\.py.*--port 8792\b")  # 各会话共用的，不归哪一个会话
KEEP = re.compile(r"chrom|firefox|webkit|safari|microsoft edge|msedge|electron|postgres|mysqld|maria|mongod|redis|docker|herdr|claude|codex|opencode", re.I)  # 预览带起来也不碰
PANE, SESSION = re.compile(r"\sHERDR_PANE_ID=(\S+)"), re.compile(r"\sCLAUDE_CODE_SESSION_ID=(\S+)")
TREE = re.compile(r".*?/worktrees/[^/]+")
SCRATCH = ("/private/tmp/", "/private/var/folders/", "/tmp/", "/var/folders/")


def seconds(text):
    """ps 的 etime（[[天-]时:]分:秒）-> 秒。"""
    days, _, rest = text.rpartition("-")
    total = 0
    for part in rest.split(":"):
        total = total * 60 + int(part)
    return total + int(days or 0) * 86400


def parse(text):
    """`ps -axo pid=,ppid=,uid=,etime=,command=` -> [(pid, ppid, uid, 已跑秒数, 命令)]。"""
    return [(int(pid), int(ppid), int(uid), seconds(age), cmd) for pid, ppid, uid, age, cmd in ROW.findall(text)]


def sockets(text):
    """`lsof -FpnT` -> ({pid: 在听的端口}, 有连接的本机端口)。"""
    listen, linked, pid, name = {}, set(), None, ""
    for line in text.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("n"):
            name = line[1:]
        elif line in ("TST=LISTEN", "TST=ESTABLISHED"):
            port = name.split("->", 1)[0].rpartition(":")[2]
            (listen.setdefault(pid, set()) if line.endswith("LISTEN") else linked).add(port)
    return listen, linked


def disposable(cwd):
    """工作树、临时目录或已删掉的目录：里面跑的服务没有长期留着的理由。"""
    return bool(cwd) and ("/worktrees/" in cwd or cwd.startswith(SCRATCH) or not os.path.isdir(cwd))


def _runtime(cmd):
    return Path(cmd.split(" ", 1)[0]).name


def _spared(cmd):
    """只看程序文件名：路径里常带 .claude/worktrees，不能拿整条命令比。"""
    path = cmd.split(" -", 1)[0]
    return bool(SHARED.search(cmd) or KEEP.search(path.rpartition("/")[2]) or "/claude/versions/" in path)


def _service(cmd):
    return bool(RUNTIMES.match(_runtime(cmd))) and not SHARED.search(cmd)


def family(rows, pid):
    """pid 自己和它带起来的进程（npm 会隔一层 sh，有的框架会改进程名）；浏览器、数据库、共用代理连同它们的子孙不算。"""
    kids, found, todo = {}, [], [pid]
    for child, parent, _, _, cmd in rows:
        if not _spared(cmd):
            kids.setdefault(parent, []).append(child)
    while todo:
        found.append(todo.pop())
        todo += kids.get(found[-1], [])
    return found


class Sweep:
    def __init__(self, panes, lines, home, run=subprocess.run, clock=time.time, kill=os.kill, sim_log=SIM_LOG, own=lambda: (),
                 awake=time.monotonic, calls=read_syscalls):
        """panes()：现有窗口 [(窗口号, 会话号, 目录…)]；lines()：台账里没关的线占着的窗口号和会话号；读不到都给 None。
        own()：看板自己最近几次查模拟器的时刻，不算有人用。"""
        self.panes, self.lines, self.home, self.run, self.clock, self.kill = panes, lines, Path(home), run, clock, kill
        self.sim_log, self.own, self.awake, self.calls = Path(sim_log), own, awake, calls  # awake：电脑睡着时不走的钟
        self.uid, self.run_id = os.getuid(), uuid.uuid4().hex[:6]
        self.sim_used = {}  # 设备 -> 最近一次看到有人用
        self.quiet = {}  # (pid, 命令) -> [从什么时候起没人用, 上次看的时刻, {进程: (系统调用次数, 空转时每秒几次)}]
        self.seen = self._load()

    def _store(self):
        return self.home / "idle-sweep.json"

    def _load(self):
        try:
            return set(json.loads(self._store().read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return set()

    def _log(self, msg):
        path = self.home / "idle-sweep.log"
        try:
            if path.exists() and path.stat().st_size > LOG_MAX:
                path.replace(path.with_suffix(".log.1"))
            with path.open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%m-%d %H:%M:%S')} {self.run_id} {msg}\n")
        except OSError:
            pass

    def _out(self, *cmd):
        r = self.run(list(cmd), capture_output=True, text=True, timeout=20, errors="replace")
        return r.stdout or ""

    def step(self):
        rows = parse(self._out("ps", "-axo", "pid=,ppid=,uid=,etime=,command="))
        self.simulators(rows)
        self.previews(rows)

    # —— 模拟器 ——
    def _last_used(self, device, root, rows, booted, now):
        """这台最近一次开机、装 App、打开 App 或有人在用是什么时候。小组件会被系统自己拉起，不算。"""
        apps = root + SIM_APPS
        times = [now - booted, self.sim_used.get(device, 0)]
        times += [now - age for _, _, _, age, cmd in rows if apps in cmd and ".appex/" not in cmd]
        try:
            times += [os.stat(apps).st_mtime] + [e.stat().st_mtime for e in os.scandir(apps)]
        except OSError:
            pass  # 还没装过 App
        return max(times)

    def _commanded(self, now):
        """别人最近一次发模拟器命令的时刻：截图、开链接一两秒就完，隔几分钟看一眼进程是看不到的。看不出给 0。"""
        try:
            with self.sim_log.open("rb") as f:
                f.seek(max(0, os.fstat(f.fileno()).st_size - 256 * 1024))
                text = f.read().decode("utf-8", "replace")
        except OSError:
            return 0
        year, own, last = time.localtime(now).tm_year, list(self.own()), 0
        for stamp in dict.fromkeys(SIM_LINE.findall(text)):
            at = time.mktime(time.strptime(f"{year} {stamp}", "%Y %b %d %H:%M:%S"))
            if at > now + 86400:  # 日志不写年份：刚跨年时，去年十二月的行会落到将来
                at = time.mktime(time.strptime(f"{year - 1} {stamp}", "%Y %b %d %H:%M:%S"))
            if all(abs(at - mine) > 5 for mine in own):
                last = max(last, at)
        return last

    def simulators(self, rows):
        now = self.clock()
        devices = {m[2]: (m[1], age) for _, _, uid, age, cmd in rows if uid == self.uid and (m := SIM.match(cmd))}
        self.sim_used = {d: at for d, at in self.sim_used.items() if d in devices}
        if not devices:
            return
        if any(SIM_USED.search(row[-1]) for row in rows):
            self.sim_used = dict.fromkeys(devices, now)
            return
        commanded = self._commanded(now)
        for device, (root, booted) in devices.items():
            idle = now - max(commanded, self._last_used(device, root, rows, booted, now))
            if idle < IDLE:
                continue
            r = self.run(["xcrun", "simctl", "shutdown", device], capture_output=True, text=True, timeout=60)
            err = "" if r.returncode == 0 else " err=" + (r.stderr or "").strip()[:200]
            self._log(f"模拟器 {device} 闲了 {int(idle / 60)} 分钟，关机 rc={r.returncode}{err}")

    # —— 会话关掉后留下的预览 ——
    def _live(self):
        """-> (已经不在的窗口, 还算数的会话号, 有人在的工作树)；有一样读不到就给 None，这轮不动。"""
        panes, lines = self.panes(), self.lines()
        if not panes or lines is None:
            return None
        now = {pane for pane, *_ in panes}
        if not now <= self.seen:
            self.seen |= now
            safe_save.write(self._store(), json.dumps(sorted(self.seen)))
        trees = {m[0] for _, _, *cwds in panes for cwd in cwds if (m := TREE.match(cwd or ""))}
        return self.seen - now - lines, {sid for _, sid, *_ in panes if sid} | lines, trees

    def _owners(self, pids):
        """进程 -> (起它的窗口, 会话)。-E 带出整份环境变量（可能有密钥）：只取这两个号，原文不记日志。"""
        found = {}
        for line in self._out("ps", "-E", "-ww", "-o", "pid=,command=", "-p", ",".join(map(str, pids))).splitlines():
            pane, session = PANE.search(line), SESSION.search(line)
            if pane:
                found[int(line.split(None, 1)[0])] = pane[1], session and session[1]
        return found

    def _cwds(self, pids):
        found, pid = {}, None
        for line in self._out("lsof", "-a", "-p", ",".join(map(str, pids)), "-d", "cwd", "-Fpn").splitlines():
            if line.startswith("p"):
                pid = int(line[1:])
            elif line.startswith("n"):
                found[pid] = line[1:]
        return found

    def _left_behind(self, rows):
        """-> [(pid, 命令, 窗口, 端口, 目录, 它和它带起来的进程)]，只列没人连的。"""
        live = self._live()
        mine = {pid: cmd for pid, ppid, uid, _, cmd in rows if ppid == 1 and uid == self.uid and _service(cmd)}
        if not live or not live[0] or not mine:
            return []
        gone, sessions, trees = live
        listen, linked = sockets(self._out("lsof", "-a", "-u", str(self.uid), "-nP", "-iTCP", "-FpnT"))
        group = {pid: family(rows, pid) for pid in mine}
        ports = {pid: set().union(*(listen.get(p, ()) for p in group[pid])) for pid in mine}
        idle = [pid for pid in mine if ports[pid] and not ports[pid] & linked]
        owners = self._owners(idle) if idle else {}
        idle = [pid for pid in idle if pid in owners and owners[pid][0] in gone and owners[pid][1] not in sessions]
        cwds = self._cwds(idle) if idle else {}
        return [(pid, mine[pid], owners[pid][0], sorted(ports[pid]), cwds[pid], group[pid]) for pid in idle
                if disposable(cwds.get(pid)) and not ((m := TREE.match(cwds[pid])) and m[0] in trees)]

    def _resting(self, key, group, now):
        """这个预览已经闲了多久。来访的人连一下就走，抽查看不到连接；但空转时系统调用次数很稳，打开一个小文件就多出约 20 次。
        各进程跟自己的空转速度比，中途换掉的子进程从头量。拿不准就当有人用：宁可不收。"""
        at = self.awake()
        since, last, before = self.quiet.get(key, (now, at, {}))
        counts, span = {}, at - last
        for pid in group:
            n = self.calls(pid)
            if n is None:
                continue
            was, base = before.get(pid, (n, None))
            if span > 0 and pid in before:
                if base is not None and n - was > base * span * 1.01 + 10:
                    since = now
                base = (n - was) / span if base is None else min(base, (n - was) / span)
            counts[pid] = n, base
        self.quiet[key] = since, at, counts
        return now - since

    def previews(self, rows):
        now = self.clock()
        left = self._left_behind(rows)
        self.quiet = {key: self.quiet[key] for pid, cmd, *_ in left if (key := (pid, cmd)) in self.quiet}
        for pid, cmd, pane, ports, cwd, group in left:
            if self._resting((pid, cmd), group, now) < IDLE:
                continue
            for target in group:
                try:
                    self.kill(target, signal.SIGTERM)
                    result = "已请它退出"
                except ProcessLookupError:
                    result = "已经不在"
                except OSError as exc:
                    result = f"没关成 {type(exc).__name__}"
                self._log(f"会话 {pane} 已关，预览 {_runtime(cmd)}({target}) 端口 {','.join(ports)} 目录 {cwd[-80:]}：{result}")


def open_lines(path):
    """台账里没关的线（含停放）占着的窗口号和会话号；台账读不到给 None。"""
    try:
        tasks = [t for t in json.loads(Path(path).read_text(encoding="utf-8"))["tasks"] if t.get("state") != "closed"]
        marks = {t.get(k) for t in tasks for k in ("pane", "session")} | {(t.get("parked") or {}).get("old_pane") for t in tasks}
        return {mark for mark in marks if mark}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def start(panes, home, own):
    """看板 main 调一次。panes：读现有窗口的函数；home：主仓库的 .local；own：看板自己查模拟器的时刻。"""
    if os.environ.get("TOWER_IDLE_SWEEP") == "0":
        return
    home = Path(home)
    background.every(Sweep(panes, lambda: open_lines(home / "tasks.json"), home, own=own).step, EVERY, first=60, name="idle-sweep")
