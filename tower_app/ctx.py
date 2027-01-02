#!/usr/bin/env python3
"""ctx.py — 当前会话还剩多少上下文,吐一行拼进 Telegram 消息末尾的斜体提示。

占用 = transcript 最后一条主线 assistant 消息 usage 的 input+cache_creation+cache_read。
周额度取 claude-hud 插件写的 usage 缓存（它每 5 分钟打一次 Anthropic usage API）,
拿不到就只吐上下文那半句,不阻断。
（Claude Code 的 context_window.used_percentage 只喂给 statusline 的 stdin,脚本拿不到,
只能自己算;比状态栏低几个点是因为状态栏还预留了 autocompact 缓冲。）

    python3 ctx.py [--session <uuid> | --file <a.jsonl>] [--window 200000]
不给参数就取 cwd 对应的 ~/.claude/projects 目录下最近改动的那个 jsonl。
"""
import argparse, json, os, re, subprocess, sys

from tower_app.features.web.core import fail_log
from tower_app.features.sessions import claude_models, ctx_codex

DEFAULT_WINDOW = 1_000_000   # fable / opus-5[1m] 都是 1M。实测调度台占用 116k≈12%,
                             # 与 herdr 状态栏的 13%(多算了 autocompact 缓冲)对得上
WARN_LEFT = 15               # 剩这么少就别再弱化显示了,前面加个红点
USAGE_CACHE = "~/.claude/plugins/claude-hud/.usage-cache.json"   # claude-hud 的额度缓存
SETTINGS_PATH = "~/.claude/settings.json"
EFFORT_RE = re.compile(r"--effort[= ]+(\S+)")
PS_HOPS = 6   # 沿 ppid 往上找 claude 可执行,最多走这么多层


def _cache_path():
    """调用时才读环境变量:模块只 import 一次,钉死了测试没法指到临时目录。"""
    return os.path.expanduser(os.environ.get("TOWER_USAGE_CACHE") or USAGE_CACHE)


def _settings_path():
    return os.path.expanduser(os.environ.get("TOWER_CLAUDE_SETTINGS") or SETTINGS_PATH)


def quota_used():
    """本周额度已用百分之几;缓存缺失/损坏/没这字段一律返回 None,调用方自己降级。"""
    try:
        with open(_cache_path(), encoding="utf-8") as f:
            blob = json.load(f)
    except (OSError, ValueError):
        return None
    for key in ("data", "lastGoodData"):      # 本次取不到就退到上次成功的
        used = (blob.get(key) or {}).get("sevenDay")
        if used is not None:
            return min(100, max(0, round(used)))
    return None


def find_transcript(session=None, cwd=None):
    d = os.path.join(os.path.expanduser("~/.claude/projects"),
                     re.sub(r"[^A-Za-z0-9]", "-", cwd or os.getcwd()))
    if session:
        return os.path.join(d, session + ".jsonl")
    files = [os.path.join(d, f) for f in os.listdir(d)
             if f.endswith(".jsonl")] if os.path.isdir(d) else []
    if not files:
        sys.exit(f"没找到 transcript: {d}")
    return max(files, key=os.path.getmtime)


def _last_assistant_message(path, budget=8 << 20):
    """从文件尾往前找最后一条主线 assistant 消息的 message 字典,跳过 subagent。
    last_usage 和模型名提取共用这一份倒读逻辑,别重复写。"""
    size = os.path.getsize(path)
    chunk = min(size, 256 << 10)
    while True:
        with open(path, "rb") as f:
            f.seek(size - chunk)
            lines = f.read().decode("utf-8", "ignore").split("\n")
        for ln in reversed(lines if chunk >= size else lines[1:]):  # 掐头:可能是半行
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            m = d.get("message") or {}
            if m.get("usage") and d.get("type") == "assistant" and not d.get("isSidechain"):
                return m
        if chunk >= size or chunk >= budget:
            return None
        chunk = min(size, chunk * 4)


def last_usage(path, budget=8 << 20):
    """从文件尾往前找最后一条主线 assistant 消息的 usage,跳过 subagent。"""
    m = _last_assistant_message(path, budget)
    return m.get("usage") if m else None


def _last_model(path):
    """同一条 assistant 消息的 message.model;找不到 transcript/记录返回 None。"""
    if not path:
        return None
    try:
        m = _last_assistant_message(path)
    except OSError:
        return None
    return (m or {}).get("model") or None


def _model_display(model):
    """claude-opus-5-6[1m] 之类按编号规则翻成 Opus 5.6;认不出原样返回(去掉后缀)。"""
    if not model:
        return None
    base = re.sub(r"\[[^\]]*\]$", "", model).strip()
    return claude_models.name(base) or base or None


def _find_claude_args(pid, max_hops=PS_HOPS):
    """沿 ppid 往上找第一个 argv0 basename 是 claude 的祖先进程,返回其完整命令行;
    找不到/ps 失败返回 None。"""
    cur = pid
    for _ in range(max_hops):
        if not cur or cur <= 1:
            return None
        try:
            out = subprocess.run(["ps", "-o", "ppid=,args=", "-p", str(cur)],
                                  capture_output=True, text=True, timeout=2).stdout.strip()
        except Exception:
            fail_log.note()
            return None
        if not out:
            return None
        parts = out.split(None, 1)
        if len(parts) < 2:
            return None
        ppid_str, args = parts
        argv0 = args.split()[0] if args.split() else ""
        if os.path.basename(argv0) == "claude":
            return args
        try:
            cur = int(ppid_str)
        except ValueError:
            return None
    return None


def _settings_effort():
    try:
        with open(_settings_path(), encoding="utf-8") as f:
            return (json.load(f) or {}).get("effortLevel") or None
    except (OSError, ValueError):
        return None


def _effort(pid):
    """进程树里的 claude 祖先命令行带 --effort 就取它,否则退 settings.json 顶层
    effortLevel,再没有就 None(调用方省掉这一段)。"""
    args = _find_claude_args(pid)
    if args:
        m = EFFORT_RE.search(args)
        if m:
            return m.group(1)
    return _settings_effort()


def _folder(cwd):
    if not cwd:
        return None
    return os.path.basename(cwd.rstrip("/")) or None


def status_line(transcript_path, cwd, pid=None, sid=None):
    """`🤖 模型  🧠 effort  📁 文件夹  ⚡ 上下文%  📅 周额度%` 一行纯文本,低余量红点在行首;
    任一段取不到就省掉,全没有返回空串,不抛异常。
    分派顺序:Codex rollout(看 transcript) > 给了 sid 就是 OpenCode(查 SQLite,不看 transcript)
    > 其余按 Claude transcript。"""
    if transcript_path and ctx_codex.is_rollout(transcript_path):
        return ctx_codex.codex_status(transcript_path, cwd)
    if sid:
        from tower_app.features.sessions import ai
        return ai.call("opencode", "line", sid, cwd, WARN_LEFT, default="")
    try:
        effort = _effort(pid if pid is not None else os.getppid())
        segs = [("🤖", _model_display(_last_model(transcript_path))),
                ("🧠", effort), ("📁", _folder(cwd))]
        usage = last_usage(transcript_path) if transcript_path else None
        low = False
        if usage:
            pct, quota, low = _pcts(usage)
            segs += [("⚡", f"{pct}%"), ("📅", None if quota is None else f"{quota}%")]
        body = "  ".join(f"{icon} {v}" for icon, v in segs if v)
        return ("🔴 " if low and body else "") + body
    except Exception:
        fail_log.note()
        return ""


def _pcts(usage, window=DEFAULT_WINDOW):
    """(上下文已用%, 周额度已用% 或 None, 是否低余量)。"""
    used = sum(int(usage.get(k) or 0) for k in
               ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    pct = min(100, round(used / window * 100)) if window > 0 else 100
    quota = quota_used()
    low = 100 - pct <= WARN_LEFT or (quota is not None and 100 - quota <= WARN_LEFT)
    return pct, quota, low


def line(usage, window=DEFAULT_WINDOW):
    """一行 MarkdownV2:斜体弱化不抢正文;数字里没有保留字符,无需转义。"""
    pct, quota, low = _pcts(usage, window)
    tail = "" if quota is None else f" · 周额度已用 {quota}%"
    return ("🔴 " if low else "") + f"_上下文已用 {pct}%{tail}_"


def main():
    p = argparse.ArgumentParser(description="上下文已用百分比,拼在 Telegram 消息末尾")
    p.add_argument("--session"); p.add_argument("--file")
    p.add_argument("--sid", help="OpenCode 真实 session id（ses_…），给了就直接查 SQLite")
    p.add_argument("--window", type=int, default=DEFAULT_WINDOW)
    p.add_argument("--status", action="store_true", help="改吐「模型 · effort · 文件夹」一行")
    p.add_argument("--cwd", help="--status 用:定位 transcript(未给 --file 时)+ 文件夹名")
    p.add_argument("--pid", type=int, help="--status 用:查 effort 的进程树起点,默认本进程父进程")
    a = p.parse_args()

    if a.status and a.sid:
        print(status_line(None, a.cwd or os.getcwd(), sid=a.sid))
        return

    if a.status:
        transcript = a.file
        if not transcript:
            try:
                transcript = find_transcript(a.session, a.cwd)
            except SystemExit:
                transcript = None
        print(status_line(transcript, a.cwd or os.getcwd(), pid=a.pid))
        return

    usage = last_usage(a.file or find_transcript(a.session))
    if not usage:
        sys.exit("transcript 里没找到 usage")
    print(line(usage, a.window))


if __name__ == "__main__":
    main()
