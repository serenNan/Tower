"""Antigravity CLI（agy）只读适配：会话文件定位与 sid 来源。

agy 与 gemini 的两点不同：
1) herdr 也不报 agent_session，但 agy 的会话号由它自己生成，不能像 gemini 那样开线时预传 --session-id；
2) 会话号只在进程跑起来后才知道，所以靠 agy 注入 hook 子进程的环境变量
   与输入事件里的 conversationId 建立映射。没有可信会话号时按「身份未就绪」显示。

路径：会话记录在 ~/.gemini/antigravity-cli/brain/<conversation_id>/.system_generated/logs/transcript_full.jsonl
（transcript.jsonl 是它的精简版，少 tool_calls 的完整参数，读 full）。路径调用时读环境变量。"""
import json
import logging
import os
import re
import time
from datetime import datetime
from urllib.parse import unquote, urlparse
from tower_app.features.web.core import fail_log, safe_save
from tower_app.features.web.core.step_rows import is_transcript, split_model, transcript_sid, valid

TAIL = 256_000


def home():
    return os.environ.get("TOWER_AGY_HOME") or os.path.expanduser("~/.gemini/antigravity-cli")


def brain():
    return os.path.join(home(), "brain")


def _map_path():
    """pane -> sid 映射表；由 SessionStart 和 Stop hook 写。"""
    if os.environ.get("TOWER_AGY_PANES"):
        return os.environ["TOWER_AGY_PANES"]
    repo = os.environ.get("TOWER_REPO") or os.path.expanduser("~/Projects/Tower")
    return os.path.join(repo, ".local", "agy-panes.json")


_MAP = {}  # {"key": (路径, mtime_ns, size), "map": {pane: sid}}；文件没变就不重读（每页每个 pane 都问）


def _pane_map():
    path = _map_path()
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime_ns, st.st_size)
    if _MAP.get("key") != key:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        panes = data.get("panes") if isinstance(data, dict) else None
        _MAP.update(key=key, map={k: v for k, v in (panes.items() if isinstance(panes, dict) else ()) if valid(v)})
    return _MAP["map"]


def pane_sid(pane_id):
    """herdr pane -> agy 会话语义 id；没有映射返回 None。"""
    return _pane_map().get(pane_id)


def ledger_sid(pane_id):
    """pane -> 台账里这条 agy 线记的 sid（接入时若有预置）；否则回落映射表。"""
    try:
        import tower_app.features.web.home.mirror_docs_index as dix
        tasks = dix.by_pane()
        t = tasks.get(pane_id) or {}
        if t.get("runtime") == "agy" and valid(t.get("session")):
            return t["session"]
    except ImportError:
        logging.getLogger(__name__).debug("agy 台账索引未加载")
    return pane_sid(pane_id)


def transcript_path(sid):
    """sid -> transcript_full.jsonl 路径；文件不存在返回 None。"""
    if not valid(sid):
        return None
    path = os.path.join(brain(), sid, ".system_generated", "logs", "transcript_full.jsonl")
    return path if os.path.isfile(path) else None


def find(sid):
    return transcript_path(sid)


_META = {}  # {"key": (路径, mtime_ns, size), "map": {sid: cwd}}；文件没变就不重读（每个 pane 都问）


def _metadata_path():
    return os.path.join(home(), "cache", "conversation_metadata.json")


def metadata_stamp():
    """conversation_metadata.json 的 (路径, mtime_ns, size)；文件不在返回 None。

    给调用方当缓存 key 用：transcript 先写、元数据后写时，只按 transcript 的 mtime 缓存
    会把「还不知道 cwd」永久缓住。
    """
    path = _metadata_path()
    try:
        st = os.stat(path)
    except OSError:
        return None
    return path, st.st_mtime_ns, st.st_size


def _workspace(item):
    """conversation_metadata 的一条 -> 首个 file:// 工作区 URI 的本地绝对路径；读不出返回 None。"""
    summary = item.get("summary") if isinstance(item, dict) else None
    uris = summary.get("WorkspaceURIs") if isinstance(summary, dict) else None
    for uri in uris if isinstance(uris, list) else ():
        if not isinstance(uri, str):
            continue
        u = urlparse(uri)
        if u.scheme != "file":
            continue
        cwd = unquote(u.path or "")
        if os.path.isabs(cwd) and "\0" not in cwd:
            return cwd
    return None


def _metadata():
    """sid -> 工作区 cwd；按 cache/conversation_metadata.json 的 mtime+大小缓存。"""
    path = _metadata_path()
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_mtime_ns, st.st_size)
    if _META.get("key") != key:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        convs = data.get("conversations") if isinstance(data, dict) else None
        out = {}
        for sid, item in (convs.items() if isinstance(convs, dict) else ()):
            if valid(sid) and (cwd := _workspace(item)):
                out[sid] = cwd
        _META.update(key=key, map=out)
    return _META["map"]


def workspace_cwd(path):
    """agy transcript -> 会话工作区（transcript 里没有 cwd，记在 conversation_metadata.json）；不知道返回 None。"""
    sid = transcript_sid(path)
    return _metadata().get(sid) if sid else None


def _lines(path, tail):
    try:
        with open(path, "rb") as f:
            f.seek(max(0, f.seek(0, 2) - tail))
            raw = f.read().decode("utf-8", "replace")
    except (OSError, TypeError):
        return []
    out = []
    for line in raw.splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue  # 首行可能被截断
        if isinstance(o, dict):
            out.append(o)
    return out


FULL_PERMISSION = "--dangerously-skip-permissions"  # 会话内无法切换，只能启动时给；所有 agy 线统一带


def launch_args(model, effort):
    """模型已含档位时以模型 ID 为准，避免 agy 拒绝冲突参数；一律带完全权限开关。"""
    if split_model(model)[1]:
        effort = ""
    args = [value for flag, setting in (("--model", model), ("--effort", effort))
            if setting for value in (flag, setting)]
    return [*args, FULL_PERMISSION]


_VER = re.compile(r"[\d.]+")

_FAMILY = (("gemini-3.8-flash", "Gemini 3.8 Flash"), ("gemini-4-neon", "Gemini 4 Neon"),
           ("gemini-4-argon", "Gemini 4 Argon"), ("gemini-4-hydrogen", "Gemini 4 Hydrogen"),
           ("gemini-pro-orchestrator-neon", "Orchestrator (Neon)"),
           ("gemini-pro-orchestrator-g1-pro", "Orchestrator (Argon)"),
           ("claude-opus-5-5", "Claude Opus 5.5"), ("claude-sonnet-5-5", "Claude Sonnet 5.5"),
           ("gpt-oss-120b", "GPT-OSS 120B"))


def model_name(model):
    """gemini-4-neon-medium -> Gemini 4 Neon：先去尾部档位词，再按已知家族给展示名；认不出原样返回。

    agy 把档位并在模型 ID 尾部（同一个 --model 参数），所以展示名不带档位。
    """
    m = str(model or "")
    if not m:
        return ""
    base = split_model(m)[0]
    for slug, name in _FAMILY:
        if base == slug:
            return name
    parts = re.split(r"[-_]", base)
    if parts[0] == "gemini":  # 通用兜底：gemini-2.5-pro-exp -> Gemini 2.5 Pro Exp
        return "Gemini " + " ".join(p if _VER.fullmatch(p) else p.capitalize() for p in parts[1:] if p) or base
    if parts[0] == "claude":  # claude-3-7-sonnet -> Claude 3.7 Sonnet
        nums = [p for p in parts[1:] if p.isdigit()]
        if len(nums) >= 2:
            rest = [p.capitalize() for p in parts[1:] if not p.isdigit()]
            return f"Claude {nums[0]}.{nums[1]}" + (" " + " ".join(rest) if rest else "")
        return "Claude " + " ".join(p.capitalize() for p in parts[1:] if p) or base
    if base.startswith("gpt-oss"):  # gpt-oss-120b -> GPT-OSS 120B
        return "GPT-OSS " + " ".join(p.upper() for p in parts[2:] if p) or base
    return m


def _epoch(text):
    """created_at（ISO，带 Z）-> epoch 秒；读不出返回 None。"""
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _n(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def latest(path, tail=TAIL):
    """-> {"model", "effort", "text", "used", "at"}；读不到给空 dict。

    model/text 取最后一条，used 取末条带 token 的 PLANNER_RESPONSE 的 input+cache_read（不含 output），
    at 是那条记录的 created_at（epoch 秒）。"""
    lines = _lines(path, tail)
    model = ""
    for o in reversed(lines):
        if isinstance(o.get("model"), str) and o["model"]:
            model = o["model"]
            break
    from tower_app.features.web.core.step_rows import normalize
    text = ""
    for o in reversed(normalize(lines)):
        if o.get("type") != "assistant":
            continue
        for b in reversed((o.get("message") or {}).get("content") or []):
            if isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip():
                text = b["text"].strip()
                break
        if text:
            break
    used = at = None
    for o in reversed(lines):
        if o.get("source") != "MODEL" or o.get("type") != "PLANNER_RESPONSE":
            continue
        i, c = _n(o.get("input_tokens")), _n(o.get("cache_read_tokens"))
        if i is None and c is None:
            continue
        used, at = int((i or 0) + (c or 0)), _epoch(o.get("created_at"))
        break
    return {"model": model, "effort": split_model(model)[1], "text": text, "used": used, "at": at}


# 上下文窗口：按模型家族给（agy 不报窗口，按各家官方口径）。
WINDOWS = (("claude", 200_000), ("gpt", 128_000), ("oss", 128_000))
WINDOW = 1_000_000  # gemini 系与认不出的一律按 gemini 的 1M


def window(model):
    """模型 -> 上下文窗口（token）。"""
    base = split_model(model)[0].lower()
    for prefix, win in WINDOWS:
        if base.startswith(prefix) or f"-{prefix}" in base:
            return win
    return WINDOW


def card(pane, path, now=None):
    """上下文圆环数据（口径同其他工具）：pct/used/win/model/effort/model_at/git(+five/seven)。

    five/seven 只在 agy 额度缓存未过期且有对应组时加，口径同 mirror_ctx._q（pct 为已用、left 为距重置）；
    拿不到就不加这两个键，前端据缺键不画那两行，也不给 balance。"""
    info = latest(path) if path else None
    if not info or not info.get("model"):
        return None
    used, win = info.get("used"), window(info["model"])
    pct = min(100, max(0, round(used * 100 / win))) if used is not None and win else None
    out = {"pct": pct, "used": used, "win": win, "model": model_name(info["model"]),
           "effort": info.get("effort") or "", "model_at": info.get("at"), "git": _git(path)}
    out.update(_quota(info["model"], time.time() if now is None else now))
    return out


def _quota(model, now):
    """模型 -> 圆环的 five/seven 两键；缓存缺失/过期/该组没有就不给（返回空 dict）。"""
    try:
        from tower_app.features.web.core import mirror_plugins as plugins
        import tower_app.features.web.chat.mirror_ctx as mirror_ctx
        q = plugins.ask("quota.agy_for_model", model, now, default=None, safe=True)
    except Exception:
        fail_log.note()
        return {}
    if not q:
        return {}
    out = {}
    for key, used, at in (("five", q["five_used"], q["five_at"]), ("seven", q["seven_used"], q["seven_at"])):
        if used is None:   # 该组没有这一档就不加这个键（前端据缺键不画那行）
            continue
        try:  # _q 的 left 吃 ISO 时间，额度缓存里的是 epoch 秒
            iso = datetime.fromtimestamp(int(at)).astimezone().isoformat() if at else None
        except (TypeError, ValueError, OverflowError, OSError):
            iso = None
        out[key] = mirror_ctx._q(round(used), iso, now)
    return out


def _git(path):
    """工作时间线（经核心插件口子询问）；不可用或插件关着就不带。"""
    try:
        from tower_app.features.web.core import mirror_plugins
        return mirror_plugins.ask("git.info", path, default=None, safe=True)
    except Exception:
        logging.getLogger(__name__).debug("agy git 信息不可用", exc_info=True)
        return None


def latest_model(path):
    return latest(path).get("model", "")


def last_text(path):
    return latest(path).get("text", "")


def record_pane(pane_id, sid):
    """把 pane -> sid 写进映射表（SessionStart hook 调；加锁防并发写坏）。读改写失败返回 False。"""
    if not isinstance(pane_id, str) or not pane_id or not valid(sid):
        return False
    path = _map_path()
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        import fcntl
        with open(path + ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = {}
            if not isinstance(data, dict):
                data = {}
            panes = data.get("panes") if isinstance(data.get("panes"), dict) else {}
            panes[pane_id] = sid  # 同一 pane 换了会话（续接/重开）时覆盖，只留最新
            data.update(panes=panes, updated=time.strftime("%Y-%m-%dT%H:%M:%S"))
            safe_save.write(path, json.dumps(data, ensure_ascii=False))
        return True
    except OSError as exc:
        logging.getLogger(__name__).error("agy 映射写入失败 pane=%s: %s", pane_id, type(exc).__name__)
        return False


def new_session(since, text):
    """刚起的会话还没报出会话号时兜底：since 之后改过、开头含这段文字的最新一份记录，返回会话号，没有给空串。"""
    best = None
    try:
        names = os.listdir(brain())
    except OSError:
        return ""
    for sid in names:
        path = transcript_path(sid)
        try:
            mtime = os.stat(path).st_mtime if path else 0
            if not path or mtime < since or (best and mtime <= best[0]):
                continue
            with open(path, "rb") as f:
                head = f.read(TAIL)
        except OSError:
            continue
        if text.encode("utf-8") in head:
            best = (mtime, sid)
    return best[1] if best else ""
