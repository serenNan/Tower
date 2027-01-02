#!/usr/bin/env python3
"""hub_ctx_guard.py — 扫台账里 running 且有 session 的任务，够格就自动 /compact。不走
ctx.find_transcript()（找不到会 sys.exit）——自己拼 transcript 路径，cwd 用任务 repo 字段。
不靠 herdr agent_status 判时机（分不清「组长自己在跑」和「等 subagent」）——改读 pane 尾部
文本：占比 ≥ SOFT_PCT 且含等待字样(WAIT_MARKERS 全命中)，或占比 ≥ HARD_PCT 且无等待字样
(真空闲)，两档都受 COOLDOWN_MIN 分钟冷却。用法: python3 hub_ctx_guard.py [--dry-run]
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import json, os, re, subprocess, sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
# 与 tower_app/ctx.py 的 DEFAULT_WINDOW 同值（tests/test_hub_ctx_guard.py 钉住）；guard 自带一份，不 import tower_app
DEFAULT_WINDOW = 1_000_000

SOFT_PCT, HARD_PCT, COOLDOWN_MIN, READ_LINES = 30, 35, 20, 40
WAIT_MARKERS = ["Waiting for", "background agent"]  # 全命中才算「在等 subagent」；文案变了改这里

def last_usage_and_model(path, chunk=512 << 10):
    """读尾部一块，找最后一条主线 assistant 消息，返回 (usage, model)。找不到就 (None, "")。"""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(max(0, size - chunk))
        lines = f.read().decode("utf-8", "ignore").split("\n")
    for ln in reversed(lines[1:] if size > chunk else lines):  # 掐头:可能是半行
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        msg = d.get("message") or {}
        u = msg.get("usage")
        if u and d.get("type") == "assistant" and not d.get("isSidechain"):
            return u, str(msg.get("model") or "")
    return None, ""

def pct_used(repo, session):
    """窗口按模型猜(sonnet/haiku 200k,其余 1M)。拿不到/异常一律 None，调用方按跳过处理。"""
    try:
        base = os.environ.get("CLAUDE_PROJECTS_DIR") or os.path.expanduser("~/.claude/projects")
        path = os.path.join(base, re.sub(r"[^A-Za-z0-9]", "-", repo or ""), session + ".jsonl")
        usage, model = last_usage_and_model(path)
        if not usage:
            return None
        used = sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        window = 200_000 if any(x in model.lower() for x in ("sonnet", "haiku")) else DEFAULT_WINDOW
        return round(used / window * 100) if window > 0 else None
    except Exception:
        return None

def run_herdr(args):
    """跑一条 herdr 子命令，成功给 stdout，失败/异常一律 None。"""
    try:
        r = subprocess.run(["herdr"] + args, capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None

def compact(target, dry_run):
    """herdr agent prompt 已自带提交，不用再补 Enter(核实见回报)。"""
    return True if dry_run else run_herdr(["agent", "prompt", target, "/compact"]) is not None

def process(t, state, dry_run, now):
    tid, title = t.get("id"), t.get("title", "")
    pct = pct_used(t.get("repo"), t.get("session"))
    if pct is None:
        return f"#{tid} 跳过(无 usage)"
    agent = t.get("agent")  # 只认调度台派活登记的 herdr label,用户手开的 pane 没这字段
    if not agent or t.get("guard", True) is False:  # guard 手动豁免;缺字段视为允许,别当 false
        return f"#{tid} {pct}% 跳过({'非派出会话' if not agent else 'guard=false'})"
    args = ["agent", "read", agent, "--source", "recent", "--lines", str(READ_LINES)]
    text = "" if dry_run else run_herdr(args)  # dry-run 不读 pane,假设"无等待"只按 HARD 档预览
    if text is None:
        return f"#{tid} {pct}% 跳过(读不到 pane)"
    waiting = all(m in text for m in WAIT_MARKERS)
    if not ((pct >= SOFT_PCT and waiting) or (pct >= HARD_PCT and not waiting)):
        return f"#{tid} {pct}% 跳过(未够格,{'等中' if waiting else '无等待'})"
    last = state.get(t.get("session"))
    if last and (now - datetime.fromisoformat(last)).total_seconds() < COOLDOWN_MIN * 60:
        return f"#{tid} {pct}% 跳过(冷却中)"
    if not compact(agent, dry_run):
        return f"#{tid} {pct}% 压缩失败"
    if not dry_run:
        state[t.get("session")] = now.isoformat()
        log = Path(os.environ.get("TG_BOARD_LOG") or REPO / ".local" / "tg-board.log")  # 运行时读,别在 import 时钉死
        log.parent.mkdir(parents=True, exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"[{now.strftime('%H:%M')}] ctx-guard: #{tid} {title} {pct}% → /compact\n")
    return f"#{tid} {pct}% → /compact{'(dry-run)' if dry_run else ''}"

def main(argv):
    from tower_app.features.web.core import mirror_features
    if not mirror_features.enabled("hub"):
        return 0
    dry_run = "--dry-run" in argv
    path = Path(os.environ.get("TOWER_TASKS_FILE") or REPO / ".local" / "tasks.json")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"读取台账失败: {path} — {e}", file=sys.stderr)
        return 2
    tasks = [t for t in data.get("tasks", []) if t.get("state") == "running" and t.get("session")]
    sp = Path(os.environ.get("CTX_GUARD_STATE") or REPO / ".local" / "ctx-guard.json")
    try:
        state = json.loads(sp.read_text(encoding="utf-8"))
    except Exception:
        state = {}
    now = datetime.now()
    results = []
    for t in tasks:
        try:
            results.append(process(t, state, dry_run, now))
        except Exception as e:
            results.append(f"#{t.get('id')} 出错: {e}")
    if not dry_run:
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"ctx-guard: 扫 {len(tasks)} 条, 压 {sum('→ /compact' in r for r in results)} 条")
    for r in results:
        print(f"  {r}")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
