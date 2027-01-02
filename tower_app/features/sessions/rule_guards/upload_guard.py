#!/usr/bin/env python3
"""upload_guard.py — PreToolUse(Read) hook：上传目录全会话共用，AI 自己列目录翻出来的图先拦一次，多半是发给别的会话的。

放行：图的文件名在这条会话的来话里出现过，或写在它读过的任务书、报告里（列目录列出来的不算）；用户近几句话在说看图；子会话（父会话交代的）。
拦过一次后再读同一张就放行，免得认漏了用户的意思把它卡死。只管 .local/uploads 里的图，别处的图一概不看。
只用标准库；任何异常静默放行（exit 0、无输出），不影响宿主。
"""
import json
import os
import re
import sys
import time
from collections import deque
from pathlib import Path

UPLOAD = re.compile(r"/\.local/uploads/(?:[^/]+/)*([^/]+\.(?:png|jpe?g|gif|webp|heic|bmp))$", re.I)
PICTURE = r"(?:(?<![意企试力])图|截屏|照片|相片|screenshot)"
ASKS = re.compile(rf"(?:看|读|打开|找|瞧|分析|识别)[^，。！？\n]{{0,12}}{PICTURE}|(?:刚|最新|最近|上传|我传|我发)[^，。！？\n]{{0,8}}{PICTURE}"
                  rf"|[这那上下][张几些两三面]{{0,2}}截?{PICTURE}|{PICTURE}[里上中]|\buploads\b|上传目录", re.I)
ATTACHED = re.compile(r"/uploads/[^\n]{1,200}?\.(?:png|jpe?g|gif|webp|heic|bmp)\b", re.I)  # 这句话自己带了图，说的就是那张
PROGRAM = ("Stop hook feedback", "<task-notification", "<command-", "<local-command", "[Request interrupted")
FILE = re.compile(r"/[^\n：，。；、（）|\"',:]{0,300}/uploads/[^\s：，。；、（）|\"',:]*|/[^\s：，。；、（）|\"',:]*|[^\s：，。；、（）|\"',:/]*\.\w{2,5}\b")
TAIL = re.compile(r"[^\s：，。；、（）|\"',:]+$")
WORDS = re.compile(r"[\u4e00-\u9fff]|\b(?:screenshot|picture|photo|attached)\b", re.I)
SENT = "[Image: source: "
NEAR = 300
RECENT = 3  # 笼统说「看我刚传的图」时，往前看用户几句话
MARK = "这张图不是发给本会话的："
REASON = (MARK + "{name}。上传目录是所有会话共用的，列目录看到的最新一张多半发给了别的会话，别拿来猜。"
          "用户没让你看它就跳过，继续做原来的事；用户确实要你看，再读一次就能打开。")
LOG_MAX = 256 * 1024


def _said(row):
    """这一行是用户或别的会话说的话就返回文字，否则返回空串。"""
    if row.get("isCompactSummary"):  # 压缩总结是 AI 自己写的，原话都还在前面的记录里
        return ""
    if row.get("isMeta"):  # 程序补的说明不算人话；只有「这条来话带了哪张图」那行要认
        text = _text((row.get("message") or {}).get("content"))
        return text if text.startswith(SENT) else ""
    if row.get("type") == "queue-operation":
        return row.get("content") or "" if row.get("operation") == "enqueue" else ""
    if row.get("type") == "attachment":
        item = row.get("attachment") or {}
        return _text(item.get("prompt")) if item.get("type") == "queued_command" else ""
    return _text((row.get("message") or {}).get("content")) if row.get("type") == "user" else ""


def _text(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text") or "" for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def _told(text, name):
    """工具打印的字里，有没有一行在说这张图：去掉各种文件名后还剩人话，或是清单里的一条。光秃秃的文件名是列目录，不算。"""
    item = re.compile(rf"\s*(?:[-*•]|\d+[.)、])\s+[^\s]*{re.escape(name)}")
    for line in text.splitlines():
        at = line.find(name)
        if at < 0:
            continue
        end = at + len(name)
        after = line[end:end + NEAR]  # 一行可能几十万字，只看前后一小段；右边被切断的半个文件名丢掉
        near = line[max(0, at - NEAR):at] + " " + (TAIL.sub("", after) if len(line) > end + NEAR else after)
        if at < NEAR and item.match(line) or WORDS.search(FILE.sub(" ", near).replace("月", "").replace("日", "")):
            return True
    return False


def _known(row, name):
    """这一行能不能说明该看这张图：来话里点了名或附带着、读过的材料里写到它，或者已经拦过一次。"""
    item = row.get("attachment") or {}
    if name in _said(row) or item.get("type") == "queued_command" and json.dumps(name, ensure_ascii=False)[1:-1] in json.dumps(item, ensure_ascii=False):
        return True
    if row.get("type") != "user":
        return False
    result = row.get("toolUseResult")
    if isinstance(result, dict) and name in str((result.get("file") or {}).get("content") or ""):
        return True
    content = (row.get("message") or {}).get("content")
    return any(_told(_text(b.get("content")), name) for b in content or []
               if isinstance(b, dict) and b.get("type") == "tool_result") if isinstance(content, list) else False


def blocked(path, transcript):
    """-> 要拦的文件名；放行返回空串。"""
    hit = UPLOAD.search(os.path.normpath(path or ""))
    if not hit:
        return ""
    name, recent = hit.group(1), deque(maxlen=RECENT)
    keys = {json.dumps(name)[1:-1].encode(), json.dumps(name, ensure_ascii=False)[1:-1].encode()}
    with open(transcript, "rb") as f:
        for line in f:
            named = any(k in line for k in keys)
            talk = b'"tool_result"' not in line and any(k in line for k in (b'"user"', b'"queued_command"', b'"enqueue"'))
            if not named and not talk:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if named and _known(row, name):
                return ""
            said = _said(row).strip() if talk and not row.get("isMeta") else ""
            if said and said not in recent and not said.startswith(PROGRAM):  # 忙时排队的一句话会记两行，只算一句
                recent.append(said)
    return "" if any(ASKS.search(s) and not ATTACHED.search(s) for s in recent) else name


def _log(name, session):
    path = Path(os.environ.get("TOWER_UPLOAD_GUARD_LOG") or Path(__file__).resolve().parents[4] / ".local/upload-guard.log")
    if path.exists() and path.stat().st_size > LOG_MAX:
        path.replace(path.with_suffix(".log.1"))
    with path.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%F %T')} [{str(session)[:8]}] 拦下 {name}\n")


def main():
    try:
        event = json.load(sys.stdin)
        if event.get("tool_name") != "Read" or event.get("agent_id"):
            return
        name = blocked((event.get("tool_input") or {}).get("file_path"), event.get("transcript_path") or "")
        if not name:
            return
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": REASON.format(name=name),
        }}, ensure_ascii=False))
        _log(name, event.get("session_id") or "")
    except Exception:
        return


if __name__ == "__main__":
    main()
