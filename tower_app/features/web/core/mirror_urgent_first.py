"""「急」的任务线资源优先：它干活时，别的任务线会话跑的命令降到后台优先级让路，停下满 HOLD 秒就恢复。

普通用户调不高优先级，所以「优先」靠别人让。只算「谁该在哪一档」，升降由 mirror_heavy_guard 执行；
会话主进程、MCP 服务、常驻台、看板和用户的应用都不动。TOWER_URGENT_FIRST=0 关掉。
这台电脑念话的那几秒，所有任务线的命令（含「急」的）和开着的模拟手机都让路，不然放音断断续续。
让过路的进程组记在 .local/urgent-yield.json，看板重启后照着恢复。"""
import json
import os
import re
import time
from collections import namedtuple
from pathlib import Path

from tower_app.features.web.core import safe_save

STALE = 600  # 停下后最近一条后台命令也跑满这么久，就不算在干活
HOLD = 30.0  # 「急」的停下后再等这么久才恢复，免得一停一跑来回切
SWEEP = 3  # 恢复后再复查几轮：升降那一瞬间新起的子进程继承了后台档，当轮看不到
LOW, YIELD, FIRST = "low", "yield", "first"  # 重活常驻后台 / 临时让路 / 急会话的重活：排在界面之后、别人之前
UNSURE = "unsure"  # 可能还在后台档：该让就再降一次，不该让就恢复
AGENTS = {"claude", "codex", "agy", "pi", "opencode"}
SHELL = re.compile(r"^\S*?(?:zsh|bash|sh)\s+-\w*c\b")  # 会话跑命令都经 shell；直接起的 node 之类是 MCP 服务
# 模拟手机和 Xcode 画界面的工具：不挂在任何会话下面。只认程序自己的路径，参数里提到的不算
SIMULATOR = re.compile(r"^(?:launchd_sim\s|/\S*/CoreSimulator(?:\.framework)?/|/\S*SimulatorRuntime|/\S*/Xcode\S*\.app/Contents/Developer/usr/bin/(?:ibtoold|actool)\s)")
PHONE = "模拟手机"
PANE = re.compile(r"^\s*(\d+)\s.*\sHERDR_PANE_ID=(\S+)", re.M)

Line = namedtuple("Line", "urgent working task")


def _working(pane, info):
    """真在干活：只挂着监视器、或后台命令都跑了很久的不算，免得别人一直让；挂着旧服务又新起一条的算。"""
    if pane.get("line_bg") == "shell":
        stale = "shell_min" in info and time.time() - info.get("bg_last", 0) >= STALE  # 最早和最近的都够久
        if stale or not info.get("cmds"):
            return False
    return pane.get("line") == "run"


def read(sessions, info):
    """会话列表 -> {窗格: Line}；读不到返回 None。执行者跟着组长的标记走（line_status 已归好）。"""
    groups = sessions()
    if groups is None:
        return None
    return {p["id"]: Line(p.get("line_tag") == "urgent", _working(p, info(p.get("line_root"))), bool(p.get("line_task")))
            for _, panes in groups for p in panes}


class Planner:
    def __init__(self, run, clock, lines, store):
        self.run, self.clock, self.lines, self.store = run, clock, lines, store
        self.panes = {}  # 会话主进程 -> 窗格（没有就是 None）
        self.owned = {}  # 会话跑的命令 -> 窗格
        self.groups = self.saved = None  # 让过路的进程组 -> 窗格；放到后台、脱离会话的靠它认
        self.clean = set()  # 已经恢复过的，不再重复
        self.until, self.sweep = None, SWEEP  # 让路到什么时候 / 还要复查几轮（刚启动也查：上一个看板可能降过）

    def _load(self):
        try:
            self.groups = {int(pgid): pane for pgid, pane in json.loads(self.store().read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError):
            self.groups = {}

    def save(self):
        if self.groups is not None and self.groups != self.saved:
            safe_save.write(self.store(), json.dumps(self.groups))
            self.saved = dict(self.groups)

    def _find_panes(self, rows, uid):
        mains = {pid for pid, _, owner, cmd, _ in rows if owner == uid and Path(cmd.split(" ", 1)[0]).name in AGENTS}
        self.panes = {pid: pane for pid, pane in self.panes.items() if pid in mains}
        fresh = sorted(mains - set(self.panes))
        if fresh:  # -E 带出整份环境变量（可能有密钥）：只取窗格编号，原文不记日志
            out = self.run(["ps", "-E", "-ww", "-o", "pid=,command=", "-p", ",".join(map(str, fresh))],
                           capture_output=True, text=True, timeout=5, errors="replace").stdout
            self.panes.update({**dict.fromkeys(fresh), **{int(pid): pane for pid, pane in PANE.findall(out)}})

    def _commands(self, rows):
        """{进程: 窗格}：各会话经 shell 跑的命令和它们的子孙，命令里再起的 AI 也算；碰到别的窗格的会话就停。"""
        kids, found = {}, {}
        for pid, ppid, _, cmd, _ in rows:
            kids.setdefault(ppid, []).append((pid, cmd))
        for main, pane in self.panes.items():
            todo = [pid for pid, cmd in kids.get(main, ()) if SHELL.match(cmd)] if pane else []
            while todo:
                pid = todo.pop()
                if self.panes.get(pid) in (None, pane) and pid not in found:
                    found[pid] = pane
                    todo += [kid for kid, _ in kids.get(pid, ())]
        return found

    def plan(self, rows, uid, me, heavy, state, speech=False):
        """-> {进程: 档位}，只列该有档位的；speech：这台电脑正在念话；state 是现在各进程的档位，发现「可能还在后台档」的会补进去。"""
        off = os.environ.get("TOWER_URGENT_FIRST") == "0"
        lines, speech = {} if off else self.lines(), speech and not off
        if lines is None:  # 一时读不到：保持现状，新来的重活照旧进后台
            return {**dict.fromkeys(heavy, LOW), **state}
        if self.groups is None:
            self._load()
        self._find_panes(rows, uid)
        self.owned, now = self._commands(rows), self.clock()
        if any(line.urgent and line.working for line in lines.values()):
            self.until = now + HOLD
        busy = self.until is not None and now < self.until
        yields = {pane for pane, line in lines.items() if line.task and (speech or busy and not line.urgent)}
        if speech:
            yields.add(PHONE)
        want = {}
        for pid, _, owner, cmd, pgid in rows:
            if owner != uid or pid == me:
                continue
            pane, level = self.owned.get(pid), state.get(pid)
            if pane:
                urgent = pane in lines and lines[pane].urgent
                if pid in heavy and not (urgent and speech and pane in yields):
                    want[pid] = FIRST if urgent else LOW
                    continue
                if self.sweep and not level and pid not in self.clean:
                    state[pid] = UNSURE
                if pane in yields:
                    want[pid], self.groups[pgid] = YIELD, pane
            elif level in (LOW, FIRST):  # 脱离会话的保持原档
                want[pid] = level
            elif pid in heavy:
                want[pid] = LOW
            elif (speech or self.sweep and not level and pid not in self.clean) and SIMULATOR.search(cmd):
                if speech:
                    want[pid], self.groups[pgid] = YIELD, PHONE
                else:  # 它不停地起新进程、各自成一组：念完那会儿刚冒出来的靠名字认
                    state[pid] = UNSURE
            elif pgid in self.groups and pid not in self.clean:
                state.setdefault(pid, UNSURE)
                if self.groups[pgid] in yields:  # 只等着恢复，不再主动降
                    want[pid] = state[pid]
        undone = {pid for pid, level in state.items() if level in (YIELD, UNSURE) and pid not in want}
        self.sweep = SWEEP if any(state[pid] == YIELD for pid in undone) else max(0, self.sweep - 1)
        self.clean = ((self.clean | undone) - set(want)) & {row[0] for row in rows}
        groups = {row[4] for row in rows}
        self.groups = {pgid: pane for pgid, pane in self.groups.items() if pgid in groups and (self.sweep or pane in yields)}
        return want
