#!/usr/bin/env python3
"""tg_reply_guard.py — PreToolUse hook：拦 mcp__plugin_telegram_telegram__reply 违规调用。

按顺序检查：**渠道判据**——本轮不是 TG 入站（transcript 里本轮范围内没有 `[TG #`
话题前缀，也没有插件注入的 `<channel source="telegram"` 标签，判据见 `tg_turn.py`）
→deny，2026-09-14 用户定「从哪个渠道进来就只在那个渠道回」，纯脚本硬拦，不靠模型
自觉、不额外消耗 token（这一步不读取/不回显消息正文，只查 transcript 里有没有标记）；
其余检查只在这一步放行后才跑：files 非空→deny(改用 tg_send.sh)；markdownv2 未转义
保留字→deny(复用 tg_lint 的转义规则，不跑它其它规则——行数/CTA 等要看消息类型，hook
判断不了)；首行 `#id 标题` 与台账原标题不符→deny；否则若消息里还没有上下文占比就自动
追加一行(读不到就不追加)。

**已知覆盖缺口**（受"不碰 settings.json"地界限制，没有动，见 handoff 文档评估）：这条
hook 目前只在 `mcp__plugin_telegram_telegram__reply` 上触发（settings.json 里的
matcher 只绑了这一个工具名），`edit_message`/`react`/`tg_send.sh`(Bash 直调 curl) 这些
路径不会经过这里，渠道判据管不到。函数本身（`_channel_is_tg`）不认工具名、只认
transcript，matcher 若日后放宽到覆盖这几个路径可以直接生效，不用再改代码。

放行时（deny 不算）额外推一条 Bark（2026-09-13 用户定：TG 每条都推，兜底 iOS 不弹通知
的 bug，见 tg-ios-push-bark.md）：标题话题回复用 `#id 标题`，General/私聊用「总管」，
正文是这条消息全文。Bark 走 tg_bark.notify，恒不抛异常，失败绝不影响放行结果。

fail-open：任何异常/解析失败/子进程超时一律静默放行(exit 0 无输出)，绝不能因 hook bug
让消息发不出去。stdin 是 PreToolUse hook JSON(tool_input/transcript_path)。
deny/allow 都走 exit 0 + JSON permissionDecision(不需要 exit 2 才生效，
见 https://code.claude.com/docs/en/hooks 的 Decision control：exit code 0 + 合法 JSON，
每个事件支持的字段——含 permissionDecision/updatedInput——照单全收)。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
from tower_app.features.web.core import fail_log
import tower_app.features.coordination.ledger.task_id as ids
from tower_app import local_config
import glob, json, os, re, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPTS = REPO / "skills" / "central-hub" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import tower_plugins.telegram.tg_turn as tg_turn  # noqa: E402  本轮范围/TG 入站判据，跟 tg_topic_push.py 共用
from hub_awaiting import md2 as _md2  # noqa: E402  行内转义，同 tower_app/status.py 的 md2()
TIMEOUT = 5
CTX_TIMEOUT = 2
NON_TG_DENY_REASON = "本轮不是 TG 入站，只在终端回"


def _target_group():
    """话题群号；未配置返回空串，群相关检查整项跳过（hook 不因未配置拦会话）。"""
    return local_config.get("TOWER_TG_CHAT")


def _is_target_chat(tool_input):
    """chat_id 是已配置的话题群才算；未配置（空串）时恒为 False，别让空 chat_id 误命中。"""
    group = _target_group()
    return bool(group) and str(tool_input.get("chat_id") or "") == group


def _channel_is_tg(transcript_path):
    """薄封装，方便测试直接 mock 掉（渠道判据本身的解析逻辑在 tg_turn.py 单测）。"""
    return tg_turn.current_turn_is_tg(transcript_path)


def _deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": reason}}, ensure_ascii=False))


def _allow_with_input(tool_input):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "allow",
        "updatedInput": tool_input}}, ensure_ascii=False))


def _check_escape(text):
    """复用 tg_lint 的转义规则：只跑 unescaped_reserved，别的规则要看消息类型不跑。"""
    sys.path.insert(0, str(SCRIPTS))
    import tg_lint  # noqa: E402
    hits = tg_lint.unescaped_reserved(tg_lint.visible_lines(text))
    if not hits:
        return None
    ln_no, ch = hits[0]
    return f"escape — 可见区未转义保留字 {ch}（第{ln_no}行，共{len(hits)}处）"


def _normalize(s):
    return re.sub(r"\\(.)", r"\1", s or "").strip()


def _lookup_task(tid):
    """只读查台账：调 tasks.py get（读操作，同号优先未关闭走 _find），不调 sync/写入。
    查不到/子进程异常一律返回 None，调用方按「放行」处理。"""
    try:
        r = subprocess.run(["python3", "-m", "tower_app.tasks", "get", str(tid)],
                            cwd=str(REPO), capture_output=True, text=True, timeout=TIMEOUT)
        return json.loads(r.stdout) if r.returncode == 0 else None
    except Exception:
        fail_log.note()
        return None


def _check_title(text):
    """首行 `#id 标题` 须与台账原标题一致(允许后面带「原 #旧号」等后缀)；
    没编号/台账查不到都放行。"""
    head = text.split("\n", 1)[0].strip().strip("*")
    m = re.match(r"^\\?#([0-9]+|[A-Z]+)\s+(.+)", head)
    if not m:
        return None
    task = _lookup_task(ids.normalize(m.group(1)))
    if task is None:
        return None
    rest, title = _normalize(m.group(2)), _normalize(task.get("title", ""))
    if title and not rest.startswith(title):
        return f"首行标题须是台账原标题：#{m.group(1)} {task.get('title', '')}"
    return None


def _ctx_line(transcript_path, cwd=None, drop_effort=False):
    """跑一次 `ctx.py --status`，取输出最后一行(形如
    `🤖 Opus 5  🧠 medium  📁 Tower  ⚡ 13%  📅 82%`)；拿不到/超时/空串都返回 None。
    不传 --pid：让 ctx.py 按自己的默认逻辑(从它自己的 os.getppid() 起沿进程树找 claude
    祖先)找 effort——这个默认起点已经是本脚本(调用方)的 pid，与 tg_topic_common.py 的
    _ctx_line 用法一致，不用我们自己再算一遍。
    drop_effort=True 时把 🧠 段砍掉：effort 只能查到"调用方"(调度台自己)的进程树，
    话题任务场景 transcript 换成了任务会话的，但 effort 仍是调度台的，冒充会显示错，
    不如不显示。"""
    if not transcript_path:
        return None
    cmd = ["python3", str(REPO / "bin/ctx.py"), "--status", "--file", transcript_path]
    if cwd:
        cmd += ["--cwd", cwd]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=CTX_TIMEOUT)
        line = r.stdout.strip().splitlines()[-1] if r.returncode == 0 and r.stdout.strip() else ""
    except Exception:
        fail_log.note()
        return None
    if not line:
        return None
    return re.sub(r"  🧠 \S+", "", line) if drop_effort else line


def _has_ctx_tail(text):
    """已含占比尾巴：新格式(以 🤖 开头的一行，前面可能带 🔴 低余量红点)或旧格式
    (含"上下文已用")都算，避免重复追加。"""
    return "上下文已用" in text or bool(re.search(r"(?m)^\s*(🔴\s*)?🤖\s", text))


def _list_tasks():
    """只读查台账：调 tasks.py list。异常/非0返回码一律返回 []，调用方按「查不到」处理。"""
    try:
        r = subprocess.run(["python3", "-m", "tower_app.tasks", "list"],
                            cwd=str(REPO), capture_output=True, text=True, timeout=TIMEOUT)
        return json.loads(r.stdout) if r.returncode == 0 else []
    except Exception:
        fail_log.note()
        return []


def _task_by_topic(topic):
    """按话题 thread id 找未关闭任务；没有/关了/字段非法都当没找到。"""
    for t in _list_tasks():
        if t.get("state") == "closed":
            continue
        try:
            if int(t.get("topic")) == topic:
                return t
        except (TypeError, ValueError):
            continue
    return None


def _transcript_by_session(session):
    """session_id 全局唯一，跨项目按文件名 glob，不猜项目目录。"""
    matches = glob.glob(os.path.expanduser(f"~/.claude/projects/*/{session}.jsonl"))
    return matches[0] if matches else None


def _resolve_ctx_line(tool_input, dispatcher_transcript_path, dispatcher_cwd):
    """reply 发到配置群里某任务的话题(topic)时，拼该任务会话自己的占比：cwd 用台账
    repo 字段(没有就不传，ctx.py 自己退 os.getcwd())，effort 段丢掉(见 _ctx_line
    的 drop_effort 注释)。查不到任务/session/transcript 一律返回 None(不拼)，绝不
    退回拼调度台的。其余情况(非配置群、reply_to 不是任何任务话题)照旧拼调度台自己
    的一行，cwd 用 hook 入参 cwd。"""
    reply_to = tool_input.get("reply_to")
    if _is_target_chat(tool_input) and reply_to not in (None, ""):
        try:
            reply_to = int(reply_to)
        except (TypeError, ValueError):
            return _ctx_line(dispatcher_transcript_path, dispatcher_cwd)
        task = _task_by_topic(reply_to)
        if task is not None:
            session = task.get("session")
            if not session:
                return None
            path = _transcript_by_session(session)
            return _ctx_line(path, task.get("repo"), drop_effort=True) if path else None
    return _ctx_line(dispatcher_transcript_path, dispatcher_cwd)


def _reply_task(tool_input):
    """chat_id 是配置群且 reply_to(=topic id)命中未关任务时返回该任务；不是配置群/
    没 reply_to/int 解析失败/查不到都返回 None。只给 Bark 标题用，跟 _resolve_ctx_line
    的 fallback 语义不同(那边 task 查不到还要退调度台占比)，不共用同一个函数。"""
    reply_to = tool_input.get("reply_to")
    if not _is_target_chat(tool_input) or reply_to in (None, ""):
        return None
    try:
        reply_to = int(reply_to)
    except (TypeError, ValueError):
        return None
    return _task_by_topic(reply_to)


def _bark_title(tool_input):
    task = _reply_task(tool_input)
    return f"#{task.get('id')} {task.get('title', '')}" if task else "总管"


def _notify_bark(tool_input, text):
    """放行时推 Bark；懒加载 tg_bark(同目录)，整段吞异常，绝不影响 hook 放行结果。"""
    try:
        sys.path.insert(0, str(SCRIPTS))
        import tg_bark  # noqa: E402
        tg_bark.notify(_bark_title(tool_input), text)
    except Exception:
        fail_log.note()


def _append_ctx(text, fmt, tool_input, dispatcher_transcript_path, dispatcher_cwd):
    """已含占比尾巴(新旧格式都算，见 _has_ctx_tail)就不重复追加；markdownv2 按保留字
    转义这一行，text 格式原样拼。"""
    if _has_ctx_tail(text):
        return text
    line = _resolve_ctx_line(tool_input, dispatcher_transcript_path, dispatcher_cwd)
    if not line:
        return text
    if fmt == "markdownv2":
        line = _md2(line)
    return text + "\n\n" + line


def main():
    try:
        data = json.load(sys.stdin)
        if not _channel_is_tg(data.get("transcript_path")):
            _deny(NON_TG_DENY_REASON)
            return
        tool_input = dict(data.get("tool_input") or {})
        if tool_input.get("files"):
            _deny("插件 files 走代理必超时，改用 skills/central-hub/scripts/tg_send.sh"
                  "（curl 直调 Bot API）发文件")
            return
        text = tool_input.get("text") or ""
        fmt = tool_input.get("format") or "text"
        if fmt == "markdownv2":
            reason = _check_escape(text)
            if reason:
                _deny(reason)
                return
        reason = _check_title(text)
        if reason:
            _deny(reason)
            return
        _notify_bark(tool_input, text)
        new_text = _append_ctx(text, fmt, tool_input, data.get("transcript_path"), data.get("cwd"))
        if new_text != text:
            tool_input["text"] = new_text
            _allow_with_input(tool_input)
    except Exception:
        pass


if __name__ == "__main__":
    fail_log.watch()
    main()
