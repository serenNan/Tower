#!/usr/bin/env python3
"""tg_bark.py — Telegram 推送不可靠时（iOS 只弹红点不弹横幅，见
references/tg-ios-push-bark.md）的备用通道：2026-09-13 起每条真正发出去的 TG
消息都额外发一条 Bark 通知（原先只在关键轮才发的闸已去掉），正文=该条 TG 消息
全文（去掉 MarkdownV2 转义符后的纯文本），只在超 APNs 载荷上限时才截断
（18:49 用户补：不再是「前 2 行、200 字」）。被 tg_topic_push.py（话题回推）、
tg_reply_guard.py（调度台 reply 放行）、tg_to_hub.py/tg_send.sh（转交回执/发
文件）调用；置顶看板 tg_board.sh 的 edit/静音消息不推。也有
`python3 tg_bark.py <title> <body>` 这个薄 CLI 入口，给 shell 脚本用。

key 找法：`BARK_KEY` 环境变量优先，否则读 `TOWER_BARK_ENV`（调用时读，不在
import 时算）或默认 `<REPO>/.local/bark.env` 里的 `BARK_KEY=` 行。没 key、或
用户在「设置 → 通知」里关了这一类（kind，见 bark_switch.KINDS），都静默返回。恒不抛异常；失败复用 tg_topic_common._log（不写 key/正文）。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..")))  # 仓库根：import tower_app.features
import json, os, re, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

from tower_plugins.notify import bark_switch
from tower_app.features.web.core import fail_log, mirror_features

REPO = Path(__file__).resolve().parents[2]
DEFAULT_BARK_ENV = REPO / ".local" / "bark.env"
SEND_TIMEOUT = 1.5  # Stop hook 总超时 10s，TG 发送占 8s，Bark 在它前面只能占 1.5s
PATIENT_TIMEOUT = 10  # 后台任务要当场知道成没成，又不赶时间，多等一会
PUSH_URL = "https://api.day.app/push"
MAX_BODY_BYTES = 3000  # APNs 载荷上限的保守估计；超了才截，末尾加「…」


def _log(task_id, err):
    try:
        log_path = Path(os.environ.get("TG_TOPIC_LOG") or REPO / ".local" / "tg-topic.log")
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} #{task_id}: {type(err).__name__}{f' {err.code}' if isinstance(err, urllib.error.HTTPError) else ''}\n")
    except Exception:
        fail_log.note()


def _urlopen(url, timeout):
    """Bark 国内直连（~0.07s），不走本机代理：代理一抖 3s 就超时（09-13 实测）。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(url, timeout=timeout)


def _load_key():
    env_key = os.environ.get("BARK_KEY")
    if env_key:
        return env_key
    path = os.environ.get("TOWER_BARK_ENV") or str(DEFAULT_BARK_ENV)
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("BARK_KEY="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        fail_log.note()
    return None


def key_for(kind):
    """这一类用户没关才给 key；关了通知插件或这一类等同没配，调用方一律不发、不算失败。"""
    if not mirror_features.enabled("notify"):
        return None
    return _load_key() if bark_switch.allowed(kind) else None


def _strip_md2_escapes(text):
    """`\\X` -> `X`：MarkdownV2 转义符还原成人读的纯文本（text 格式没有反斜杠，
    这一步是空操作）。"""
    return re.sub(r"\\(.)", r"\1", text or "")


def _truncate_bytes(text, limit=MAX_BODY_BYTES):
    """按 UTF-8 字节数截断，不切断多字节字符，超限才加「…」。"""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    cut = raw[:limit]
    while cut:
        try:
            return cut.decode("utf-8") + "…"
        except UnicodeDecodeError:
            cut = cut[:-1]
    return "…"


def _body_text(text):
    """TG 消息全文 -> Bark 正文：去转义 + 超限截断。"""
    return _truncate_bytes(_strip_md2_escapes(text))


def bark_notify(title, body, kind="tg", path="", timeout=SEND_TIMEOUT):
    """path 是点开通知要去的 Tower 页面。恒不抛异常；-> True 已发出，False 发送失败（记日志，task id 位置传 "bark"），None 没 key 或用户关了这一类，没发。
    不做正文加工——加工在 notify()/notify_task() 里，这里只管发送。
    内容放在请求正文里：拼进网址的话，中文一个字变 9 个字符，编码后过了约 4000 字符服务器就拒收（431），长消息全丢。"""
    key = key_for(kind)
    if not key:
        return
    data = {"device_key": key, "title": title, "body": body or "", "level": "timeSensitive", "group": "Tower"}
    if path:
        data["url"] = f"towermirror://open?path={urllib.parse.quote(path, safe='')}"
    try:
        req = urllib.request.Request(PUSH_URL, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                                     {"Content-Type": "application/json; charset=utf-8"})
        with _urlopen(req, timeout=timeout) as resp:
            resp.read()
        return True
    except Exception as e:
        _log("bark", e)
        return False


def notify(title, text, kind="tg", path="", timeout=SEND_TIMEOUT):
    """标题由调用方定好（话题回复用 `#id 标题`，General/私聊用「总管」），
    正文取该条 TG 消息全文（去转义 + 超限截断）。恒不抛异常，返回值同 bark_notify。"""
    try:
        return bark_notify(title, _body_text(text), kind, path, timeout)
    except Exception:
        fail_log.note()
        return False


def notify_task(task, text):
    """按任务 id/标题拼标题（`#id 标题`），正文同 notify()。恒不抛异常。"""
    notify(f"#{task.get('id')} {task.get('title', '')}", text)


def _cli_main(argv):
    """CLI：`tg_bark.py <title> <body>`，给 shell 脚本（tg_send.sh 等）调用。"""
    if len(argv) < 2:
        return
    notify(argv[0], argv[1])


if __name__ == "__main__":
    import sys
    _cli_main(sys.argv[1:])
