"""Codex：真源是 developer 消息里的 <command_sessions> 快照（每次整体覆盖上一份）。

没有快照时退回 exec_command 结果里「Process running with session ID N」的固定开头，
配 write_stdin 轮询到「Process exited」。命令自己输出里出现同样字样不算。会话编号会被复用，所以结束只清不留底。
"""
import json
import re

from tower_app.features.sessions.bgtasks import book as bk

TTL = 1800  # 一直没有快照/轮询证据就不再当在跑
TAIL = 4 * 1024 * 1024  # 只读文件尾部这么多字节
SNAP = re.compile(r"<command_sessions>(.*?)</command_sessions>", re.S)
SESSION = re.compile(r"^\s*(\d+):\s*(running|exited|exited;\s*poll to collect)\b", re.M)
HEAD = r"\A(?:Output:\n)?Chunk ID: \S+\nWall time: [^\n]*\n"
RUN = re.compile(HEAD + r"Process running with session ID (\d+)\n")
EXIT = re.compile(HEAD + r"Process exited with (?:code (-?\d+))?")
MARKS = tuple(m.encode() for m in (
    "Process running with session ID", "Process exited with", '"exec_command"', '"write_stdin"',
    "CommandExecution", "<command_sessions>"))


def _start(book, sid, ts, label=""):
    settle(book, sid)  # 编号被新命令复用：上一条不会再有退出码了
    bk.start(book, bk.Task(sid, "command", ts, TTL, label))


def _end(book, sid, code, failed=False):
    if sid in book.get("gone", ()):
        book["open"].setdefault(sid, book["gone"].pop(sid))
    bk.end(book, sid, "failed" if code or failed else "completed", reused=True, code=code)


def settle(book, sid=None):
    """快照说结束了、却一直没人去取结果的：只知道结束，不猜成败。"""
    gone = book.get("gone") or {}
    for key in [sid] if sid else list(gone):
        if key in gone:
            book["log"].append((gone.pop(key), "ended", None))


def _snapshot(book, body, ts):
    run = {sid for sid, state in SESSION.findall(body) if state == "running"}
    for sid in [s for s in book["open"] if s not in run]:
        if "log" in book:  # 退出码要等随后的轮询才知道，先记着
            book.setdefault("gone", {})[sid] = book["open"][sid]
        book["open"].pop(sid)
    for sid in run:
        _start(book, sid, ts, book["open"][sid].label if sid in book["open"] else "")


def _call(book, call, p, ts):
    raw = p.get("arguments")
    try:
        args = json.loads(raw) if isinstance(raw, (str, bytes, bytearray)) else raw
    except ValueError:
        return
    if not isinstance(args, dict):
        return
    if p.get("name") == "exec_command":
        book["calls"][call] = ("exec", ts, str(args.get("cmd") or "")[:bk.LABEL_MAX])
    elif p.get("name") == "write_stdin":
        sid = args.get("session_id")
        if isinstance(sid, (int, str)) and not isinstance(sid, bool):
            book["calls"][call] = ("poll", str(sid), "")


def _text(body):
    if isinstance(body, str):
        return body
    parts = body if isinstance(body, (list, tuple)) else []
    return "".join(b["text"] for b in parts if isinstance(b, dict) and isinstance(b.get("text"), str))


def _output(book, call, p, ts):
    text = _text(p.get("output"))
    what, val, label = book["calls"].pop(call, None) or ("", None, "")
    m = RUN.match(text)
    if what == "exec" and m:
        _start(book, m[1], val or ts, label)
    elif what == "poll":
        if m and m[1] == val:
            _start(book, val, ts, book["open"][val].label if val in book["open"] else "")  # 还在跑：刷新时间
        elif out := EXIT.match(text):
            _end(book, val, int(out[1]) if out[1] else None, failed=not out[1])  # 没有退出码＝被信号打断


def feed(book, row, ts):
    p = row.get("payload")
    if not isinstance(p, dict):
        return
    kind, call = p.get("type"), p.get("call_id")
    if kind == "message" and p.get("role") == "developer":
        for body in SNAP.findall(_text(p.get("content"))):
            _snapshot(book, body, ts)
    elif kind == "function_call" and isinstance(call, str):
        _call(book, call, p, ts)
    elif kind == "function_call_output" and isinstance(call, str):
        _output(book, call, p, ts)
    elif kind == "item_completed":
        it = p.get("item")
        if isinstance(it, dict) and it.get("type") == "CommandExecution" and it.get("status") in ("completed", "failed"):
            pid = it.get("process_id")
            if isinstance(pid, (int, str)) and not isinstance(pid, bool):
                code = it.get("exit_code")
                _end(book, str(pid), code if isinstance(code, int) else None, failed=it["status"] == "failed")
