"""机器人的规矩和笔记：规矩只有用户能定，笔记是它自己记的。一个机器人一个文件，放 .local/bot-memo/。

改完不另发消息：下次有人跟它说话时，现成的全局守卫钩子（share/guard/hook.py）来取，随那句话带进去，每个会话每一版只带一次。
钩子每条消息都跑，所以这里不引用会话、页面那些重模块。"""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

from tower_app.features.web.core import safe_save

RULES, NOTES, ASKS, LONG = 30, 20, 5, 200
AGAIN = 24 * 3600  # 没改过也每天再带一次：有的工具压缩上下文时不打招呼，早先带的可能已经被压掉
WHY = {"纠正": "你纠正过", "再犯": "又踩了一次"}
SKIP = {"语音前台"}  # 它有自己的一套规则文档，还要抢时间，不掺和
KINDS = ("rules", "asks", "notes")
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
_SID = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
_MAIN = Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0])


class Broken(ValueError):
    def __init__(self):
        super().__init__("规矩和笔记读不出来，先不改，免得冲掉原来的内容")


def _bots_file():
    return Path(os.environ.get("TOWER_BOTS_FILE") or _MAIN / ".local/bots.json")


def _root():
    """跟着机器人档案走：预览、测试把档案指到别处，这里也一起过去。"""
    return _bots_file().parent / "bot-memo"


def _file(bot_id):
    if not _ID.match(str(bot_id or "")):
        raise ValueError("没有这个机器人")
    return _root() / f"{bot_id}.json"


@contextlib.contextmanager
def _locked():
    _root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(_root() / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _sound(data):
    return isinstance(data, dict) and all(
        isinstance(data.get(k, []), list) and all(isinstance(r, dict) and isinstance(r.get("n"), int) and isinstance(r.get("text"), str) for r in data.get(k, []))
        for k in KINDS)


def read(bot_id):
    """-> {rules, asks, notes, rev, next}；没记过是空的，读不出来抛 Broken。"""
    try:
        data = json.loads(_file(bot_id).read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as error:
        if not _ID.match(str(bot_id or "")):
            raise
        raise Broken from error
    if not _sound(data):
        raise Broken
    return {"rev": 0, "next": 1, **{k: [] for k in KINDS}, **data}


@contextlib.contextmanager
def _edit(bot_id):
    """读、改、写一气呵成；中途抛错就不落盘。"""
    with _locked():
        data = read(bot_id)
        yield data
        safe_save.write(_file(bot_id), json.dumps(data, ensure_ascii=False, indent=1))


def _clean(value):
    text = " ".join(str(value or "").split())
    if not text:
        raise ValueError("写点内容再保存")
    if len(text) > LONG:
        raise ValueError(f"一条最多 {LONG} 字，写短一点或拆成两条")
    return text


def _pick(rows, n):
    got = next((r for r in rows if r["n"] == n), None)
    if not got:
        raise ValueError("没有这条，可能刚被改过，刷新看看")
    return got


def _put(data, kind, text, **more):
    """同一句不收第二遍。"""
    for k, why in (("rules", "这条已经是规矩了"), (kind, "这条已经在等着确认了" if kind == "asks" else "这条已经记过了")):
        if any(r["text"] == text for r in data[k]):
            raise ValueError(why)
    most = {"rules": RULES, "asks": ASKS, "notes": NOTES}[kind]
    if len(data[kind]) >= most:
        raise ValueError({"rules": f"规矩最多 {RULES} 条，先删掉或合并几条", "asks": f"已经有 {ASKS} 条在等用户确认，先等等",
                          "notes": f"笔记记满 {NOTES} 条了，用 --merge 写明这条合并掉哪几条"}[kind])
    data[kind].append({"n": data["next"], "text": text, "at": int(time.time()), **more})
    data["next"] += 1


# ---- 机器人能做的 ----
def ask(bot_id, text):
    """提议一条规矩，等用户点「记下」。"""
    with _edit(bot_id) as data:
        _put(data, "asks", _clean(text))


def note(bot_id, text, why, merge=()):
    """自己记一条；merge 是合并掉的旧笔记编号。"""
    if why not in WHY:
        raise ValueError(f"缘由只能是：{'、'.join(WHY)}。平常干完活不用记")
    with _edit(bot_id) as data:
        for n in merge:
            data["notes"].remove(_pick(data["notes"], n))
        _put(data, "notes", _clean(text), why=why)


def drop(bot_id, n):
    with _edit(bot_id) as data:
        data["notes"].remove(_pick(data["notes"], n))


# ---- 用户在界面上做的 ----
def change(bot_id, op, n=0, text=""):
    """rule_add / rule_set / rule_del / ask_yes / ask_no / note_up / note_del。"""
    with _edit(bot_id) as data:
        rules, asks, notes = (data[k] for k in KINDS)
        if op == "rule_add":
            _put(data, "rules", _clean(text))
        elif op == "rule_set":
            one, text = _pick(rules, n), _clean(text)
            if any(r["text"] == text and r is not one for r in rules):
                raise ValueError("这条已经是规矩了")
            one.update(text=text, at=int(time.time()))
        elif op == "rule_del":
            rules.remove(_pick(rules, n))
        elif op == "ask_yes":  # 可以改几个字再记下
            one = _pick(asks, n)
            _put(data, "rules", _clean(text or one["text"]))
            asks.remove(one)
        elif op == "ask_no":
            asks.remove(_pick(asks, n))
        elif op == "note_up":
            one = _pick(notes, n)
            _put(data, "rules", one["text"])
            notes.remove(one)
        elif op == "note_del":
            notes.remove(_pick(notes, n))
        else:
            raise ValueError("不认识的操作")
        data["rev"] += op.startswith("note_")  # 用户动了笔记也要再告诉它一次；它自己记的不用


def retire(bot_id):
    """机器人删掉了：记录挪到一边留底，免得以后重建同名的又冒出来。"""
    with _locked():
        path = _file(bot_id)
        if path.exists():
            (_root() / "old").mkdir(exist_ok=True)
            path.replace(_root() / "old" / f"{bot_id}-{time.strftime('%Y%m%d%H%M%S')}.json")


# ---- 送到 ----
def rules_text(bot_id):
    """启动时第一句话里用：只有规矩；读不出来给空串。"""
    try:
        rows = read(bot_id)["rules"]
    except ValueError:
        return ""
    return "\n".join(["用户定的规矩，照着做：", *(f"- {r['text']}" for r in rows)]) if rows else ""


def _text(bot, data):
    run = f"python3 {_MAIN}/bin/bot_memo.py"
    rules = [f"- {r['text']}" for r in data["rules"]] or ["（还没有）"]
    notes = [f"[{r['n']}] {r['text']}" for r in data["notes"]] or ["（还没有）"]
    return "\n".join([
        f"（Tower：你是常驻机器人「{bot['name']}」。下面是你最新的规矩和笔记，以这一份为准，照着做，不用专门回应。",
        *([f"职责：{bot['role']}"] if bot.get("role") else []),
        "用户定的规矩（只有用户能改；和你的笔记冲突时听规矩的）：", *rules,
        "你自己记的笔记（方括号里是编号）：", *notes,
        "怎么用：",
        f"- 用户说「以后都……」「记住……」这类长期要求：拟成一句话提给他确认，他点了才算规矩，别说已经记下了。{run} ask \"……\"",
        f"- 笔记只在两种时候记：被用户纠正了，或同一个坑又踩了一次。平常干完活不要记。{run} note --why 纠正 \"……\"（或 --why 再犯；合并旧的加 --merge 3,5）",
        f"- 笔记不对了就删：{run} drop 3；想再看一遍：{run} show",
        "- 不写密码、令牌和客户资料。）"])


def who(pane, sid=""):
    """窗口 -> 机器人档案；和左侧列表一样按窗口名认。窗口里登记的是另一个会话（它自己起的子进程）不算。"""
    if not pane:
        return None
    try:
        bots = json.loads(_bots_file().read_text(encoding="utf-8")).get("bots") or {}
        got = subprocess.run(["herdr", "pane", "get", pane], capture_output=True, text=True, timeout=1)
        info = json.loads(got.stdout)["result"]["pane"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError):
        return None
    live = info.get("agent_session") or {}
    if sid and live.get("kind") == "id" and live.get("value") not in ("", None, sid):
        return None
    label = str(info.get("label") or "").strip()
    return next(({**b, "id": k} for k, b in bots.items() if isinstance(b, dict) and label and b.get("name") == label), None)


def _seen(fn):
    """每个会话收到过哪一版；坏了就当都没收到过。"""
    path = _root() / "seen.json"
    with _locked():
        try:
            rows = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rows = {}
        rows = rows if isinstance(rows, dict) else {}
        before = dict(rows)
        got = fn(rows)
        if rows != before:
            safe_save.write(path, json.dumps(dict(list(rows.items())[-200:])))
        return got


def take(sid, pane):
    """这个会话还没收到的最新一份；收过了、不是机器人、读不出来都给空串。"""
    bot = who(pane, sid) if _SID.match(str(sid or "")) else None
    if not bot or bot["name"] in SKIP:
        return ""
    try:
        data = read(bot["id"])
    except ValueError:
        return ""
    key = json.dumps([bot["id"], bot["name"], bot.get("role") or "", [r["text"] for r in data["rules"]], data["rev"]], ensure_ascii=False)
    version = hashlib.sha256(key.encode()).hexdigest()[:16]

    def first(rows):
        had = rows.get(sid)
        if isinstance(had, list) and len(had) == 2 and had[0] == version and 0 <= time.time() - had[1] < AGAIN:
            return False
        rows.pop(sid, None)  # 挪到最后，清旧的时候不会先清掉它
        rows[sid] = [version, int(time.time())]
        return True
    return _text(bot, data) if _seen(first) else ""


def forget(sid, pane):
    """压缩上下文会把规矩压掉：忘掉「收到过」，好再给一份。"""
    if who(pane, sid):
        _seen(lambda rows: rows.pop(sid, None))
