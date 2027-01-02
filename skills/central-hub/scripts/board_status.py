#!/usr/bin/env python3
"""board_status.py — Claude Code Stop hook：最后一句 + AWAITING + 累计估算花费 -> $TOWER_BOARD_STATUS_DIR/<sid>.json。
不调模型不联网，异常静默 exit 0；按 offset 增量解析；写完后台防抖触发一次看板重建。--rebuild <transcript> 全量重算打印花费（对账，不写状态）。"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import glob, json, os, re, sys, time
from datetime import datetime
from pathlib import Path

from tower_app.features.web.core import fail_log, safe_save
import tower_app.features.sessions.claude_models as claude_models
import tower_app.features.web.chat.awaiting_done as awaiting_done


DEFAULT_DIR = Path(__file__).resolve().parents[3] / ".local" / "board-status"
PRICES = {  # 与 Claude Code 自带价目表一致；(input, output, cache_read, cache_write_5m) 美元/百万 token
    "claude-opus-5-5": (4, 20, 0.2, 5),
    "claude-sonnet-5-5": (2, 10, 0.1, 2.5),
    "claude-fable-5-1": (10, 50, 0.25, 12.5),
    "claude-haiku-5-5": (0.1, 0.5, 0.01, 0.125),
    "claude-opus-5": (5, 25, 0.5, 6.25),
    "claude-sonnet-5": (2, 10, 0.2, 2.5),
    "claude-fable-5": (10, 50, 1, 12.5),
}
LONG = {"claude-haiku-5-5": (100_000, (0.5, 2.5, 0.05, 0.625))}  # 单次提示超阈值整条按长上下文价
AWAIT_RE = re.compile(r"(?m)^[ \t⏺●]*AWAITING:[ \t]*(.*)$")
ITEM_RE = re.compile(r"^[ \t]*\d+[.、)][ \t]*(\S.*?)[ \t]*$")
NOTE_RE = re.compile(r"^(?: {2,}|\t)\S")
MARKER_RE = re.compile(r"(?m)^[ \t]*(BLOCKED|DONE|REPORT)(?:[ \t]+[^\r\n]*)?[ \t]*\r?$")


def parse_awaiting(txt):
    """最后一个AWAITING块；同行内容算一项，续收紧跟的编号行（跳过缩进说明行），不限条数。"""
    lines = txt.splitlines()
    for index in range(len(lines) - 1, -1, -1):
        header = AWAIT_RE.fullmatch(lines[index])
        if header is None:
            continue
        first = header[1].strip()
        items = [first] if first else []
        for line in lines[index + 1:]:
            item = ITEM_RE.fullmatch(line)
            if item is not None:
                items.append(item[1].strip())
                continue
            if items and NOTE_RE.match(line):
                continue
            break
        return items
    return []


def state_fields(txt, previous_state=""):
    """最后一条 assistant 文本 -> 状态及合并信息；先解析完整 AWAITING，不受旧字段截断影响。"""
    items = parse_awaiting(txt)
    pending = next((item for item in items if item.startswith("待合")), "")
    markers = set(MARKER_RE.findall(txt))
    fields = dict(state="", merge_branch="", merge_sha="")
    if pending:
        fields["state"] = "待合"
        merge = re.fullmatch(r"待合\s+(\S+)\s+([0-9a-fA-F]{7,40})", pending)
        if merge:
            fields.update(merge_branch=merge[1], merge_sha=merge[2])
    elif "BLOCKED" in markers or any(item.startswith("卡住") for item in items):
        fields["state"] = "卡住"
    elif markers & {"DONE", "REPORT"} or (items == ["无"] and previous_state != "待合"):
        fields["state"] = "完成"
    elif items and items != ["无"]:
        fields["state"] = "等用户"
    return fields


def cost_of(model, u):
    live = claude_models.price(model)  # 先查 Claude Code 自己的价目缓存，新模型不用改代码；没有才用上面的表
    if not live and model not in PRICES:
        return None
    base, above, long_p = live or (PRICES[model], *LONG.get(model, (None, None)))
    g = lambda k: u.get(k) or 0
    cc = u.get("cache_creation") or {"ephemeral_5m_input_tokens": g("cache_creation_input_tokens")}
    w5, w1 = cc.get("ephemeral_5m_input_tokens") or 0, cc.get("ephemeral_1h_input_tokens") or 0
    long_ctx = above is not None and g("input_tokens") + g("cache_read_input_tokens") + g("cache_creation_input_tokens") > above
    pin, pout, pcr, pcw = long_p if long_ctx else base
    c = g("input_tokens") * pin + g("output_tokens") * pout + g("cache_read_input_tokens") * pcr + w5 * pcw + w1 * 2 * pin  # 1h 写按 2×input
    return c * (1.1 if u.get("inference_geo") == "us" else 1) / 1e6


def read_new(path, offset):
    """-> (新增完整行列表, 新 offset)。半行留到下次；文件变小则从头读。"""
    try:
        with open(path, "rb") as f:
            if os.fstat(f.fileno()).st_size < offset:
                offset = 0
            f.seek(offset)
            data = f.read()
    except OSError:
        return [], offset
    end = data.rfind(b"\n")
    return ([], offset) if end < 0 else (data[:end].split(b"\n"), offset + end + 1)


def text_of(msg):
    c = msg.get("content")
    return c if isinstance(c, str) else "\n".join(
        b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")


def local_iso(ts):
    """transcript 时间戳（UTC，2026-10-17T09:40:12.345Z）-> 本地 %Y-%m-%dT%H:%M:%S；解析不了返回当前时间。"""
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%dT%H:%M:%S")
    except (AttributeError, ValueError):
        return time.strftime("%Y-%m-%dT%H:%M:%S")


def note_state(st, txt, ts=None):
    fields = state_fields(txt, st.get("state", ""))
    if fields["state"] != st.get("state", ""):
        st["state_at"] = local_iso(ts) if fields["state"] else ""
    st.update(fields)


def note_text(st, txt, ts=None):
    if txt:
        st["last_line"] = next(l for l in txt.splitlines() if l.strip()).strip()[:80]
        items = parse_awaiting(txt)
        before = "；".join(st.pop("awaiting_raw", None) or [])[:80] or st.get("awaiting")  # 用户划掉过几件的，跟没划掉时的原文比
        st["awaiting_items"] = [] if items == ["无"] else items
        st["_closing"] = bool(items)
        aw = "；".join(st["awaiting_items"])[:80]
        if aw != before:  # 文字变了才重记「开始等」的时间，没变保留原来的
            st["awaiting_at"] = local_iso(ts) if aw else ""
        st["awaiting"] = aw


def apply_lines(st, path, lines, main):
    last = st["last_ids"].get(path) or [None, 0]
    last_text = None
    for raw in lines:
        try:
            row = json.loads(raw)
            msg = row.get("message")
            if row.get("type") != "assistant" or not isinstance(msg, dict):
                continue
            if main:
                txt, ts = text_of(msg).strip(), row.get("timestamp")
                note_text(st, txt, ts)
                if txt:
                    last_text = txt, ts
            u, mid, model = msg.get("usage"), msg.get("id"), msg.get("model", "")
            if not isinstance(u, dict):
                continue
            c = cost_of(model, u)
            new = not (mid and mid == last[0])  # 同 id 多行是流式累积：只补差额（output 逐行增长）
            if c is None:
                st["unpriced_msgs"] += new
                last = [mid, 0]
                continue
            delta = c if new else max(c - last[1], 0)
            last = [mid, c if new else max(c, last[1])]
            st["cost_usd"] += delta
            st["by_model"][model] = st["by_model"].get(model, 0) + delta
        except Exception:
            continue  # 坏行跳过
    if last_text is not None:
        note_state(st, *last_text)
    st["last_ids"][path] = last


def update(st, tp):
    subs = sorted(glob.glob(os.path.splitext(tp)[0] + "/subagents/*.jsonl"))
    for path, main in [(tp, True)] + [(p, False) for p in subs]:
        lines, st["offsets"][path] = read_new(path, st["offsets"].get(path, 0))
        apply_lines(st, path, lines, main)
    st["cost_usd"] = round(st["cost_usd"], 4)
    st["by_model"] = {k: round(v, 4) for k, v in st["by_model"].items()}
    return st


def blank():
    return {"offsets": {}, "last_ids": {}, "cost_usd": 0.0, "by_model": {}, "unpriced_msgs": 0, "last_line": "", "awaiting": "", "awaiting_at": "",
            "state": "", "state_at": "", "merge_branch": "", "merge_sha": "", "awaiting_items": []}


def save(d, sid, st):
    awaiting_done.settle(sid, st, st.pop("_closing", False))
    safe_save.write(d / f"{sid}.json", json.dumps(st, ensure_ascii=False))


def status_dir():
    return Path(os.environ.get("TOWER_BOARD_STATUS_DIR") or DEFAULT_DIR)


def refresh(sid, tp, cwd=""):
    """读状态文件（没有就从 0 起）→ 增量解析 → 有新内容才落盘。hook 和看板兜底轮询共用。"""
    d = status_dir()
    try:
        st = {**blank(), **json.loads((d / f"{sid}.json").read_text(encoding="utf-8"))}
    except FileNotFoundError:  # 新会话第一次
        st = blank()
    except Exception:
        fail_log.note()
        st = blank()
    before = dict(st["offsets"])
    update(st, tp)
    if st["offsets"] != before or not (d / f"{sid}.json").exists():
        st.update(session_id=sid, transcript=tp, cwd=cwd or st.get("cwd", ""), updated=time.strftime("%Y-%m-%dT%H:%M:%S"))
        save(d, sid, st)
    return st


def kick_todo_writer(sid, tp):
    """ds 模式才后台脱钩拉起旁路写手（共用逻辑在 draft_kick）；self 模式和任何异常都直接返回。"""
    try:
        from tower_app.features.web.core import mirror_plugins as plugins
        plugins.ask("progress.kick", sid, tp, default=False, safe=True)
    except Exception:
        fail_log.note()


def hook():
    ev = json.loads(sys.stdin.read())
    refresh(ev["session_id"], ev["transcript_path"], ev.get("cwd", ""))
    kick_todo_writer(ev["session_id"], ev["transcript_path"])


def main(argv):
    try:
        if argv[:1] == ["--from-opencode"]:
            sys.modules.setdefault("board_status", sys.modules[__name__])
            from tower_app.features.sessions import ai
            ai.call("opencode", "board")
        elif argv[:1] == ["--from-pi"]:
            sys.modules.setdefault("board_status", sys.modules[__name__])
            from tower_app.features.sessions import ai
            ai.call("pi", "board")
        elif argv[:1] in (["--agy-session"], ["--from-agy"]):
            sys.modules.setdefault("board_status", sys.modules[__name__])
            from tower_app.features.sessions import ai
            ai.call("agy", "session_start" if argv[0] == "--agy-session" else "board")
        elif argv[:1] == ["--rebuild"]:
            st = update(blank(), argv[1])
            print(f"cost_usd={st['cost_usd']}  unpriced_msgs={st['unpriced_msgs']}")
            print(json.dumps(st["by_model"], ensure_ascii=False))
        else:
            sys.modules.setdefault("board_status", sys.modules[__name__])
            from tower_app.features.sessions import ai_hook
            ai_hook.run("claude", "board", "from_claude")
    except Exception as ex:
        print(f"[board_status] {ex}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    fail_log.watch()
    sys.exit(main(sys.argv[1:]))
