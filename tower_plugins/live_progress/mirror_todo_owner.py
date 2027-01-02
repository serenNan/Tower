"""mirror_todo_owner.py — 清单项 owner（子会话的 herdr agent 名）→ 运行时、忙闲，供卡片每项右边的小标签用。
一次 `herdr agent list` 拿 pane→名字，2 秒缓存（跟会话发现同频）；取不到就空表，卡片只显示灰标签。"""
import json
import time

from tower_app.features.web.core import fail_log
from tower_app import term

TTL = 2.0
_CACHE = [0.0, {}]


def panes():
    """{herdr agent 名 / pane id: {"name","agent","pane","run"}}；herdr 不可用给空表。"""
    now = time.monotonic()
    if now - _CACHE[0] < TTL:
        return _CACHE[1]
    out = {}
    try:
        rows = ((json.loads(term._hd("agent", "list", timeout=5).stdout or "{}").get("result") or {})
                .get("agents") or [])
    except Exception:  # herdr 没跑、超时、JSON 变了都只影响标签，不能让会话页挂掉
        fail_log.note()
        rows = []
    for a in rows:
        if not isinstance(a, dict) or not a.get("pane_id"):
            continue
        name = str(a.get("name") or "")
        info = {"name": name or str(a["pane_id"]), "agent": str(a.get("agent") or ""),
                "pane": str(a["pane_id"]), "run": a.get("agent_status") == "working"}
        out[str(a["pane_id"])] = info
        if name:
            out[name] = info
    _CACHE[:] = [now, out]
    return out


def owners(names):
    """清单里的 owner 名 -> {"name","agent","pane","run"}；找不到的那个不出现（前端画灰标签）。"""
    if not names:
        return {}
    tab = panes()
    return {str(n): tab[str(n)] for n in names if str(n) in tab}
