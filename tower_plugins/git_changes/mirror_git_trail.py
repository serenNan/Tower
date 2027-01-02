"""会话自己留下的「在哪棵树干活」痕迹：进出工作树的记录（增量读）和命令实际所在的目录。

Claude 会话记录自带 `worktree-state` 事件：进树时写明路径、分支、起点提交，退出时为空，之后反复重写。
这里只按字节增量找这类行，不解析其余内容；命令只认 `cd <绝对路径>` / `git -C <绝对路径>` 的字面量，不执行。
"""
import json
import mmap
import os
import re
import threading
from datetime import datetime

from tower_app.features.web.core import fail_log
import tower_plugins.git_changes.mirror_git_cache_lru as lru

BLOCK = 4 * 1024 * 1024
RESULT = (b'"tool_use_id"', b'"toolCallId"', b'_call_output"')     # Claude / pi / Codex 的结果行
RESULT_SPAN = 32 * 1024 * 1024  # 结果离调用再远也不会超过这么多字节
MAX_RUNS = 40
MARK = b'"type":"worktree-state"'
MARK_SPACED = b'"type": "worktree-state"'   # 带空格的 JSON 写法
STAMP = re.compile(rb'"timestamp": ?"(\d{4}-[^"]{10,40})"')
WHERE = re.compile(r"""(?:^|[;&|\n(]\s*)cd\s+("[^"\n]+"|'[^'\n]+'|[^\s;&|)]+)|(?:^|[;&|\n(]\s*)git\s+-C\s+("[^"\n]+"|'[^'\n]+'|[^\s;&|)]+)""")
_STATE, _LOCK = {}, threading.Lock()


def forget():
    """只给测试用：清空增量进度。"""
    with _LOCK:
        _STATE.clear()


def epoch(text):
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return 0.0


def _blocks(fh, pos):
    """从 pos 起按整行切块：-> (块起点, 块内容)；末尾没写完的半行不给，下次再读。"""
    fh.seek(pos)
    carry = b""
    while True:
        data = fh.read(BLOCK)
        if not data:
            return
        buf = carry + data
        cut = buf.rfind(b"\n") + 1
        if cut:
            yield pos, buf[:cut]
            pos += cut
        carry = buf[cut:]


def _events(start, buf):
    """块里的进出记录 -> (行起点, 行终点, worktreeSession|None)；引用在别处文本里的不算。"""
    for mark in (MARK, MARK_SPACED):
        at = buf.find(mark)
        while at >= 0:
            a, b = buf.rfind(b"\n", 0, at) + 1, buf.find(b"\n", at)
            try:
                row = json.loads(buf[a:b])
            except ValueError:
                row = {}
            if isinstance(row, dict) and row.get("type") == "worktree-state":
                tree = row.get("worktreeSession")
                yield start + a, start + b, tree if isinstance(tree, dict) else None
            at = buf.find(mark, b)


def runs(path):
    """-> [{branch, path, base, start, end, closed}]，按时间先后；同一棵树连续的记录并成一段。只读新增字节。"""
    try:
        st = os.stat(path)
    except (OSError, TypeError):
        return []
    with _LOCK:
        old = lru.touch(_STATE, path)
    if old and old["size"] == st.st_size:
        return [dict(r) for r in old["runs"] if r["branch"]]
    pos, out = (old["pos"], [dict(r) for r in old["runs"]]) if old and st.st_size > old["size"] else (0, [])
    try:
        with open(path, "rb") as fh:
            for start, buf in _blocks(fh, pos):
                for a, b, tree in sorted(_events(start, buf), key=lambda e: e[0]):
                    _extend(out, a, b, tree)
                pos = start + len(buf)
    except OSError:
        fail_log.note()
        return []
    out = out[-MAX_RUNS:]
    lru.put(_STATE, path, {"size": st.st_size, "pos": pos, "runs": out}, _LOCK)
    return [dict(r) for r in out if r["branch"]]


def _extend(out, a, b, tree):
    branch = (tree or {}).get("worktreeBranch") or ""
    if out and out[-1]["branch"] == branch:
        out[-1]["end"] = b
        return
    if out:
        out[-1].update(end=a, closed=True)
    out.append({"branch": branch, "path": (tree or {}).get("worktreePath") or "",
                "base": (tree or {}).get("originalHeadCommit") or "", "start": a, "end": b, "closed": False})


class Log:
    """会话记录按时间定位的只读视图；用完即关。"""

    def __init__(self, path):
        self._fh = open(path, "rb")
        try:
            self.m = mmap.mmap(self._fh.fileno(), 0, access=mmap.ACCESS_READ)
        except ValueError:      # 空文件不能映射
            self.m = b""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.m:
            self.m.close()
        self._fh.close()

    def before(self, pos):
        """pos 之前最近一条带时间的记录的时间；没有给 0。"""
        end = pos
        while end > 0:
            start = max(0, end - 65536)
            hits = STAMP.findall(self.m[start:end])
            if hits:
                return epoch(hits[-1].decode())
            end = start + 64 if start else 0     # 边界上的时间戳别切断
        return 0.0

    def after(self, pos):
        """pos 之后最近一条带时间的记录 -> 时间；没有给 0。"""
        at = self.m.find(b'"timestamp"', pos)      # 先按字面找再核形状：长行里比正则扫快得多
        while at >= 0:
            hit = STAMP.match(self.m, at)
            if hit:
                return epoch(hit.group(1).decode())
            at = self.m.find(b'"timestamp"', at + 1)
        return 0.0

    def seek(self, when, end=False):
        """时间早于 when 的记录到哪为止（按时间追加，二分即可）：默认给偏前的行起点，end=True 给偏后的位置。"""
        lo, hi = 0, len(self.m)
        while hi - lo > 4096:
            mid = (lo + hi) // 2
            at = self.after(mid)
            if at and at < when:
                lo = mid
            else:
                hi = mid
        return hi if end else self.m.rfind(b"\n", 0, lo) + 1

    def result(self, cid, after):
        """编号为 cid 的调用的结果 -> (结果行, 时间)；还没有结果给 (b"", 0)。"""
        needle, stop = json.dumps(str(cid)).encode(), after + RESULT_SPAN
        at = self.m.find(needle, after, stop) if cid else -1
        while at >= 0:
            a, b = self.m.rfind(b"\n", 0, at) + 1, self.m.find(b"\n", at)
            line = self.m[a:len(self.m) if b < 0 else b]
            hit = STAMP.search(line) if any(k in line for k in RESULT) else None
            if hit:
                return line, epoch(hit.group(1).decode())
            at = self.m.find(needle, b, stop) if b >= 0 else -1     # 中间夹着的别的记录也会带这个编号
        return b"", 0.0

    def lines(self, start, end):
        while start < end:
            stop = self.m.find(b"\n", start)
            stop = len(self.m) if stop < 0 else stop
            yield stop, self.m[start:stop]
            start = stop + 1


def calls(row):
    """一行记录里的工具调用 -> [(id, 名字, 参数文本, 命令, 工作目录)]；Claude / pi / Codex 三种形状。"""
    out = []
    msg, body = row.get("message"), row.get("payload")
    content = msg.get("content") if isinstance(msg, dict) and msg.get("role") == "assistant" else None
    for b in content if isinstance(content, list) else []:
        if isinstance(b, dict) and b.get("type") in ("tool_use", "toolCall"):
            args = b.get("input") if b["type"] == "tool_use" else b.get("arguments")
            args = args if isinstance(args, dict) else {}
            out.append((b.get("id"), b.get("name"), args, args.get("command"), None))
    if isinstance(body, dict) and body.get("type") == "custom_tool_call":
        out.append((body.get("call_id"), body.get("name"), {"input": body.get("input")}, None, None))
    if isinstance(body, dict) and body.get("type") == "function_call" and body.get("name") == "exec_command":
        try:
            args = json.loads(body.get("arguments") or "{}")
        except (ValueError, TypeError):
            args = {}
        if isinstance(args, dict):
            out.append((body.get("call_id"), "exec_command", args, args.get("cmd"), args.get("workdir")))
    return out


def places(command, workdir=None):
    """命令里明说要去的绝对目录；相对路径、变量一律不猜。"""
    found = [workdir] if isinstance(workdir, str) else []
    if isinstance(command, str) and len(command) < 200_000:
        found += [(a or b).strip("\"'") for a, b in WHERE.findall(command)]
    return [os.path.normpath(p) for p in found if p.startswith("/") and "\0" not in p]


def commands(lines):
    """尾部行 -> [(目录, 行序)]：每条命令对同一目录只记一次。"""
    out = []
    for idx, raw in enumerate(lines):
        if not any(k in raw for k in (b'"tool_use"', b'"toolCall"', b'"exec_command"')):
            continue
        try:
            row = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(row, dict) or row.get("isSidechain"):
            continue
        for _, _, _, command, workdir in calls(row):
            out.extend((p, idx) for p in dict.fromkeys(places(command, workdir)))
    return out
