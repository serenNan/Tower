"""话题消息要送给睡着的会话：叫醒要几秒，收消息那头等不了那么久，放到后台做；没送成回话题说一声。

用法：python3 -m tower_plugins.telegram.tg_topic_wake <窗格> <任务号> <话题号>，正文走标准输入。"""
import subprocess
import sys
from pathlib import Path

from tower_app.features.sessions import session_gate, session_wake

ROOT = Path(__file__).resolve().parents[2]


def asleep(pane):
    return pane in session_wake.list_sleeping() or pane in session_wake.list_pending()


def start(pane, task_id, topic, text):
    """-> 后台起来了没有。"""
    try:
        p = subprocess.Popen([sys.executable, "-m", "tower_plugins.telegram.tg_topic_wake", pane, str(task_id), str(topic or "")],
                             cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             text=True, start_new_session=True)
        with p.stdin:
            p.stdin.write(text)
        return True
    except OSError as exc:
        session_wake.log_event("-", "topic_wake_start", f"pane={pane} task={task_id}", error=type(exc).__name__)
        return False


def main(argv=None):
    pane, task_id, topic = sys.argv[1:] if argv is None else argv
    why = session_gate.deliver(pane, sys.stdin.read())
    session_wake.log_event("-", "topic_wake", f"pane={pane} task={task_id}", error=why)
    if why:
        from tower_plugins.telegram import tg_api
        where = {"message_thread_id": int(topic)} if topic else {}
        tg_api.tg_api("sendMessage", chat_id=tg_api.tg_chat(), text=f"#{task_id} {why}" if why == session_gate.UNSURE else f"#{task_id} 会话在休眠，没送到：{why}", **where)
    return 1 if why else 0


if __name__ == "__main__":
    raise SystemExit(main())
