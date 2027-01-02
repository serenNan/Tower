#!/usr/bin/env python3
"""ctx_codex.py — Codex rollout 的状态行,ctx.py 里 `status_line` 检出 rollout 就分派到
这里(rollout 与 Claude transcript 是两种 jsonl 格式,判据见 `is_rollout`)。

Codex rollout 每行一个 JSON,相关记录形如:
    {"type":"session_meta","payload":{"id":...}}                       # 首行,判定依据
    {"type":"turn_context","payload":{"turn_id":...,"model":...,"effort":...}}
    {"type":"event_msg","payload":{"type":"token_count","info":{...}},"rate_limits":{...}}
拿模型/effort 用最后一条 turn_context;上下文占比/周额度用最后一条 token_count 事件。
两者各自倒读到找到为止(参考 tower_app.ctx._last_assistant_message 的分块倒读),
大文件不整份读进内存。
"""
import json, os
from tower_app.features.web.core import fail_log

_TAIL_START = 256 << 10  # 起始倒读块 256KiB,不够再 x4 扩大


def _folder(cwd):
    if not cwd:
        return None
    return os.path.basename(cwd.rstrip("/")) or None


def is_rollout(path):
    """首条有效记录 type=="session_meta" 即为 Codex rollout;读失败/为空返回 False。"""
    if not path:
        return False
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    return json.loads(line).get("type") == "session_meta"
                except ValueError:
                    return False
    except OSError:
        return False
    return False


def _last_matching(path, predicate, budget=8 << 20):
    """从文件尾往前找最后一条满足 predicate 的记录;不够就翻倍扩大读取窗口。"""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None
    chunk = min(size, _TAIL_START) if size else 0
    while True:
        try:
            with open(path, "rb") as f:
                f.seek(size - chunk)
                lines = f.read().decode("utf-8", "ignore").split("\n")
        except OSError:
            return None
        for ln in reversed(lines if chunk >= size else lines[1:]):  # 掐头:可能是半行
            ln = ln.strip()
            if not ln:
                continue
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if predicate(d):
                return d
        if chunk >= size or chunk >= budget:
            return None
        chunk = min(size, chunk * 4)


def codex_status(path, cwd):
    """`🤖 模型  🧠 effort  📁 文件夹  ⚡ 上下文%  📅 周额度%` 一行;任一段取不到就省掉,
    全无返回空串,不抛异常。⚡ = (last_token_usage.total_tokens - 12000) /
    (model_context_window - 12000),两者都从 rollout 读,不写死;📅 = 同一条
    token_count 记录的 rate_limits.primary.used_percent。低余量红点复用 ctx.WARN_LEFT
    (延迟导入:ctx.py 顶层 import 本模块做分派,这里不能反向在模块顶层 import ctx)。"""
    try:
        from tower_app.ctx import WARN_LEFT

        tc = (_last_matching(path, lambda d: d.get("type") == "turn_context") or {}).get("payload") or {}
        tok = _last_matching(path, lambda d: d.get("type") == "event_msg"
                              and (d.get("payload") or {}).get("type") == "token_count"
                              and (d.get("payload") or {}).get("info"))
        pct = quota = None
        if tok:
            info = tok["payload"]["info"]
            window = info.get("model_context_window")
            last = (info.get("last_token_usage") or {}).get("total_tokens")
            if window and window > 12000 and last is not None:
                pct = min(100, max(0, round((last - 12000) / (window - 12000) * 100)))
            used_percent = ((tok["payload"].get("rate_limits") or {}).get("primary") or {}).get("used_percent")
            if used_percent is not None:
                quota = round(used_percent)

        segs = [("🤖", tc.get("model")), ("🧠", tc.get("effort")), ("📁", _folder(cwd)),
                ("⚡", None if pct is None else f"{pct}%"),
                ("📅", None if quota is None else f"{quota}%")]
        low = (pct is not None and 100 - pct <= WARN_LEFT) or (quota is not None and 100 - quota <= WARN_LEFT)
        body = "  ".join(f"{icon} {v}" for icon, v in segs if v)
        return ("🔴 " if low and body else "") + body
    except Exception:
        fail_log.note()
        return ""
