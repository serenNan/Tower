"""store.py — 常用词清单：[{id, name, text}]，新加的排最前。没存过时先给几条现成的。"""
import fcntl
import json
import os
import uuid
from pathlib import Path

from tower_app.features.web.core import safe_save
from tower_app.plugin_api import Refused

ROOT = Path(__file__).resolve().parents[2]
NAME_MAX, TEXT_MAX, COUNT_MAX = 12, 4000, 60
SEED = (
    ("收尾", "本会话收尾关掉吧。关之前确认没有没合的改动，有就先告诉我。"),
    ("合并重启", "审核和测试都过了就合并，重启后告诉我结果。"),
    ("截图看看", "把改好的页面截图给我看，电脑和手机都要，深色浅色各一张。"),
    ("先出预览", "先出 2–3 套可交互预览，我选了再动手。"),
    ("说大白话", "用大白话重新说一遍：结论是什么，要我做什么。"),
)


def path():
    return Path(os.environ.get("TOWER_PHRASES_FILE") or ROOT / ".local/phrases.json")


def _ok(row):
    return isinstance(row, dict) and all(isinstance(row.get(k), str) and row[k] for k in ("id", "name", "text"))


def load():
    try:
        rows = json.loads(path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return [{"id": f"seed{i}", "name": n, "text": t} for i, (n, t) in enumerate(SEED, 1)]
    except (OSError, ValueError) as exc:
        raise Refused("常用词清单读不出来，先别改，免得盖掉原来的") from exc
    if not isinstance(rows, list) or not all(_ok(r) for r in rows):
        raise Refused("常用词清单的格式不对，先别改，免得盖掉原来的")
    return rows


def _change(edit):
    """锁内读、改、写，返回新的一份。"""
    file = path()
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(file.with_name(file.name + ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = edit(load())
        safe_save.write(file, json.dumps(rows, ensure_ascii=False, indent=1))
    return rows


def save(name, text, pid=""):
    """pid 空串是新加。"""
    name, text = " ".join(name.split()), text.strip()
    if not name or not text:
        raise Refused("短名和内容都要写")
    if len(name) > NAME_MAX or len(text) > TEXT_MAX:
        raise Refused(f"短名最多 {NAME_MAX} 字，内容最多 {TEXT_MAX} 字")

    def edit(rows):
        if any(r["name"] == name and r["id"] != pid for r in rows):
            raise Refused(f"已经有一条叫「{name}」了，换个短名")
        if pid:
            if all(r["id"] != pid for r in rows):
                raise Refused("这条已经在别处删掉了")
            return [{**r, "name": name, "text": text} if r["id"] == pid else r for r in rows]
        if len(rows) >= COUNT_MAX:
            raise Refused(f"最多存 {COUNT_MAX} 条，先删几条")
        return [{"id": uuid.uuid4().hex[:8], "name": name, "text": text}, *rows]
    return _change(edit)


def delete(pid):
    return _change(lambda rows: [r for r in rows if r["id"] != pid])
