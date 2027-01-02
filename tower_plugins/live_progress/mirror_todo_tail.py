"""mirror_todo_tail.py — 对话流末尾那张任务清单卡片 + ✻ 动作行的数据。
清单先读 .local/todos/<会话id>.json（todo MCP 写的整份）；文件的 updated 不早于 transcript 里最后一次清单
（TodoWrite / TaskUpdate / update_plan）就用文件，否则回放 transcript（mirror_todo，兜底）。
用时/词数由外部传入的 getter 给（transcript 只在末尾没变时复用解析结果，不重复读盘）。"""
import json
import os
import re
import threading
from pathlib import Path

import tower_app.features.web.chat.mirror_todo as mirror_todo
from tower_app.features.web.core import mirror_peer_envelope as say

SAFE = re.compile(r"\A[A-Za-z0-9._:-]{1,200}\Z")  # 会话 id 直接当文件名，形状不对就不认


def todos_dir():
    """清单目录；每次调用时读环境变量（项目规矩：不在 import 时算）。"""
    override = os.environ.get("TOWER_TODOS_DIR")
    if override:
        return Path(override).expanduser()
    import tower_app.features.web.core.mirror_docs as mirror_docs
    return mirror_docs.main_repo() / ".local" / "todos"


def _path(sid):
    return todos_dir() / f"{sid}.json"


def load(sid):
    """清单文件 -> {"items","updated"}；没有文件、读不出、id 形状不对都返回 None。"""
    if not sid or not SAFE.match(str(sid)):
        return None
    try:
        data = json.loads(_path(sid).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("todos"), list):
        return None
    ds = data.get("writer") == "ds"  # 旁路写手写的面板：没有 activeForm 缩写，进行中也显示 content 全文；self 照旧
    items = [mirror_todo._item(r.get("content"), r.get("status"), "" if ds else r.get("activeForm"), r.get("owner"))
             for r in data["todos"] if isinstance(r, dict) and str(r.get("content") or "").strip()]
    updated = data.get("updated")
    line = lambda k: mirror_todo.display(str(data.get(k) or ""))[:mirror_todo.CUT]  # 旁路写手的现状/下一步（可选字段）
    return {"items": items, "updated": updated if isinstance(updated, (int, float)) else 0,
            "status": line("status"), "next": line("next")}


def stamp(sid):
    """长轮询指纹片段 `|todo:<mtime_ns>`：清单文件一写就唤醒，没有文件记 `-`。"""
    try:
        return f"|todo:{_path(sid).stat().st_mtime_ns if sid and SAFE.match(str(sid)) else '-'}"
    except OSError:
        return "|todo:-"


def pick(sid, replayed, replay_at=0):
    """文件优先：清单文件不早于 transcript 里最后一次清单就用文件，否则用回放结果（可能为 None）。
    文件存在就是权威：todo_write 清空后文件里是空清单，重放会看到旧清单——那样清不掉。"""
    return picked(sid, replayed, replay_at)[0]


def picked(sid, replayed, replay_at=0):
    """(清单, 这份清单的更新秒)；没有清单给 (None, 0)。更新秒用来判断清单是不是上一轮的。"""
    f = load(sid)
    if f and f["updated"] >= (replay_at or 0):
        return shape(f["items"], status=f["status"], nxt=f["next"]), f["updated"]  # 没清单也没现状/下一步 -> None（不显示卡片），不回落旧回放
    replayed = replayed or {}
    return shape(replayed.get("items"), replayed.get("partial")), (replay_at or 0)


def shape(items, partial=False, status="", nxt=""):
    """[{status,content,activeForm}] -> {"items","done","total","cur","partial"[,"status","next"]}。
    清单、现状、下一步都没有才返回 None；只有现状/下一步（纯问答）时 items 为空，卡片只显示那两行。
    status/next 有才带这两个键。"""
    items = [i for i in items or [] if i.get("content")]
    if not items and not (status or nxt):
        return None
    run = next((i for i in items if i["status"] == "in_progress"), None)
    out = {"items": [{"status": i["status"], "text": i["content"], "activeForm": i["activeForm"] or "",
                      "owner": i.get("owner") or ""}
                     for i in items],
           "done": sum(i["status"] == "completed" for i in items), "total": len(items),
           "cur": (run["activeForm"] or run["content"]) if run else "", "partial": bool(partial)}
    out.update({k: v for k, v in (("status", status), ("next", nxt)) if v})
    return out


def card(sid, replayed, act=None, turn=None):
    """卡片 + 动作行数据 {"todo","act","dur","tokens","since","owners"}；没有清单时 todo=None。
    turn = {"dur","tokens","since","replay_at"}：用时、词数、本轮起点、最后一次清单的时刻。
    owners 是清单里带 owner 的那几项对应的人（herdr agent 名 -> 运行时/忙闲），卡片右边的小标签用。
    不带「现在几点」这类每秒都变的字段，否则差量摘要把每次长轮询都当变更下发。"""
    turn = turn or {}
    out = {k: turn.get(k) for k in ("dur", "tokens", "since")}
    todo = _card_list(sid, replayed, turn)
    people = owners(todo)
    return {"todo": todo, "act": _act(act), "owners": people, **out}


def owners(todo):
    """清单里有 owner 的项 -> {名字: {name,agent,pane,run}}；没清单、没 owner、herdr 不可用都给 {}。"""
    names = {str(i.get("owner")) for i in (todo or {}).get("items") or [] if i.get("owner")}
    if not names:
        return {}
    import tower_plugins.live_progress.mirror_todo_owner as mirror_todo_owner
    return mirror_todo_owner.owners(names)


def _card_list(sid, replayed, turn):
    """该显示哪份清单：上一轮的清单已经全部勾完、之后用户又发了新消息，那就是旧清单——不显示。
    比的是「清单写入时刻」和「最后一条真人输入」：已收尾的轮里两者顺序不变（输入在前），不会误藏。"""
    todo, at = picked(sid, replayed, turn.get("replay_at") or 0)
    user_at = turn.get("user_at")
    if todo and at and user_at and todo["done"] == todo["total"] and at < user_at:
        return None
    return todo


def _act(act):
    """动作行文字（mirror_activity 的结果，已过 mask）；没有就 None。"""
    if not isinstance(act, dict):
        return None
    out = {k: str(act.get(k) or "") for k in ("k", "v")}
    return out if out["k"] or out["v"] else None


# ---- transcript 末尾的用时/词数/本轮起点：按 (路径, mtime, size) 记住上次解析，长轮询不重复读盘 ----
_TURN, _TURN_LOCK = {}, threading.Lock()  # 多个请求线程同时写，清旧条目要在锁里
TURN_N = 32
# 512KB 够日常用；一条超长行（一次粘进几十万字）能把窗口吃干净，那时再读大一级。
# 再大就不值得为一行文本反复读盘了：起点认不出就不显示用时（宁缺不猜）。
TAILS = (512 * 1024, 4 * 1024 * 1024)
TODO_EVENT = ('"TodoWrite"', '"update_plan"', '"update_steps"', '"TaskUpdate"')


def turn(path):
    """transcript -> {"dur","tokens","since","replay_at"}；读不到返回 {}。
    dur=本轮时长（秒），tokens=本轮回复的**输出** token 合计（不叠 input/cache），
    since=本轮起点秒（还在跑=最后一条真人输入，已收尾=该轮 turn_duration），replay_at=最后一次清单工具调用的时间。"""
    if not path:
        return {}
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime_ns, st.st_size)
    hit = _TURN.get(key)
    if hit is not None:
        return hit
    out = _read(path, TAILS[0])
    if not out.get("since"):  # 一条超长行（一次粘进几十万字）能把小窗口吃干净，放大一级再找起点
        out = _read(path, TAILS[1]) or out
    with _TURN_LOCK:
        _TURN[key] = out
        while len(_TURN) > TURN_N:
            _TURN.pop(next(iter(_TURN)))
    return out


def _read(path, tail):
    """读末尾 tail 字节算一轮；读不了返回 {}。"""
    from tower_app.features.web.core.mirror_transcript import _tail_lines
    try:
        lines, _ = _tail_lines(path, tail)  # 返回 bytes 行，下面按文本处理
    except OSError:
        return {}
    return _turn_of([ln.decode("utf-8", "replace") for ln in lines])


def _turn_of(lines):
    """末尾窗口 -> {"dur","tokens","since","replay_at"}。
    最后一个 turn_duration 之后还有真人输入 = 本轮在跑：tokens/since 从那条输入起算，dur 留上一轮的收尾数字；
    没有 = 这轮已收尾：tokens/dur/since 都归最后一个 turn_duration 那一轮；
    一个 turn_duration 都没有（codex rollout 全没有）就取最后一条真人输入当本轮起点，token 也只算它之后的行。
    逐行先子串预筛，只对可能相关的行 json.loads（尾巴里大半是正文和工具输出）。"""
    keep = [ln for ln in lines if _want(ln)]
    marks = [n for n, ln in enumerate(keep) if '"turn_duration"' in ln and _field(ln, "durationMs")]
    last = marks[-1] if marks else -1
    ui = _last_user_at(keep[last + 1:]) if last >= 0 else -1
    if ui >= 0:  # 收尾之后又来了输入 = 本轮在跑
        head, end, dur, since = last, len(keep), _field(keep[last], "durationMs"), _ts(keep[last + 1 + ui])
    elif last >= 0:  # 已收尾：这一轮是上一个 turn_duration 之后到 last
        head, end, dur, since = (marks[-2] if len(marks) > 1 else -1), last, _field(keep[last], "durationMs"), _ts(keep[last])
    else:  # 没有收尾记录（codex rollout）：本轮从最后一条真人输入起算，token 也只算它之后的行
        head, end, dur = -1, len(keep), None
        ui = _last_user_at(keep)
        if ui >= 0:
            head, since = ui, _ts(keep[ui])
        else:
            since = None  # 认不出起点：下面的 tokens 一并清掉，不拿整段窗口充本轮
    tokens, seen = None, False
    for ln in _dedupe(keep[head + 1:end]):
        if n := _tokens(ln):
            tokens, seen = (tokens or 0) + n, True
    if dur is None and since is None:
        tokens = None  # 既没有收尾记录也认不出本轮起点：整段窗口的合计不代表本轮，不显示（宁缺不猜）
    return {"dur": round(dur / 1000) if dur else None, "tokens": tokens if seen else None,
            "since": int(since) if since else None, "user_at": _user_at(keep), "replay_at": _replay_at(keep)}


def _user_at(lines):
    """末尾窗口里最后一条真人输刻（epoch 秒）；没有返回 None。"""
    j = _last_user_at(lines)
    return int(_ts(lines[j])) if j >= 0 and _ts(lines[j]) else None


def _dedupe(lines):
    """同一 message.id 的多行只保留一行（token 数最大的那条）。
    Claude 一条回复会拆成 thinking / tool_use / text 多行，每行的 usage.output_tokens 是整条回复的累计值，
    逐行累加会把本轮虚高 1.5–2.4 倍（实测 206 MB / 77 MB / 56 MB 三个真实 transcript）。参照
    board_status.py「同 id 只补差额」的做法，这里同 id 只取最大的一次；pi 不带 id、codex 走
    token_usage_record（一响应一行），这两种没有 id 或每行唯一 id，原样保留。"""
    slots, out = {}, []
    for ln in lines:
        mid = _msg_id(ln)
        if not mid:
            out.append(ln)
            continue
        if mid not in slots:
            slots[mid] = len(out)
            out.append(ln)
            continue
        i = slots[mid]
        if (_tokens(ln) or 0) > (_tokens(out[i]) or 0):
            out[i] = ln
    return out


# 只对可能承载这几类信息的行做 json.loads；纯子串判断比正则和「逐行 json.loads」都快（见 ds-report 第 2 步的耗时）
_WANT = ('turn_duration', '"usage"', '"type":"user"', '"type": "user"', '"role":"user"', '"role": "user"',
         '"TodoWrite"', 'update_plan', '"update_steps"', '"TaskUpdate"',
         '"USER_INPUT"', '"PLANNER_RESPONSE"')  # agy transcript


def _want(ln):
    """这行有没有可能参与用时/词数/起点/清单时刻的判断（宁宽不漏）。"""
    return any(s in ln for s in _WANT)


def _json(ln):
    try:
        o = json.loads(ln)
        return o if isinstance(o, dict) else None
    except ValueError:
        return None


def _field(ln, key):
    """turn_duration 行里的 durationMs（毫秒）；不是这行返回 None。"""
    o = _json(ln)
    v = o.get(key) if o and o.get("subtype") == "turn_duration" else None
    return v if isinstance(v, (int, float)) and v > 0 else None


def _tokens(ln):
    """一条回复的**输出** token 数；不是回复或没有 usage 返回 0。
    只算输出：每条回复都会重读整段上下文，累加 input/cache_read 会虚高到百万级。
    claude 记在 message.usage.output_tokens，pi 记在 message.usage.output，codex 单开 token_usage_record，
    agy 记在 PLANNER_RESPONSE 的顶层 output_tokens。"""
    o = _json(ln) or {}
    if o.get("source") == "MODEL" and o.get("type") == "PLANNER_RESPONSE":  # agy：一步一条，顶层记数
        return int(o.get("output_tokens") or 0)
    pl = _payload(o)
    if "token_usage_record" in (o.get("type"), pl.get("type")):  # codex：每次响应一条记录
        # 字段核对（真实 rollout 一条记录）：usage = **本次响应的增量**（input 33 552 / output 75）；
        # turn_token_usage = 本 turn 到此刻的累计（下一条起 output 变 309 = 75 + 234）；
        # thread_token_usage = 整个线程的累计。60 个 rollout / 116 个 turn 逐条累加 usage.output_tokens
        # 恰好等于各自 turn_token_usage 的末值，response_id 也无重复 —— 所以取 usage（增量）相加；
        # 取 turn_/thread_token_usage 才是重复计。
        u = pl.get("usage") if "usage" in pl else o.get("usage")
        return int(u.get("output_tokens") or 0) if isinstance(u, dict) else 0
    m = o.get("message") if isinstance(o.get("message"), dict) else {}
    u = m.get("usage") if isinstance(m.get("usage"), dict) else None
    if not isinstance(u, dict):
        return 0
    if o.get("type") == "message":  # pi
        return int(u.get("output") or 0)
    return int(u.get("output_tokens") or 0) if o.get("type") == "assistant" else 0


def _msg_id(ln):
    """一行属于哪条回复：claude/pi 在 message.id，codex 在 payload.id（response_item）。没有返回 None。"""
    o = _json(ln) or {}
    for holder in (o.get("message") if isinstance(o.get("message"), dict) else None, _payload(o)):
        if isinstance(holder, dict) and isinstance(holder.get("id"), str) and holder["id"]:
            return holder["id"]
    return None


def _payload(o):
    """codex 把内容包在 payload 里；其他格式原样返回。"""
    p = o.get("payload")
    return p if isinstance(p, dict) else o


def _ts(ln):
    """一行 JSON 的时间 -> epoch 秒（claude/pi/codex 在 timestamp，agy 在 created_at）；读不出返回 None。"""
    from datetime import datetime
    o = _json(ln) or {}
    for key in ("timestamp", "created_at"):
        try:
            return datetime.fromisoformat(str(o.get(key)).replace("Z", "+00:00")).timestamp()
        except (ValueError, TypeError, OverflowError, OSError):
            continue
    return None


def _last_user_at(lines):
    """末尾窗口里最后一条**真人输入**在 lines 里的下标；没有返回 -1。
    Claude 的 tool_result 也是 type=user，认了会把本轮起点算成最近一次工具返回（每跑一个工具计时就归零）。"""
    for i in range(len(lines) - 1, -1, -1):
        if '"user"' in lines[i] or '"USER_INPUT"' in lines[i] or '"role":"user"' in lines[i].replace(" ", ""):
            o = _json(lines[i]) or {}
            if _human(o) and _ts(lines[i]):
                return i
    return -1


# codex 会把 AGENTS.md / 环境信息包成一条 role=user 的 message 塞进对话，那不是人打的字
_INJECTED = ("# AGENTS.md instructions", "<environment_context>", "<INSTRUCTIONS>", "<turn_aborted>")


def _injected(text):
    """codex 注入的环境/规则块：开头就是这几个标记（真要说这些内容会写在别的行里）。"""
    return text.lstrip().startswith(_INJECTED)


def _human(o):
    """这一行是不是真人输入：Claude 的 type=user / pi、codex 的 message.role=user，且不是工具结果或环境注入。"""
    if o.get("source") == "USER_EXPLICIT" and o.get("type") == "USER_INPUT":  # agy：正文被包在 <USER_REQUEST> 里
        from tower_app.features.web.core.step_rows import _clean_user
        text = _clean_user(o["content"]) if isinstance(o.get("content"), str) else ""
        return bool(text) and not _from_peer(text)
    if o.get("isMeta") or o.get("isCompactSummary") or o.get("isSidechain"):
        return False
    if o.get("type") not in ("user", "message", "response_item"):
        return False
    m = o.get("message") if isinstance(o.get("message"), dict) else _payload(o)
    if o.get("type") == "response_item" and m.get("type") != "message":
        return False
    if m.get("role") not in ((None, "user") if o.get("type") == "user" else ("user",)):
        return False
    content = m.get("content")
    if isinstance(content, str):
        return bool(content.strip()) and not _injected(content) and not _from_peer(content)
    if not isinstance(content, list):
        return False
    kinds = {c.get("type") if isinstance(c, dict) else None for c in content}
    if not ({"text", "input_text"} & kinds) or ({"tool_result", "toolResult"} & kinds):
        return False  # codex 用 input_text；带工具结果的不算输入
    text = " ".join(str(c.get("text") or "") for c in content if isinstance(c, dict))
    return not _injected(text) and not _from_peer(text)


def _from_peer(text):
    """别的 agent 用 msg.py say 直发的信封（包不包粘贴壳都认）：不是人打的字，不能当本轮起点或「用户又发了新消息」。"""
    return say.parse_envelope(text) is not None


def _replay_at(lines):
    """末尾窗口里最后一次任务清单工具调用的时间（用来比清单文件和回放谁新）；没有返回 0。"""
    for ln in reversed(lines):
        if any(k in ln for k in TODO_EVENT):
            if ts := _ts(ln):
                return int(ts)
    return 0
