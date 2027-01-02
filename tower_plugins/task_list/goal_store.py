"""goal_store.py — 会话「任务」（这条会话要交付的几件大事）的存储与规则。
goal MCP 写、看板右栏读同一份 <仓库>/.local/goals/<key>.json；不碰 tasks.json（台账只读，用来找 key）。
key：会话能对上台账未关闭的线 → `line-<id>-<created>`（跨换代保留；号会复用，必须带 created）；对不上 → 会话 id。"""
import fcntl
import json
import os
import re
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from tower_app.features.web.core import safe_save

LIMIT, TITLE_CUT, MAIN_CUT, NOTE_CUT = 12, 60, 60, 30
ASSIGNEE_KINDS = ("pi", "codex", "claude", "opencode", "agy")  # 只认这五种真实运行时
WAIT_WHO = ("user", "other")  # 等用户本人操作 / 等客户、别人、别的会话
# 没写 who 的（没换新的老会话写不了）按备注认是不是在等用户；认不出当等别人
_ASKS_USER = re.compile(r"[等待请让](用户|你)|[等待](挑|选|拍|批|授权|点头|开工|放行|真机)")
SAFE_KEY = re.compile(r"\A[A-Za-z0-9._:-]{1,200}\Z")  # key 直接当文件名，形状不对就不认
TIME_FMT = "%Y-%m-%dT%H:%M"  # 同台账时间格式


@lru_cache(maxsize=1)
def _repo_root():
    """本仓库根；在 worktree 里截回主仓库（同 mirror_docs.main_repo）。"""
    return Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0])


def goals_dir():
    """每次调用时读环境变量（项目规矩：路径常量不在 import 时算）。"""
    override = os.environ.get("TOWER_GOALS_DIR")
    return Path(override).expanduser() if override else _repo_root() / ".local" / "goals"


def tasks_file():
    override = os.environ.get("TOWER_TASKS_FILE")
    return Path(override).expanduser() if override else _repo_root() / ".local" / "tasks.json"


def line_key(task):
    return re.sub(r"[^A-Za-z0-9._:-]", "_", f"line-{task.get('id')}-{task.get('created') or ''}")


_LEDGER = {}  # 台账路径 -> (inode, mtime_ns, size, tasks)；看板每次 feed 都会走 find_line，台账 ~700KB，没变就不重复解析


def _ledger_tasks():
    """-> 台账 tasks 列表（按文件 inode+mtime+size 缓存，台账一改立刻重读）；读不出抛 OSError/ValueError/AttributeError。"""
    path = tasks_file()
    st = path.stat()
    sig = (st.st_ino, st.st_mtime_ns, st.st_size)
    hit = _LEDGER.get(path)
    if hit and hit[:3] == sig:
        return hit[3]
    tasks = json.loads(path.read_text(encoding="utf-8")).get("tasks", [])
    _LEDGER.clear()  # 只留当前路径这一份
    _LEDGER[path] = (*sig, tasks)
    return tasks


def find_line(pane_id=None, session_id=None):
    """只读台账 -> pane 或 session 对上的未关闭线；没有、读不出都返回 None。"""
    try:
        tasks = _ledger_tasks()
    except (OSError, ValueError, AttributeError):
        return None
    for t in tasks if isinstance(tasks, list) else []:
        if not isinstance(t, dict) or t.get("state") == "closed":
            continue
        if (pane_id and t.get("pane") == pane_id) or (session_id and t.get("session") == session_id):
            return t
    return None


def key_for(pane_id=None, session_id=None):
    """-> (key, 台账线或 None)；线和会话 id 都拿不到抛 ValueError。"""
    line = find_line(pane_id, session_id)
    if line is not None:
        return line_key(line), line
    if not session_id:
        raise ValueError("拿不到会话 id，也对不上台账里的线")
    return session_id, None


def _path(key):
    if not isinstance(key, str) or not SAFE_KEY.match(key) or key in (".", ".."):
        raise ValueError(f"key 不合法：{key!r}")
    return goals_dir() / f"{key}.json"


def _blank():
    return {"updated": None, "main": "", "goals": []}


def _norm_assignee(value):
    """执行者快照 {pane,name,kind}：形状不对、kind 不认识都归一成 None（无执行者）。"""
    if not isinstance(value, dict):
        return None
    pane, name, kind = value.get("pane"), value.get("name"), value.get("kind")
    if not all(isinstance(v, str) and v.strip() for v in (pane, name, kind)) or kind not in ASSIGNEE_KINDS:
        return None
    return {"pane": pane.strip(), "name": name.strip(), "kind": kind}


def read(key):
    """-> {"updated","main","goals"}；没有文件或读不出来给空清单。"""
    path = _path(key)  # key 不合法在这里抛 ValueError
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _blank()
    if not isinstance(data, dict) or not isinstance(data.get("goals"), list):
        return _blank()
    goals = [{"title": g["title"], "done_at": g.get("done_at") if isinstance(g.get("done_at"), str) else None,
              "doing": g.get("doing") is True, "waiting": g.get("waiting") is True,
              "wait_note": g["wait_note"] if isinstance(g.get("wait_note"), str) else "",
              "wait_who": g["wait_who"] if g.get("wait_who") in WAIT_WHO else "",
              "assignee": _norm_assignee(g.get("assignee"))}
             for g in data["goals"] if isinstance(g, dict) and isinstance(g.get("title"), str) and g["title"].strip()]
    upd = data.get("updated")
    return {"updated": upd if isinstance(upd, str) else None, "main": data["main"] if isinstance(data.get("main"), str) else "",
            "goals": goals}  # 坏项（非 dict/缺 title/类型不对）丢掉，别让一个坏文件拖垮 feed 或写入


def _save(path, payload):
    safe_save.write(path, json.dumps(payload, ensure_ascii=False), sync=True)


@contextmanager
def _locked(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.parent / ".goals.lock", "a") as lock:  # 锁独立文件，不锁数据文件
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _mutate(key, fn):
    path = _path(key)
    with _locked(path):
        payload = read(key)
        fn(payload)  # 校验失败抛 ValueError，此时还没写盘
        payload["updated"] = time.strftime(TIME_FMT)
        _save(path, payload)
    return payload


def _index(payload, n):
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= len(payload["goals"]):
        raise ValueError(f"序号 {n} 越界：现在共 {len(payload['goals'])} 件，序号从 1 起")
    return n - 1


def add(key, title, assignee=None):
    def fn(p):
        t = str(title or "").strip()[:TITLE_CUT]
        if not t:
            raise ValueError("标题为空")
        if any(g["title"] == t for g in p["goals"]):
            raise ValueError(f"已有同名的一件：{t}")
        if len(p["goals"]) >= LIMIT:
            raise ValueError(f"最多 {LIMIT} 件")
        p["goals"].append({"title": t, "done_at": None, "doing": False, "waiting": False, "wait_note": "", "wait_who": "",
                           "assignee": _norm_assignee(assignee)})
    return _mutate(key, fn)


_NOT_WAITING = {"waiting": False, "wait_note": "", "wait_who": ""}


def done(key, n):
    """做完：记完成时间并清掉「进行中」「等待中」。"""
    return _mutate(key, lambda p: p["goals"][_index(p, n)].update(done_at=time.strftime(TIME_FMT), doing=False, **_NOT_WAITING))


def undo(key, n):
    """回到未完成（也不在进行中、不在等待中）。"""
    return _mutate(key, lambda p: p["goals"][_index(p, n)].update(done_at=None, doing=False, **_NOT_WAITING))


def doing(key, n):
    """标成进行中；可同时有多件，已完成的先 undo。"""
    def fn(p):
        g = p["goals"][_index(p, n)]
        if g.get("done_at"):
            raise ValueError(f"第 {n} 件已完成，要重做请先 task_undo")
        g.update(doing=True, **_NOT_WAITING)
    return _mutate(key, fn)


def waits_on_user(g):
    """等待中的这件是不是在等用户本人操作：写了 who 就听它的，没写才看备注。"""
    who = g.get("wait_who")
    return who == "user" if who in WAIT_WHO else bool(_ASKS_USER.search(g.get("wait_note") or ""))


def waiting(key, n, note="", who=""):
    """标成等待中（自己没在做）：清掉「进行中」；who 见 WAIT_WHO，note 说明等什么。已完成的先 undo。"""
    if who and who not in WAIT_WHO:
        raise ValueError(f"who 只能填 user（等用户本人）或 other（等客户、别人、别的会话），不能是 {who!r}")

    def fn(p):
        g = p["goals"][_index(p, n)]
        if g.get("done_at"):
            raise ValueError(f"第 {n} 件已完成，要重做请先 task_undo")
        g.update(doing=False, waiting=True, wait_note=str(note or "").strip()[:NOTE_CUT], wait_who=who or "")
    return _mutate(key, fn)


def assignee(key, n, value):
    """关联/改派/清除执行者：非空存快照，空值或坏形状存 None；只动归属，不动标题与状态。"""
    def fn(p):
        p["goals"][_index(p, n)]["assignee"] = _norm_assignee(value)
    return _mutate(key, fn)


def remove(key, n):
    return _mutate(key, lambda p: p["goals"].pop(_index(p, n)))


def set_main(key, text):
    return _mutate(key, lambda p: p.update(main=str(text or "").strip()[:MAIN_CUT]))
