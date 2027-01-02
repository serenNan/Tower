"""mirror_backlog.py — 待办事项：读写 Tower 主仓库 .local/待办事项.md（用户、总管和各会话共用的一份清单）。
文件格式就是 markdown 勾选清单：「- [ ] 内容（MM-DD 加）」，未完成在前；人和会话都可以直接改文件，这里只认 - [ ] / - [x] 行，其余行原样保留。
写入加独立 .lock 文件锁，先写临时文件再 os.replace。改哪一条按「序号 + 原文」双重定位，文件被别处改过对不上就拒绝。"""
import datetime as dt
import os, re
from pathlib import Path

import tower_app.features.web.core.mirror_docs as docs
from tower_app.features.web.core import mirror_plugins
import tower_app.features.notify.reminders.mirror_remind_file as rfile
from tower_app.features.notify.reminders.mirror_remind_file import lines as read_lines

HEAD = "# 待办事项\n\n用户随手记的想法，后续来做。总管和各会话说起「待办事项」就读这里；格式：- [ ] 内容（MM-DD 加），做完改 - [x]。\n\n"
ITEM = re.compile(r"^- \[( |x|X)\] (.+)$")
MAX = 500


def path():
    return Path(os.environ.get("TOWER_TODO_FILE") or docs.main_repo() / ".local" / "待办事项.md")


def _lines():
    try:
        return read_lines()
    except OSError:
        return []


def items():
    """-> [(序号, 是否完成, 内容)]，序号是在文件里的第几条勾选行。"""
    return [(i, m.group(1) != " ", m.group(2)) for i, m in enumerate(m for m in map(ITEM.match, _lines()) if m)]


def _plain_change(op, idx=None, text="", today=None):
    """提醒插件未启用时的纯 Markdown 兜底读写。"""
    text = " ".join(str(text or "").split())

    def fn(raw, meta):
        lines = raw.decode("utf-8").splitlines()
        rows = [(n, m) for n, line in enumerate(lines) if (m := ITEM.match(line))]
        if op == "add":
            if not 0 < len(text) <= MAX:
                return raw, meta, False
            base = raw.decode("utf-8") if raw else HEAD
            sep = "" if not base or base.endswith("\n") else "\n"
            return (base + sep + f"- [ ] {text}（{(today or dt.date.today()):%m-%d} 加）\n").encode(), meta, True
        if op in ("done", "undo", "del") and isinstance(idx, int) and not isinstance(idx, bool) and 0 <= idx < len(rows) and rows[idx][1].group(2) == text:
            n, m = rows[idx]
            if op == "del":
                del lines[n]
            else:
                lines[n] = f"- [{'x' if op == 'done' else ' '}] {m.group(2)}"
            return ("\n".join(lines) + ("\n" if lines else "")).encode(), meta, True
        return raw, meta, False

    return rfile.transact(fn)


def edit_plain(idx, original, text):
    clean = " ".join(str(text or "").split())
    if not 0 < len(clean) <= MAX:
        return False

    def fn(raw, meta):
        lines = raw.decode("utf-8").splitlines()
        rows = [(n, m) for n, line in enumerate(lines) if (m := ITEM.match(line))]
        if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < len(rows) or rows[idx][1].group(2) != original:
            return raw, meta, False
        n, m = rows[idx]
        lines[n] = f"- [{m.group(1)}] {clean}"
        return ("\n".join(lines) + ("\n" if lines else "")).encode(), meta, True

    return rfile.transact(fn)


def change(op, idx=None, text="", today=None):
    """op: add / done / undo / del。成功返回 True；参数不对或文件已被别处改过返回 False。"""
    got = mirror_plugins.ask("remind.todo_change", op, idx, text, today, default=None, safe=True)
    return _plain_change(op, idx, text, today) if got is None else bool(got)
