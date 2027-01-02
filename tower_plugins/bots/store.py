"""机器人档案：机器人、分组、重点和「它是总管」都由用户定，存 .local/bots.json（第 2 版；读到第 1 版自动转换）。

自带的名单只是新建时可挑的模板。文件读不出来时只读不写，绝不拿空的盖掉用户的。"""
import contextlib
import datetime
import fcntl
import json
import os
import re
import threading
import uuid
from pathlib import Path

from tower_app.features.web.core import mirror_docs as docs, mirror_icons as icons, safe_save
import tower_app.features.web.home.mirror_category as cat
import tower_app.features.web.home.mirror_hub as mirror_hub

_LOCK = threading.RLock()
_LOCAL = threading.local()
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_HUBS = ("work", "personal")
HUB_LABEL = {"work": "工作", "personal": "个人"}
DEFAULT_GROUPS = tuple({"id": hub, "name": name, "hub": hub} for hub, name in HUB_LABEL.items())
FOCUS_MAX = 2
_OLD_GROUPS = ("核心总控", "业务运维", "生活管家", "日常助手", "内容创作", "默认分组", "已发现常驻")  # 第 1 版自带的组名，转换时并进「工作 / 个人」

# 可选图案（统一使用 Lucide 线条图标，按用途精选 16 个）
ICON_CHOICES = (
    ("bot", "默认机器人"),
    ("briefcase", "工作总控"),
    ("compass", "个人导航"),
    ("sparkles", "灵感创意"),
    ("rocket", "发布部署"),
    ("file-text", "日报文档"),
    ("server", "运维服务"),
    ("calendar", "台账排期"),
    ("home", "生活管家"),
    ("wallet", "记账理财"),
    ("heart-pulse", "健康作息"),
    ("mic", "语音助手"),
    ("pen-tool", "写作创作"),
    ("cpu", "系统体检"),
    ("radar", "监控巡检"),
    ("wrench", "工程工具"),
)
ICON_SET = frozenset(k for k, _ in ICON_CHOICES)


STYLES = ("bubble", "planet", "line")  # 头像风格，第一个是默认
_IMAGE_RE = re.compile(r"img:[0-9a-f]{16}\.(?:jpg|png|webp)")


def safe_style(value):
    return value if value in STYLES else STYLES[0]


def safe_avatar(value):
    """单个机器人的头像：空的跟整套，或某个风格，或 img:上传的图片。"""
    return value if isinstance(value, str) and (value in STYLES or _IMAGE_RE.fullmatch(value)) else ""


def safe_icon(name):
    val = str(name or "").strip()
    return val if val in ICON_SET and icons.has(val) else "bot"


# 模板：归属、色调、图案与说明（仅通用角色名，不含任何私有信息）
TEMPLATES = {
    "工作总管": ("work", "p", "briefcase", "工作任务调度、开线分派与全局跟进"),
    "个人总管": ("personal", "p", "compass", "个人事务调度与学习研究主入口"),
    "部署台": ("work", "b", "rocket", "代码合并验收、发版部署与线上核查"),
    "日报台": ("work", "b", "file-text", "每日工作日报汇总与例行检查"),
    "日报审核台": ("work", "b", "radar", "每日工作日报汇总、校验与提交"),
    "飞书台账": ("work", "b", "calendar", "台账数据同步与消息跟进"),
    "单部署多用户": ("work", "b", "server", "多用户部署环境专项维护"),
    "个人管家": ("personal", "g", "home", "日常健康、作息与个人事务综合管家"),
    "记账管家": ("personal", "g", "wallet", "日常收支记账、账单核对与预算跟踪"),
    "健康管家": ("personal", "g", "heart-pulse", "睡眠、运动与身体指标记录跟踪"),
    "语音前台": ("personal", "o", "mic", "语音口令接收、播报与快速转达"),
    "电脑体检台": ("personal", "o", "cpu", "本机资源巡检、内存与异常排查"),
    "小红书写稿": ("personal", "p", "pen-tool", "图文选题整理、撰稿与润色"),
}

BOSS_NAMES = frozenset(mirror_hub.NAMES) | {"个人总管"}  # 没建过档案的会话，叫这些名字就先当总管


class Broken(ValueError):
    """档案文件在，但读不出来。"""

    def __init__(self):
        super().__init__("机器人档案读不出来，先不保存，免得冲掉原来的内容。请先修好或移走 .local/bots.json")


def store_path():
    env = os.environ.get("TOWER_BOTS_FILE")
    return Path(env) if env else docs.main_repo() / ".local" / "bots.json"


@contextlib.contextmanager
def _file_lock():
    """进程内可重入线程锁 + 独立 .lock 文件 flock（同线程重入不重复申请 flock，防自锁）。"""
    with _LOCK:
        depth = getattr(_LOCAL, "depth", 0)
        if depth > 0:
            _LOCAL.depth = depth + 1
            try:
                yield
            finally:
                _LOCAL.depth = depth
            return
        lock = store_path().with_suffix(".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a+", encoding="utf-8") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            _LOCAL.depth = 1
            try:
                yield
            finally:
                _LOCAL.depth = 0
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def log_path():
    env = os.environ.get("TOWER_BOTS_LOG")
    return Path(env) if env else docs.main_repo() / ".local" / "bots.log"


def log_event(run_id, action, detail, *, ok=True):
    """记录操作日志：时间、运行号、步骤、结果（不记录用户消息正文或密钥）。"""
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        status = "ok" if ok else "err"
        line = f"{now} [{run_id}] {action} {status} {detail}\n"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def _slug_of(name):
    raw = re.sub(r"[^a-z0-9_-]+", "-", str(name or "").strip().lower()).strip("-")
    return raw[:40] if raw and _SLUG_RE.match(raw) else f"bot-{uuid.uuid5(uuid.NAMESPACE_DNS, str(name)).hex[:8]}"


def templates():
    return [{"name": name, "hub": hub, "icon": icon, "role": role, "boss": name in BOSS_NAMES} for name, (hub, _tone, icon, role) in TEMPLATES.items()]


def guess(name, gone=()):
    """在线但没建过档案、名字认得的常驻会话 -> 按模板补一份；不认得、或用户删掉过的返回 None。"""
    meta = TEMPLATES.get(name)
    if name in gone or not meta and name not in BOSS_NAMES:
        return None
    hub, _, icon, role = meta or ("work", "p", "briefcase", "")
    return {"id": _slug_of(name), "name": name, "hub": hub, "group": hub, "icon": safe_icon(icon), "role": role,
            "boss": name in BOSS_NAMES, "focus": False, "avatar": ""}


def tone(bot):
    """头像底色：模板有定的照模板，别的按归属。"""
    meta = TEMPLATES.get(bot["name"])
    return meta[1] if meta else "b" if bot["hub"] == "work" else "g"


def _from_v1(raw):
    """第 1 版 -> 第 2 版：自带的都留下，用户改过的盖上去；自带的组名并进「工作 / 个人」，自己起的组名照样建组。"""
    groups = [dict(g) for g in DEFAULT_GROUPS]
    bots = {}
    for name in TEMPLATES:
        one = guess(name)
        bots[one["id"]] = {**one, "focus": name in ("工作总管", "个人总管")}
    saved = raw.get("bots")
    for pid, item in (saved.items() if isinstance(saved, dict) else ()):
        if not isinstance(item, dict) or not str(item.get("name") or "").strip():
            continue
        base = bots.get(pid) or {}
        name = str(item["name"]).strip()[:48]
        hub = item.get("hub") if item.get("hub") in _HUBS else base.get("hub", "work")
        gname = str(item.get("group") or "").strip()[:24]
        gid = hub
        if gname and gname not in (*_OLD_GROUPS, HUB_LABEL[hub]):
            gid = "g-" + uuid.uuid5(uuid.NAMESPACE_DNS, f"{hub}/{gname}").hex[:8]
            if all(g["id"] != gid for g in groups):
                groups.append({"id": gid, "name": gname, "hub": hub})
        bots[pid] = {"id": pid, "name": name, "hub": hub, "group": gid, "icon": safe_icon(item.get("icon") or base.get("icon")),
                     "role": str(item.get("role") or "")[:240], "boss": bool(base.get("boss")) or name in BOSS_NAMES or gname == _OLD_GROUPS[0],
                     "focus": bool(base.get("focus"))}
    return {**raw, "version": 2, "groups": groups, "bots": bots}


def _tidy(raw):
    """手改过的文件也能用：缺的补上，指向不存在分组的挪回同类第一组，重点超了按先后留两个。"""
    groups, seen = [], set()
    for g in raw.get("groups") if isinstance(raw.get("groups"), list) else ():
        if isinstance(g, dict) and g.get("hub") in _HUBS and str(g.get("name") or "").strip() and str(g.get("id") or "") not in ("", *seen):
            seen.add(str(g["id"]))
            groups.append({"id": str(g["id"]), "name": str(g["name"]).strip()[:24], "hub": g["hub"]})
    groups += [dict(d) for d in DEFAULT_GROUPS if all(g["hub"] != d["hub"] for g in groups)]
    by_id, bots, focus = {g["id"]: g for g in groups}, {}, 0
    for pid, b in raw["bots"].items() if isinstance(raw.get("bots"), dict) else ():
        if not isinstance(b, dict) or not str(b.get("name") or "").strip():
            continue
        hub = b.get("hub") if b.get("hub") in _HUBS else "work"
        group = by_id.get(b.get("group")) or next(g for g in groups if g["hub"] == hub)
        focus += bool(b.get("focus"))
        icon = "radar" if "avatar" not in b and b["name"] == "日报审核台" and b.get("icon") == "file-text" else b.get("icon")  # 以前两个日报台同一个图案，换成头像分不开
        bots[pid] = {"id": pid, "name": str(b["name"]).strip()[:48], "hub": group["hub"], "group": group["id"], "icon": safe_icon(icon), "avatar": safe_avatar(b.get("avatar")),
                     "role": str(b.get("role") or "")[:240], "boss": bool(b.get("boss")), "focus": bool(b.get("focus")) and focus <= FOCUS_MAX}
    gone = [n for n in raw.get("gone") if isinstance(n, str)] if isinstance(raw.get("gone"), list) else []
    return {**raw, "version": 2, "groups": groups, "bots": bots, "gone": gone, "style": safe_style(raw.get("style")), "motion": raw.get("motion") is not False}


def _sound(data):
    """格式对、内容写歪了的也算坏：照读会悄悄丢掉几条，下次保存就真没了。"""
    bots, rows = data.get("bots", {}), data.get("groups", [])
    named = lambda x: isinstance(x, dict) and bool(str(x.get("name") or "").strip())
    if not (isinstance(bots, dict) and all(map(named, bots.values())) and isinstance(rows, list) and all(map(named, rows))):
        return False
    ids = [str(g.get("id") or "") for g in rows]
    return data.get("version") != 2 or "" not in ids and len(set(ids)) == len(ids) and all(g.get("hub") in _HUBS for g in rows)


def _load():
    """文件不在 = 新用户，空的；在但读不出来抛 Broken。"""
    try:
        data = json.loads(store_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _tidy({})
    except (OSError, ValueError):
        raise Broken from None
    if not isinstance(data, dict) or not _sound(data):
        raise Broken
    return _tidy(data if data.get("version") == 2 else _from_v1(data))


def load():
    """给显示用：-> {bots, groups, launch, broken}；读不出来当没有，但说明是坏的。"""
    with _file_lock():
        try:
            return {**_load(), "broken": False}
        except Broken:
            return {**_tidy({}), "broken": True}


def _write(data):
    path = store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_save.write(path, json.dumps({k: v for k, v in data.items() if k != "broken"}, ensure_ascii=False, indent=2))


def list_profiles():
    return list(load()["bots"].values())


def profiles_map():
    return {item["name"]: item for item in list_profiles()}


def groups():
    return load()["groups"]


def hub_overrides():
    return {item["name"]: item["hub"] for item in list_profiles()}


def last_launches():
    """每个机器人上次启动时选的 {id: {tool, model, effort, workspace, cwd}}，只用来预填。"""
    rows = load().get("launch")
    return {k: v for k, v in rows.items() if isinstance(v, dict)} if isinstance(rows, dict) else {}


@contextlib.contextmanager
def _change(action, detail=""):
    """读、改、写一气呵成；中途抛错就不落盘，记一笔原因。"""
    run_id = uuid.uuid4().hex[:8]
    with _file_lock():
        try:
            data = _load()
            yield data
            _write(data)
        except (ValueError, OSError) as exc:
            log_event(run_id, action, f"{detail} {type(exc).__name__}:{str(exc)[:80]}", ok=False)
            raise
    log_event(run_id, action, detail)


def remember_launch(bot_id, choice):
    with _change("remember", f"id={bot_id}") as data:
        rows = data.get("launch") if isinstance(data.get("launch"), dict) else {}
        data["launch"] = {**rows, bot_id: choice}


def _clean_name(value):
    name = str(value or "").strip()[:48]
    if not name:
        raise ValueError("机器人名称不能为空")
    if name.startswith("#"):
        raise ValueError("机器人名称不能以 # 开头（# 保留给一次性任务线）")
    return name


def find(bot_id, name=""):
    """按编号找；没建过档案的在线机器人按名字补一份（编号对得上才算）。"""
    pid = str(bot_id or "").strip().lower()
    data = load()
    if pid in data["bots"]:
        return data["bots"][pid]
    one = guess(str(name or "").strip(), data["gone"])
    return one if one and one["id"] == pid else None


def keep(bot_id, name=""):
    """还没建过档案、按名字认出来的，先把档案落下来；-> 档案，没有这个机器人给 None。"""
    one = find(bot_id, name)
    if one and one["id"] not in load()["bots"]:
        with _change("adopt", f"id={one['id']}") as data:
            _adopt(data, one["id"], name)
    return one


def _adopt(data, bot_id, name=""):
    pid = str(bot_id or "").strip().lower()
    if pid not in data["bots"]:
        one = guess(str(name or "").strip(), data["gone"])
        if not one or one["id"] != pid:
            raise ValueError("没有这个机器人，刷新一下再试")
        data["bots"][pid] = _tidy({**data, "bots": {pid: one}})["bots"][pid]
    return data["bots"][pid]


def save_profile(payload):
    """新建（不带 id）或整份保存；was 是没建过档案时原来的名字。"""
    if not isinstance(payload, dict):
        raise ValueError("参数格式错误")
    req_id = str(payload.get("id") or "").strip().lower()
    with _change("save", f"id={req_id or 'new'}") as data:
        name = _clean_name(payload.get("name"))
        group = next((g for g in data["groups"] if g["id"] == payload.get("group")), None)
        old = _adopt(data, req_id, payload.get("was")) if req_id else None
        if not group:
            if payload.get("group"):
                raise ValueError("没有这个分组，刷新一下再试")
            hub = old["hub"] if old else payload.get("hub") if payload.get("hub") in _HUBS else "work"
            group = next(g for g in data["groups"] if g["id"] == (old or {}).get("group") or not old and g["hub"] == hub)
        if any(b["name"] == name and b["id"] != req_id for b in data["bots"].values()):
            raise ValueError(f"已存在同名机器人「{name}」")
        pid = req_id or _slug_of(name)
        while not req_id and pid in data["bots"]:  # 旧记录改过名，编号还占着
            pid = f"{_slug_of(name)[:42]}-{uuid.uuid4().hex[:4]}"
        one = {"id": pid, "name": name, "hub": group["hub"], "group": group["id"], "icon": safe_icon(payload.get("icon") or (old or {}).get("icon")),
               "avatar": safe_avatar(payload["avatar"] if "avatar" in payload else (old or {}).get("avatar")),
               "role": str(payload.get("role") or "").strip()[:240],
               "boss": payload["boss"] if isinstance(payload.get("boss"), bool) else bool((old or {}).get("boss")),
               "focus": bool((old or {}).get("focus"))}
        data["bots"][pid] = one
        data["gone"] = [n for n in data["gone"] if n != name]
        return one


def restore_profile(bot_id, before):
    """改名时窗口没改成：档案退回原样；before 为 None 表示原来没有档案。"""
    with _change("restore", f"id={bot_id}") as data:
        if before is None:
            data["bots"].pop(bot_id, None)
        else:
            data["bots"][bot_id] = before


def delete_profile(bot_id, name=""):
    """窗口还开着的，删掉以后回到任务会话里；记下名字，免得又按名字认回来。"""
    pid = str(bot_id or "").strip().lower()
    with _change("delete", f"id={pid}") as data:
        gone = _adopt(data, pid, name)["name"]
        del data["bots"][pid]
        data["gone"] = [*(n for n in data["gone"] if n != gone), gone][-50:]
        if isinstance(data.get("launch"), dict):
            data["launch"].pop(pid, None)
    return {"id": pid}


def _group(data, gid):
    got = next((g for g in data["groups"] if g["id"] == gid), None)
    if not got:
        raise ValueError("没有这个分组，刷新一下再试")
    return got


def _group_name(data, value, hub, skip=""):
    name = str(value or "").strip()[:24]
    if not name:
        raise ValueError("分组名不能为空")
    if any(g["name"] == name and g["hub"] == hub and g["id"] != skip for g in data["groups"]):
        raise ValueError(f"已经有叫「{name}」的分组")
    return name


def arrange(body):
    """重点和分组的小改动，一次一件：style / motion / focus / move / group_add / group_rename / group_up / group_delete。"""
    op = body.get("op") if isinstance(body, dict) else None
    if op not in ("style", "motion", "focus", "move", "group_add", "group_rename", "group_up", "group_delete"):
        raise ValueError("不认识的操作")
    with _change(op, f"id={str(body.get('id') or '')[:48]}") as data:
        groups, bots = data["groups"], data["bots"]
        if op == "style":
            if body.get("style") not in STYLES:
                raise ValueError("没有这种头像风格，刷新一下再试")
            data["style"] = body["style"]
        elif op == "motion":
            data["motion"] = body.get("on") is True
        elif op == "focus":
            one, on = _adopt(data, body.get("id"), body.get("name")), body.get("on") is True
            if on and not one["focus"] and sum(b["focus"] for b in bots.values()) >= FOCUS_MAX:
                raise ValueError(f"重点最多 {FOCUS_MAX} 个，先取消一个")
            one["focus"] = on
        elif op == "move":
            one, to = _adopt(data, body.get("id"), body.get("name")), _group(data, body.get("group"))
            one.update(group=to["id"], hub=to["hub"])
        elif op == "group_add":
            hub = body.get("hub")
            if hub not in _HUBS:
                raise ValueError("分组要归到工作或个人")
            if len(groups) >= 20:
                raise ValueError("分组最多 20 个")
            groups.append({"id": "g-" + uuid.uuid4().hex[:8], "name": _group_name(data, body.get("name"), hub), "hub": hub})
        elif op == "group_rename":
            one = _group(data, body.get("id"))
            one["name"] = _group_name(data, body.get("name"), one["hub"], one["id"])
        elif op == "group_up":
            i = groups.index(_group(data, body.get("id")))
            if i:
                groups[i - 1], groups[i] = groups[i], groups[i - 1]
        else:
            one = _group(data, body.get("id"))
            rest = next((g for g in groups if g["hub"] == one["hub"] and g is not one), None)
            if not rest:
                raise ValueError(f"「{HUB_LABEL[one['hub']]}」至少要留一个分组")
            groups.remove(one)
            for b in bots.values():
                if b["group"] == one["id"]:
                    b["group"] = rest["id"]
