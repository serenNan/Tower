"""mirror_ctx.py — 会话页输入框旁的「上下文/额度」圆环数据：上下文 = 该会话 transcript 末尾最新一条 assistant 的 usage 三项输入 token 之和，
Claude 窗口按 会话 --settings env > 全局 ~/.claude/settings.json env > 模型名([1m]/5.x=1M, 3/4/haiku=200K) > 兜底 200K(标估算) 决定；
额度读 mirror_usage.quota()。Codex 从 rollout 读取模型、最近上下文和周额度。只读文件尾部，按 mtime+大小缓存。"""
import json, os, re, subprocess, time
from datetime import datetime

import tower_app.features.sessions.ai as ai
import tower_app.features.sessions.claude_models as claude_models
from tower_app.features.web.core import mirror_plugins
import tower_app.features.web.chat.mirror_ctx_stats as mirror_ctx_stats
from tower_app.features.web.core.mirror_transcript import _find, _tail_lines

DEFAULT_WINDOW = 200_000
WINDOW_1M = 1_000_000
SETTINGS_PATH = "~/.claude/settings.json"
PROC_CACHE_TTL = 120.0
TAIL = 512 * 1024
_C = {}
_CX = {}
_PW = {}


def _epoch(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _pos_int(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v if v > 0 else None
    if isinstance(v, str) and re.fullmatch(r"\d+", v.strip()):
        n = int(v.strip())
        return n if n > 0 else None
    return None


def _env_window(obj):
    if not isinstance(obj, dict) or not isinstance(obj.get("env"), dict):
        return None
    return _pos_int(obj["env"].get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"))


def _settings_file_window(path):
    try:
        with open(path, encoding="utf-8") as f:
            return _env_window(json.load(f))
    except (OSError, ValueError):
        return None


def _global_settings_window():
    path = os.path.expanduser(os.environ.get("TOWER_CLAUDE_SETTINGS") or SETTINGS_PATH)
    return _settings_file_window(path)


def _argv_settings_window(argv, cwd=None):
    if not isinstance(argv, list):
        return None
    found = None
    i = 1
    while i < len(argv):
        tok = str(argv[i])
        val = None
        if tok == "--settings" and i + 1 < len(argv):
            val = str(argv[i + 1])
            i += 2
        elif tok.startswith("--settings="):
            val = tok.split("=", 1)[1]
            i += 1
        else:
            i += 1
            continue
        w = None
        if val.lstrip().startswith("{"):
            try:
                w = _env_window(json.loads(val))
            except ValueError:
                w = None
        elif val:
            p = os.path.expanduser(val)
            if not os.path.isabs(p) and cwd:
                p = os.path.join(cwd, p)
            w = _settings_file_window(p)
        if w is not None:
            found = w
    return found


def _pane_settings_window(pane, now=None):
    pid = (pane or {}).get("id")
    if not isinstance(pid, str) or not pid:
        return None
    key = (pid, (pane or {}).get("sid") or "")
    ts = time.time() if now is None else now
    cached = _PW.get(key)
    if cached and (ts - cached[0]) < PROC_CACHE_TTL:
        return cached[1]
    val = None
    try:
        r = subprocess.run(["herdr", "pane", "process-info", "--pane", pid],
                           capture_output=True, text=True, timeout=2)
        if r.returncode == 0:
            body = json.loads(r.stdout)
            res = body.get("result") if isinstance(body, dict) else None
            info = res.get("process_info") if isinstance(res, dict) else None
            procs = info.get("foreground_processes") if isinstance(info, dict) else None
            for p in (procs if isinstance(procs, list) else ()):
                argv = p.get("argv") if isinstance(p, dict) else None
                if isinstance(argv, list) and argv and os.path.basename(str(argv[0])) == "claude":
                    w = _argv_settings_window(argv, p.get("cwd"))
                    if w is not None:
                        val = w
                        break
    except (OSError, ValueError, subprocess.SubprocessError):
        val = None
    if len(_PW) > 256:
        _PW.clear()
    _PW[key] = (ts, val)
    return val


def _model_window(model):
    s = str(model or "").strip().lower()
    if not s:
        return None
    if "[1m]" in s:
        return WINDOW_1M
    base = re.sub(r"\[[^\]]*\]$", "", s).strip()
    if re.match(r"^(?:claude-)?(?:opus|sonnet|fable)-(?:[5-9]|[1-9]\d)(?:[-.]|$)", base):
        return WINDOW_1M
    if re.match(r"^(?:claude-)?(?:(?:opus|sonnet|haiku)-(?:3|4)|haiku-5|3)(?:[-.]|$)", base):
        return DEFAULT_WINDOW
    return None


def window_info(pane, model="", now=None):
    """-> (窗口上限, 是否为未知模型兜底估算)。优先级：会话 --settings env > 全局 settings.json env > 模型名 > 兜底 200K。"""
    for fn in (lambda: _pane_settings_window(pane, now), _global_settings_window, lambda: _model_window(model)):
        w = fn()
        if w is not None:
            return w, False
    return DEFAULT_WINDOW, True


def window(pane, model="", now=None):
    """返回该 Claude 会话的实际上下文窗口上限（不按会话名写死）。"""
    return window_info(pane, model, now)[0]


def used(path):
    """transcript 路径 -> 最新一条主线 assistant 消息的输入 token 总数；读不到返回 None。"""
    return latest(path)[0]


def model_name(m):
    """claude-opus-5-5 -> Opus 5.5；认不出原样返回。"""
    if re.fullmatch(r"gpt-\d+(?:\.\d+)*(?:-[a-z0-9]+)*", m or ""):
        return "GPT-" + "-".join(x.capitalize() for x in m[4:].split("-"))
    if n := claude_models.name(m):
        return n
    x = re.fullmatch(r"(?:claude-)?([a-z]+)-(\d+)-(\d+)(?:-\d{8})?", m or "")
    return f"{x[1].capitalize()} {x[2]}.{x[3]}" if x else (m or "")


def latest(path):
    """-> (输入 token 总数, 模型, 思考程度, 该 assistant 记录的时间)，取最新一条主线 assistant；读不到 (None, "", "", None)。"""
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
        if _C.get(path, (None,))[0] == key:
            return _C[path][1]
        with open(path, "rb") as f:
            f.seek(max(0, st.st_size - TAIL))
            lines = f.read().split(b"\n")
    except OSError:
        return None, "", "", None
    n = None, "", "", None
    for ln in reversed(lines):
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        u = (o.get("message") or {}).get("usage") if o.get("type") == "assistant" and not o.get("isSidechain") else None
        if isinstance(u, dict):
            n = (sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
                 str(o["message"].get("model") or ""), str(o.get("effort") or ""), _epoch(o.get("timestamp")))
            break
    if len(_C) > 256:
        _C.clear()
    _C[path] = (key, n)
    return n


def _left(iso, now):
    """距重置还剩多久，写法同 claude-hud：42m / 2h 42m / 2h / 1d 5h / 1d；已过期或读不到返回空。"""
    try:
        m = -(-(datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp() - now) // 60)
    except ValueError:
        return ""
    if m <= 0:
        return ""
    m, h = int(m), int(m) // 60
    if m < 60:
        return f"{m}m"
    if h >= 24:
        return f"{h // 24}d {h % 24}h" if h % 24 else f"{h // 24}d"
    return f"{h}h {m % 60}m" if m % 60 else f"{h}h"


def _q(p, at, now):
    return None if p is None else {"pct": p, "left": _left(at, now) if at else ""}


def _codex_latest(path):
    """独立倒读最新 turn、非空 info、额度和 turn_context 时间；长工具输出时扩大到最多 8MiB。"""
    try:
        st = os.stat(path)
        key = st.st_mtime_ns, st.st_size
        if _CX.get(path, (None,))[0] == key:
            return _CX[path][1]
        turn = info = limits = turn_ts = None
        size = TAIL
        while True:
            lines, full = _tail_lines(path, size)
            for line in reversed(lines):
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(o, dict) or not isinstance(p := o.get("payload"), dict):
                    continue
                if o.get("type") == "turn_context" and turn is None:
                    turn = p
                    turn_ts = o.get("timestamp")
                if o.get("type") == "event_msg" and p.get("type") == "token_count":
                    if info is None and isinstance(p.get("info"), dict) and p["info"]:
                        info = p["info"]
                    if limits is None and isinstance(p.get("rate_limits"), dict):
                        limits = p["rate_limits"]
                if turn is not None and info is not None and limits is not None:
                    break
            if full or size >= 8 * 1024 * 1024 or (turn is not None and info is not None and limits is not None):
                break
            size *= 4
    except OSError:
        return {}, {}, {}, None
    out = turn or {}, info or {}, limits or {}, _epoch(turn_ts)
    if len(_CX) > 256:
        _CX.clear()
    _CX[path] = key, out
    return out


def _codex_card(pane, path, now):
    path = os.fspath(path)
    if path.startswith("codex-canonical:"):
        path = _find(dict(pane, sid=pane.get("sid") or path.partition(":")[2]))
    if not path:
        return None
    turn, info, limits, model_at = _codex_latest(path)
    n, win = (info.get("last_token_usage") or {}).get("total_tokens"), info.get("model_context_window")
    if not isinstance(n, (int, float)) or not isinstance(win, (int, float)) or win <= 12000:
        return None
    primary = limits.get("primary") or {}
    seven = None
    if primary.get("window_minutes") == 10080 and primary.get("used_percent") is not None:
        at = primary.get("resets_at")
        try:
            iso = datetime.fromtimestamp(at).astimezone().isoformat() if at is not None else None
        except (TypeError, ValueError, OverflowError, OSError):
            iso = None
        seven = _q(primary["used_percent"], iso, now)
    return dict(pct=min(100, max(0, round((n - 12000) * 100 / (win - 12000)))), used=n, win=win,
                model=model_name(turn.get("model")), effort=turn.get("effort") or "", seven=seven,
                model_at=model_at, git=mirror_plugins.ask("git.info", path, default=None, safe=True))


def card(pane, path, now=None):
    """-> 圆环数据 {pct, used, win, model, effort, five, seven, git, ran?, cost?}；额度/Git 读不到为 None，已开/花费读不到就没有这两个键。"""
    if ai.can(pane, "card"):
        return ai.call(pane, "card", pane, path, now)
    if pane.get("agent") not in ("claude", "codex") or not path:
        return None
    ts = time.time() if now is None else now
    if pane.get("agent") == "codex":
        return _codex_card(pane, path, ts)
    n, model, effort, model_at = latest(path)
    if n is None:
        return None
    win, estimated = window_info(pane, model, ts)
    q = mirror_plugins.ask("quota.claude", ts, default=None, safe=True) or {}
    out = {"pct": min(100, round(n * 100 / win)), "used": n, "win": win, "model": model_name(model), "effort": effort,
           "model_at": model_at,
           "five": _q(q.get("five"), q.get("five_at"), ts), "seven": _q(q.get("seven"), q.get("seven_at"), ts), "git": mirror_plugins.ask("git.info", path, default=None, safe=True),
           **mirror_ctx_stats.read(path)}
    if estimated:
        out["win_estimated"] = True
    return out
