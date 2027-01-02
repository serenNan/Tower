"""总管名单：每分钟把在线总管的会话号写给钩子看；插件关掉就清空，钩子随之什么都不做。"""
import re
import threading

import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core import background, mirror_preview
from tower_plugins.bots import store
from tower_plugins.hub_gate import gate

EVERY = 60
_SID = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
_stop = None


def bosses(groups):
    """-> {会话号: 名字}。"""
    data = store.load()
    named = {b["name"]: b for b in data["bots"].values()}
    out = {}
    for _, panes in groups:
        for p in panes:
            name = str(p.get("name") or "").strip()
            bot = named.get(name) or store.guess(name, data["gone"])
            if bot and bot["boss"] and _SID.match(str(p.get("sid") or "")):
                out[p["sid"]] = name
    return out


def write(names):
    folder = gate.home()
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        if old.is_file() and "." not in old.name and old.name not in names:
            old.unlink()
    for sid, name in names.items():
        file = folder / sid
        if not file.is_file() or file.read_text(encoding="utf-8") != name:
            file.write_text(name, encoding="utf-8")


def step():
    groups = sess.sessions(stale_ok=True)
    if groups is not None:  # 读不到会话列表：名单先不动
        write(bosses(groups))


def start():
    global _stop
    if mirror_preview.active() or _stop:
        return
    _stop = threading.Event()
    background.every(step, EVERY, first=5, name="hub-gate", stop_event=_stop)


def stop():
    global _stop
    if _stop:
        _stop.set()
        _stop = None
        if gate.home().is_dir():
            write({})
