"""Claude Code 全局默认设置（~/.claude/settings.json）快照与还原。"""
import copy
import json
import os
from pathlib import Path

from tower_app.features.web.core import safe_save

KEYS = ("model", "effortLevel", "modelSettings")
_ABSENT = object()


def path():
    return Path(os.environ.get("TOWER_CLAUDE_DIR") or os.path.expanduser("~/.claude")) / "settings.json"


def _load(p):
    """-> dict；文件不存在 None；读不了或不是 JSON 对象抛 ValueError/OSError。"""
    try:
        text = Path(p).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    d = json.loads(text)
    if not isinstance(d, dict):
        raise ValueError("settings.json 不是 JSON 对象")
    return d


def snapshot():
    """-> {"exists", "keys": {键: 原值}}（原来没有的键不在 keys 里）；读不了返回 None（调用方别切）。"""
    try:
        d = _load(path())
    except (OSError, ValueError):
        return None
    return {"exists": d is not None, "keys": {k: copy.deepcopy(d[k]) for k in KEYS if d and k in d}}


def _revert(new, old):
    """把 new 里相对 old 变了的叶子改回 old；old 没有的键删掉、old 有而 new 没有的补回。返回新值或 _ABSENT。"""
    if old is _ABSENT:
        return _ABSENT
    if not (isinstance(new, dict) and isinstance(old, dict)):
        return copy.deepcopy(old)
    out = {k: _revert(new[k], old[k]) for k in new if k in old}
    out.update({k: copy.deepcopy(v) for k, v in old.items() if k not in out})
    return out


def _write(p, d):
    real = os.path.realpath(p)  # 文件刚被删掉就报错，不凭空建一份
    safe_save.write(real, json.dumps(d, indent=2, ensure_ascii=False) + "\n", mode=os.stat(real).st_mode & 0o7777, sync=True)


def restore(snap):
    """-> (ok, 原因)；snap 为 snapshot() 的返回。没变化不写文件。"""
    p = path()
    try:
        cur = _load(p)
        if cur is None:
            return True, ""
        new = {k: v for k, v in cur.items()}
        for k in KEYS:
            v = _revert(cur.get(k, _ABSENT), snap["keys"].get(k, _ABSENT))
            if v is _ABSENT:
                new.pop(k, None)
            else:
                new[k] = v
        if new == cur:
            return True, ""
        if not snap["exists"] and not new:
            os.remove(p)
        else:
            _write(p, new)
    except (OSError, ValueError) as e:
        return False, f"{type(e).__name__}: {e}"
    return True, ""
