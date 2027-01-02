"""pi（接 DeepSeek 的 CLI agent）只读适配：最后一条 assistant 的模型、思考档位、上下文用量与 cwd。

模型显示名和上下文窗口取 pi 自己的模型配置（~/.pi/agent/models.json：模型的 name / contextWindow，
没写 contextWindow 时是 pi 的默认 128000，与其底栏一致）；配置里没有的模型回落到本机 Magpie 声明表。
额度与 OpenCode 的 WorkBuddy 同一个池（wb-local -> 127.0.0.1:3425），可用就直接复用，过期/未知/歧义一律不显示。
只读文件尾部，按 mtime+大小缓存；热路径不整读 jsonl。"""
import json, math, os
from datetime import datetime

from tower_app.features.sessions import local_models
from tower_app.features.web.core import fail_log, mirror_plugins
from tower_app.features.web.core.mirror_transcript import _tail_lines

TAIL = 512 * 1024
DEFAULT_WINDOW = 128_000  # pi 模型配置没写 contextWindow 时的默认窗口
_C = {}
_M = {}
_MKEY = None


def _valid(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)


def _at(ts):
    """message.timestamp 是毫秒 epoch；字符串按 ISO 解析。读不出返回 None。"""
    if _valid(ts):
        return float(ts) / 1000 if ts > 1e11 else float(ts)
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def models(path=None):
    """pi 的模型配置 -> {model_id: {"name","contextWindow"}}；provider 名的 modelOverrides 也并进来。
    读不到（或结构不符）返回空表，此时窗口走 DEFAULT_WINDOW、显示名回落到 Magpie。"""
    global _M, _MKEY
    path = path or os.environ.get("TOWER_PI_MODELS") or os.path.expanduser("~/.pi/agent/models.json")
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    if _MKEY == key:
        return _M
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        doc = {}
    providers = doc.get("providers") if isinstance(doc, dict) else None
    for conf in (providers or {}).values() if isinstance(providers, dict) else []:
        if not isinstance(conf, dict):
            continue
        for m in conf.get("models") or []:
            if isinstance(m, dict) and isinstance(m.get("id"), str):
                out[m["id"]] = {"name": m.get("name") if isinstance(m.get("name"), str) else "",
                                "contextWindow": m.get("contextWindow")}
        for mid, ov in (conf.get("modelOverrides") or {}).items() if isinstance(conf.get("modelOverrides"), dict) else []:
            if isinstance(ov, dict):
                out.setdefault(mid, {}).update({k: v for k, v in ov.items() if k in ("name", "contextWindow")})
    _M, _MKEY = out, key
    return out


def _magpie(model_id):
    """本机 Magpie 声明的模型表（mirror_workbuddy_quota.refresh_models 落盘）；没有缓存就是空表，不联网。"""
    try:
        return local_models.table().get(model_id) or {}
    except Exception:
        fail_log.note()
        return {}


def label(model_id):
    """workbuddy/deepseek-v4.1-flash -> DeepSeek-V4.1-Flash：先取 Magpie 的 display_name（和 OpenCode 显示
    同一个模型时是同一个名字），再取 pi 配置的 name，都没有就只去掉 workbuddy/ 这类 provider 前缀。"""
    mid = str(model_id or "")
    if not mid:
        return ""
    return _magpie(mid).get("display_name") or (models().get(mid) or {}).get("name") or mid.rsplit("/", 1)[-1]


def window(model_id):
    """上下文窗口：pi 模型配置的 contextWindow，没配就是 pi 的默认 128000（与它底栏的 x/128k 一致）。"""
    win = (models().get(str(model_id or "")) or {}).get("contextWindow")
    return int(win) if _valid(win) and win > 0 else DEFAULT_WINDOW


def latest(path):
    """-> {"model","model_id","effort","used","at"}：模型/档位/用量取最后一条 assistant，
    缺的项回落到 model_change / thinking_level_change 记录；没有可认的记录返回 None。"""
    try:
        st = os.stat(path)
        key = st.st_mtime_ns, st.st_size
        hit = _C.get(path)
        if hit and hit[0] == key:
            return hit[1]
        lines, _ = _tail_lines(os.fspath(path), TAIL)
    except (OSError, TypeError):
        return None
    msg = change = think = None
    for ln in reversed(lines):
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        kind = o.get("type")
        if kind == "message" and msg is None and isinstance(o.get("message"), dict) and o["message"].get("role") == "assistant":
            msg = o["message"]
        elif kind == "model_change" and change is None:
            change = o
        elif kind == "thinking_level_change" and think is None:
            think = o
        if msg is not None and change is not None and think is not None:
            break
    if msg is None and change is None:
        out = None
    else:
        m, usage = msg or {}, (msg or {}).get("usage") if isinstance((msg or {}).get("usage"), dict) else {}
        tokens = usage.get("totalTokens")
        model_id = str(m.get("model") or (change or {}).get("modelId") or "")
        out = {"model": label(model_id), "model_id": model_id,
               "effort": str(m.get("thinkingLevel") or (think or {}).get("thinkingLevel") or ""),
               "used": int(tokens) if _valid(tokens) and tokens >= 0 else None,
               "at": _at(m.get("timestamp") or (change or {}).get("timestamp"))}
    _C[path] = key, out
    return out


def credits():
    """本机 WorkBuddy/Magpie 额度池的剩余/总量（pi 的 wb-local 与 OpenCode 同池）；
    available 不为 True、数值坏、多账号歧义时返回 None。"""
    try:
        wb = mirror_plugins.ask("quota.workbuddy", default=None, safe=True) or {}
    except Exception:
        fail_log.note()
        return None
    remaining, total = wb.get("remaining"), wb.get("total")
    if wb.get("available") is not True or not (_valid(remaining) and _valid(total)) or total <= 0:
        return None
    return {"remaining": remaining, "total": total, "read_at": _at(wb.get("read_at"))}


def _balance():
    """圆环卡片里的「剩余额度」：数值走与状态行同一个 6 位有效数字规则。"""
    c = credits()
    if not c:
        return None
    from tower_app.features.web.chat.mirror_status_line import _g6
    return {"value": f'剩余 {_g6(c["remaining"])} / {_g6(c["total"])} 积分', "updated_at": c.get("read_at")}


def card(pane, path, now=None):
    """上下文圆环：已用量取最后一条 assistant 的 usage.totalTokens，窗口取模型配置；
    额度不可用时 balance 为 None（卡片显示「—」），不拿别的数顶。"""
    info = latest(path) if path else None
    if not info:
        return None
    used, win = info.get("used"), window(info.get("model_id"))
    pct = min(100, max(0, round(used * 100 / win))) if used is not None and win else None
    return {"pct": pct, "used": used, "win": win, "model": info["model"], "effort": info.get("effort") or "",
            "model_at": info.get("at"), "git": mirror_plugins.ask("git.info", path, default=None, safe=True), "balance": _balance()}
