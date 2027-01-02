"""mirror_bark_event.py — 手机推送的唯一判定入口（Bark 两条链共用）。

判据只用结构化状态（`board-status/<sid>.json` 的 state/awaiting）+ 本轮正文里
board_status 的纯解析结果，不靠随机措辞：
- pane 在等确认（权限框 / 选择题）-> 待拍事件，不看轮末（权限框本来就卡在轮中）；
- 状态 state 与本轮正文解析一致且是 等用户 / 待合 / 卡住 -> 待拍事件；AWAITING 里全是等部署台、等测试这类的不算；
- 状态 state=完成 且本轮正文有独立行 REPORT/DONE（不在代码块、引用里）-> 整任务完成；
- 状态文件缺失时退回首轮正文信号（AWAITING 编号项 / BLOCKED / 完成标记），
  可用 `TOWER_BARK_EVENTS=0` 关掉这条兜底；
- 其余（纯问答、status 为空、状态文件是上一轮残留）-> 不推；AWAITING 里写了「请求关线」的 -> 不推。

去重指纹绑 session id（号复用换了 sid 就不算同一件），落 `.local/bark-notified.json`；
`claim()` 用独立 `.lock` 文件 flock 串行化「读整份 -> 改 -> 原子写」，写失败留在进程内存里，
读坏的文件挪走重建，都不会永久静默。两条链都走同一个 claim，所以同时开启也只推一次。
"""
import contextlib, fcntl, hashlib, json, os, re, threading, time
from pathlib import Path

import board_status as bs
import tower_app.features.web.chat.mirror_awaiting as aw
from tower_app.features.web.core import fail_log, safe_save
import tower_app.features.web.chat.awaiting_done as awaiting_done
import tower_app.features.web.core.mirror_transcript as tr

WAIT_STATES = ("等用户", "待合", "卡住")
APPROVAL = "等确认"   # pane 状态：权限框 / 选择题，卡在轮中也算待拍
KEEP = 1000   # 去重表上限，超出按时间丢最旧的
APPROVAL_BODY = "等你确认，点开处理"
COMMAND = ("<command-name>", "<command-message>", "<local-command-")

_TURN = {}     # pane id -> ((path, mtime_ns, size), (key, 正文) | None)，两条链共用
_REPLY = {}    # pane id -> ((path, mtime_ns, size), 最后回复时间)
_MEM = {}      # 去重状态路径 -> 写失败后仍然要认的 {fp: ts}
_RW = threading.RLock()   # 进程内串行化；跨进程靠 .lock 的 flock


def status_dir():
    return Path(os.environ.get("TOWER_BARK_NOTIFIED_DIR") or bs.status_dir())


def notified_path():
    return Path(os.environ.get("TOWER_BARK_NOTIFIED") or
                Path(__file__).resolve().parents[2] / ".local" / "bark-notified.json")


WAITS = re.compile(r"等(?!你)|待(?!你|合|批|拍|定|确认)|wait\b", re.I)   # 开头这么写的是在等别人或等任务跑完
YOURS = re.compile(r"你[拍做选答看回]|等你|要你")
STILL = re.compile(   # 正文这么说：交出去的部署、复审、测试还没回来
    r"[还正仍]在[^，。；\n]{0,8}?(?:跑|排队|部署|审|构建|编译|合并|打包)(?![的过])"
    r"|还没(?:部|合|跑|审|做|编|回|出)[^，。；\n]{0,4}(?=[，。；\n]|$)"
    r"|(?:在|先|继续|只|还要|还得|要|仍|我)等(?![你于今明]|用户|上?级|\s*\d)[^，。；\n]"
    r"|[跑部合审做修改](?:完后?[，,]?\s*[我再就会]|好后?[，,]?\s*我)"
    r"|(?:回来|回报|回复|出结果|有结果)后?[，,]?\s*[我再就]")
CLOSING = re.compile(r"(?:\d+[.、)]\s*)?#\S+\s+(?:.*?·\s*)?请求关线\s*(?:[·，,（(]|$)")   # close-line 固定写法：「#编号 标题 · 请求关线 · 已核…」
QUOTED = re.compile(r"```.*?(?:```|\Z)|`[^`\n]*`|「[^」\n]*」|“[^”\n]*”|^\s*>[^\n]*", re.S | re.M)


def asks(items):
    """AWAITING 各件 -> 只留要用户动手的；认不出来的算要用户，宁可多推。「无」「无需操作」不留。"""
    items = [str(item).strip() for item in items or []]
    return [item for item in items if item.lower() not in aw.NONE and not aw.NOACT.match(item)
            and (not WAITS.match(item) or YOURS.search(item))]


def waiting(items):
    """AWAITING 写了事，但没有一件要用户动手：在等别人或等任务跑完。写「无」是做完了，不算。"""
    return any(str(item).strip().lower() not in aw.NONE for item in items or []) and not asks(items)


def closing(items):
    """已经向总管请求关线：窗口马上就关，同一段里别的事总管会接手，都不再打扰用户。"""
    return any(CLOSING.match(str(item).strip()) for item in items or [])


def still(text):
    """正文说活还没干完：测试、部署、复审还没回来。引用、代码块里的不算；说了在等用户的不算。"""
    if "等你" in (text or ""):
        return False
    return bool(STILL.search(QUOTED.sub("", (text or "").replace("**", ""))))


def normalize(text):
    return " ".join(str(text or "").split())[:200]


def status_of(sid):
    """读该会话的结构化状态；没有状态文件 / 读不出来返回 None。"""
    if not sid:
        return None
    try:
        data = json.loads((status_dir() / f"{sid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _plain(text):
    text = re.sub(r"^([ \t]*)[-*][ \t]+", r"\1", text or "", flags=re.M)   # 只去列点、留缩进：缩进的是上一件的说明，丢了缩进后面几件就读不到
    return re.sub(r"```[^\n]*\n?|`|\*\*|__|^#{1,6}\s*|^>\s?", "", text, flags=re.M).strip()


def last_turn(path):
    """transcript 末条若是带文字的助手回复 -> (key, 显示正文, 原始正文)，
    否则 None（末条是用户话/工具调用 = 这轮没收尾）。原始正文留着判代码块/引用。
    压缩后附带的文件提示、系统提示、敲过的斜杠命令都跳过：它们不是新的一轮。"""
    for raw in reversed(tr._tail_lines(path)[0]):
        try:
            o = json.loads(raw)
        except ValueError:
            continue
        e = tr._entry(o)
        if e is None:
            continue
        role, content, ts = e
        texts = tr._texts(role, content)
        if role == "assistant" and o.get("type") in ("system", "attachment") \
                or role == "user" and texts and all(text.lstrip().startswith(COMMAND) for text in texts):
            continue
        if role != "assistant":
            return None
        if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_use" for b in content):
            return None
        raw = "\n".join(texts)
        text = _plain(raw)
        return ((o.get("uuid") or ts or ""), text, raw) if text else None
    return None


def _last_reply(path):
    """最后一条助手消息的时间，没有给 ""。用户话、斜杠命令、系统提示、改标题等都跳过。"""
    for raw in reversed(tr._tail_lines(path)[0]):
        try:
            o = json.loads(raw)
        except ValueError:
            continue
        e = tr._entry(o) if isinstance(o, dict) and o.get("type") not in ("system", "attachment") else None
        if e and e[0] == "assistant":
            return str(e[2] or "")
    return ""


def turn(pane):
    """pane -> (key, 正文) | None。"""
    return cached(_TURN, pane, last_turn)


def replied_at(pane):
    """pane -> 最后回复时间；还没回复过给 ""，读不到会话记录给 None。文件被改写不算新回复。"""
    return cached(_REPLY, pane, _last_reply)


def cached(cache, pane, parse):
    """按 (路径, mtime, 大小) 缓存，没变就不重解析；没有会话记录给 None。"""
    path = tr.transcript_path(pane)
    if not path:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = pane.get("id") or path
    sig = (path, st.st_mtime_ns, st.st_size)
    hit = cache.get(key)
    if hit and hit[0] == sig:
        return hit[1]
    res = parse(path)
    cache[key] = (sig, res)
    return res


def turn_text(pane):
    """-> (显示正文, 原始正文)；没有收尾的一轮返回 ("", "")。"""
    r = turn(pane)
    return (r[1], r[2]) if r else ("", "")


def forget(pane_id):
    """会话开关关掉后丢缓存。"""
    _TURN.pop(pane_id, None)
    _REPLY.pop(pane_id, None)


def delivered(text):
    """本轮是否明确交付：独立行 REPORT/DONE，代码块、引用、表格里的一律不算。"""
    fence = False
    for line in (text or "").splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            fence = not fence
            continue
        if fence or s.startswith(">") or s.startswith("|"):
            continue
        if bs.MARKER_RE.fullmatch(line):
            return True
    return False


def own_state(text):
    """这一轮正文自己说明的状态（走 board_status 的纯解析，不另造判据）。"""
    fields = bs.state_fields(text or "")
    fields["items"] = bs.parse_awaiting(text or "")
    return fields


def fallback_on():
    return os.environ.get("TOWER_BARK_EVENTS") != "0"


class Event:
    """一条待推事件：kind 决定文案，fingerprint 决定「是不是同一件」。"""

    def __init__(self, sid, kind, payload, body):
        self.kind, self.body = kind, body
        self.fp = hashlib.sha1(f"{sid}\0{kind}\0{normalize(payload)}".encode("utf-8")).hexdigest()


def _wait_event(sid, state, awaiting, stamp, whole=""):
    body = {
        "待合": lambda: f"待合 {awaiting}" if awaiting else "待合，点开会话",
        "卡住": lambda: f"卡住了：{awaiting}" if awaiting else "卡住了，点开会话",
    }.get(state, lambda: f"等你拍板：{awaiting}" if awaiting else "等你拍板，点开会话")()
    return Event(sid, state, f"{whole or awaiting}@{stamp}", body)


def pick(pane):
    """本轮收尾后 -> Event 或 None（正文取该 pane 当前末条，已缓存）。"""
    sid = pane.get("sid") or ""
    text, raw = turn_text(pane)
    st = status_of(sid) or {}
    if pane.get("status") == APPROVAL:   # 权限框 / 选择题：结构化状态多半还没写，这一条本身就够
        return Event(sid, "approval", _approval_key(pane, st), APPROVAL_BODY)
    state = str(st.get("state") or "").strip()
    awaiting = str(st.get("awaiting") or "").strip()
    own = own_state(text)
    if str(pane.get("name") or "").startswith("#") and closing(own["items"]):   # 总管没有编号：它转述别的线请求关线，不算自己要关
        return None
    if own["state"] == "等用户" and waiting(own["items"]):
        return None
    if state in WAIT_STATES and own["state"] == state:   # 状态与本轮正文一致：不是上一轮残留
        whole = "；".join(st.get("awaiting_raw") or [])[:80]   # 划掉其中一件不算新事：判重用没过滤的原文
        return _wait_event(sid, state, awaiting, st.get("awaiting_at") or st.get("state_at") or "", whole)
    if state == "完成" and delivered(raw):
        return None if is_child(sid) else Event(sid, "完成", st.get("state_at") or "done", "做完了")
    if st or not fallback_on():   # 有状态文件就不猜；兜底被关也不猜
        return None
    if own["state"] in WAIT_STATES and own["items"]:
        left = awaiting_done.still_open(own["items"], awaiting_done.marks(sid))
        return _wait_event(sid, own["state"], "；".join(left)[:200], "", "；".join(own["items"])[:200]) if left else None
    if own["state"] == "完成" and delivered(raw):
        return None if is_child(sid) else Event(sid, "完成", normalize(text)[:80] or "done", "做完了")
    return None


def is_child(sid):
    """这个会话该不该按「子 agent」抑制：只有登记了父会话、又不是活跃正式台账任务线的才算。
    正式身份（台账里同 sid 的未关任务）优先——挂了父会话的正式线完成也由自己推。"""
    if not sid:
        return False
    try:
        import tower_app.features.web.chat.mirror_parent as mirror_parent
        if sid not in mirror_parent.load():
            return False
        # 台账读不到（None）时沿「宁可推也不能全哑」放宽：不抑制
        return mirror_parent.formal_task(sid) is False
    except Exception:   # 库读不到就当不是子会话，宁可推也不能全哑
        fail_log.note()
        return False


def prompt(pane):
    """屏幕上权限框/选择题的问题原文；没有框、读不到都给 ""。"""
    try:
        import tower_app.features.web.core.mirror_approve as appr
        card = appr.card(pane) or {}
        return " ".join(str(card.get("q") or card.get("cmd") or "").split())
    except Exception:  # herdr 读不到不影响判定
        fail_log.note()
        return ""


def _approval_key(pane, st):
    """等确认的身份：优先权限框/选择题的问题原文，退回结构化状态里的时间戳。"""
    return prompt(pane) or str(st.get("awaiting") or st.get("state_at") or "")


def _read(path):
    """-> dict；文件不存在返回 {}；读不出来返回 None（调用方据此挪走重建）。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return {k: v for k, v in data.items() if isinstance(k, str)}


def _write(path, data):
    """原子替换；失败只记一行日志并返回 False（调用方靠内存兜住，不重复推）。"""
    try:
        safe_save.write(path, json.dumps(data, ensure_ascii=False))
        return True
    except OSError as exc:
        print(f"[mirror] Bark 去重状态写失败: {type(exc).__name__}", flush=True)
        return False


@contextlib.contextmanager
def _locked(path):
    """独立 `<文件>.lock` 的 flock 排他区（进程内再叠一把 RLock），锁住「读整份 -> 改 -> 写回」。"""
    lock = path.parent / (path.name + ".lock")
    with _RW:
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "a", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)


def _at(value):
    """登记值 -> 最后一次改动的时间；认不出的当最旧。"""
    at = value.get("at") if isinstance(value, dict) else value
    return at if isinstance(at, (int, float)) and not isinstance(at, bool) else 0


def _trim(data):
    if len(data) > KEEP:
        for k, _ in sorted(data.items(), key=lambda item: _at(item[1]))[:len(data) - KEEP]:
            data.pop(k, None)


def load():
    """-> dict 或 None（读不出来）。"""
    return _read(notified_path())


def update(event, change):
    """锁内把这条事件的登记改成 change(旧值)，返回新值；change 返回 None 表示不改，本函数也返回 None。
    登记值：时间戳=已了结；{"at","fails","due"}=还没了结（正在发或等重试），过了 due 可以重新认领。
    写盘失败的改动留在内存，下次一并写回；盘上已有更新的（别的进程改过）以盘上为准。"""
    path = notified_path()
    slot = f"{path}\0"   # 内存表按「路径 + 事件」分槽
    with _locked(path):
        data = _read(path)
        if data is None:   # 读坏：挪走留证据后当空表重建，别让它永久静默
            _quarantine(path)
            print("[mirror] Bark 去重状态读不出来，已挪走重建", flush=True)
            data = {}
        for k, v in _MEM.items():
            fp = k[len(slot):]
            if k.startswith(slot) and (fp not in data or _at(v) >= _at(data[fp])):
                data[fp] = v
        new = change(data.get(event.fp))
        if new is None:
            return None
        data[event.fp] = new
        _trim(data)
        if _write(path, data):
            for k in [k for k in _MEM if k.startswith(slot)]:
                _MEM.pop(k, None)   # 盘上已记，内存可以放掉
        else:
            _MEM[slot + event.fp] = new
    return new


def claim(event, now=None, hold=0):
    """独占认领这条事件：-> True 立刻推，False 已推过 / 别人正在发 / 还没到重试时间。写失败也记在内存里，本轮不再重推。
    hold=0 认领即了结；hold>0 先占这么多秒，发完由调用方改成了结，中途进程没了到点可以重新认领。"""
    stamp = time.time() if now is None else now

    def take(old):
        if old is None or isinstance(old, dict) and stamp >= old.get("due", 0):
            return {"at": stamp, "fails": (old or {}).get("fails", 0), "due": stamp + hold} if hold else stamp
    return update(event, take) is not None


def _quarantine(path):
    try:
        os.replace(path, path.with_name(f"{path.name}.bad-{int(time.time())}"))
    except OSError:
        fail_log.note()


def reset_memory():
    """测试用：丢掉进程内的兜底去重表。"""
    _MEM.clear()
    _TURN.clear()
    _REPLY.clear()
