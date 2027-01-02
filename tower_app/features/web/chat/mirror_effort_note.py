"""mirror_effort_note.py — 状态行「模型 / 思考」的补丁：/model、/effort 切换后、下一条 assistant 回复出来之前，会话记录里只有一条
`<local-command-stdout>Set model to … / Set effort level to low …`，assistant 记录上还是旧值；读到这条就用它，下一轮回复出来后自然回到 assistant 记录上的值。
在跑时切换连这一条都不写，而且眼下这条、甚至这一轮后面的回复仍带旧值：由切换的地方 remember() 记下来，用上新值的回复或新一轮的回复出来就作废。
记号同时存一份盘（.local/effort-note.json，只有记录路径和档位）：看板一天重启几十次，丢了页面会跳回旧值。
在跑时又去终端手打命令切了一次认不出来，下一句回复出来就对了。"""
import json
import os
import re
import threading
from pathlib import Path

from tower_app.features.web.core import fail_log, safe_save

TAIL = 512 * 1024
_C, _LOCK = {}, threading.Lock()
_NOTE = {}  # (会话记录路径, "model"/"effort") -> [新值, 已看到的字节数, 这一轮结束了没有]
_READ = []  # 非空 = 盘上那份已经读进来了
SET = re.compile(rb"Set effort level to (\w+)")
SET_MODEL = re.compile(rb"Set model to `?([\w.\[\]() -]+?)`?(?: and saved| for this session|</local)")


def pending(path):
    """在跑时记下的新档位，或最新一条主线 assistant 之后的 /effort 确认输出 -> 档位字符串；没有或读不到 None。"""
    return _noted(path, "effort") or _scan(path)[0]


def _file():
    """调用时读 TOWER_EFFORT_NOTE（测试隔离用），默认主仓库 .local/。"""
    if override := os.environ.get("TOWER_EFFORT_NOTE"):
        return Path(override)
    import tower_app.features.web.core.mirror_docs as docs
    return docs.main_repo() / ".local" / "effort-note.json"


def _notes():
    """头一次用到时读回盘上那份；没有或写坏了当没有记号。调用方已在锁内。"""
    if not _READ:
        _READ.append(True)
        try:
            _NOTE.update({(path, kind): [value, size, ended] for path, kind, value, size, ended in json.loads(_file().read_text(encoding="utf-8"))})
        except (OSError, ValueError, TypeError):
            pass
    return _NOTE


def remember(path, size, kind, value):
    """在跑时切了模型 / 档位：size 是切之前会话记录的长度，之后写的才用来判断用上了没有。"""
    with _LOCK:
        notes = _notes()
        notes.pop((path, kind), None)
        notes[path, kind] = [value, size, False]
        if len(notes) > 256:
            notes.pop(next(iter(notes)))
        try:  # 作废时不用再存：重启后从这个位置重读一遍，照样作废
            safe_save.write(_file(), json.dumps([[*key, *was] for key, was in notes.items()], ensure_ascii=False))
        except OSError:
            fail_log.note()


def _noted(path, kind):
    """记号还作数就返回记下的值：只读新增的整行，看到用上新值的回复、新一轮的回复、或后来又在终端切过就作废。"""
    with _LOCK:
        note = _notes().get((path, kind))
        if not note:
            return None
        try:
            with open(path, "rb") as f:
                f.seek(note[1])
                new = f.read()
        except OSError:
            return None
        new = new[:new.rfind(b"\n") + 1]
        for ln in new.split(b"\n"):
            if b'"type":"assistant"' in ln and b'"isSidechain":true' not in ln:
                if note[2] or _uses(ln, kind, note[0]):
                    del _NOTE[path, kind]
                    return None
            elif b"tool_result" in ln:
                continue
            elif b"local-command-stdout" in ln and (SET if kind == "effort" else SET_MODEL).search(ln):
                del _NOTE[path, kind]
                return None
            elif b'"subtype":"turn_duration"' in ln or b'"type":"user"' in ln and b'"text":"[Request interrupted by user' in ln:  # 被打断的轮次大多没有前一种
                note[2] = True
        note[1] += len(new)
        return note[0]


def _uses(ln, kind, value):
    """这条回复是不是已经用上了记下的值。"""
    try:
        row = json.loads(ln)
    except ValueError:
        return False
    if kind == "effort":
        return row.get("effort") == value
    base = value.partition("[")[0]  # 终端认的编号可能带 [1m]，记录里可能带日期
    return re.fullmatch(re.escape(base) + r"(-\d{8})?", str((row.get("message") or {}).get("model"))) is not None


def pending_model(path):
    """同上，在跑时记下的新模型，或 /model 的确认输出 -> 模型名或编号；没有或读不到 None。"""
    return _noted(path, "model") or _scan(path)[1]


def _scan(path):
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
        hit = _C.get(path)
        if hit and hit[0] == key:
            return hit[1]
        with open(path, "rb") as f:
            f.seek(max(0, st.st_size - TAIL))
            lines = f.read().split(b"\n")
    except (OSError, TypeError, ValueError):
        return None, None
    effort = model = None
    for ln in reversed(lines):
        if b'"type":"assistant"' in ln and b'"isSidechain":true' not in ln:
            break
        if b"local-command-stdout" not in ln:
            continue
        if effort is None and (m := SET.search(ln)):
            effort = m.group(1).decode()
        if model is None and (m := SET_MODEL.search(ln)):
            model = m.group(1).decode().strip()
    found = effort, model
    with _LOCK:
        _C[path] = (key, found)
        if len(_C) > 256:
            _C.pop(next(iter(_C)))
    return found
