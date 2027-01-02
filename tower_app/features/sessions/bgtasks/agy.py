"""Antigravity：启动看工具结果的固定开头，结束看系统消息里这个任务发来的话。

定时提醒也走后台任务，归「监视」，到点自己收。「Background command is still running」只是播报，不是结束。
程序重启会发一条「全部已停」，整份清掉。
"""
import re

from tower_app.features.sessions.bgtasks import book as bk

COMMAND_TTL = 2 * 3600  # 程序被直接杀掉时不会有结束消息，跑满两小时不再当在跑
TIMER_GRACE = 60  # 定时到点后，提醒消息晚到的余量
STAMP = r"(?:(?:Created|Completed) At: [^\n]*\n)*"
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
LAUNCH = STAMP + rf"Tool is running as a background task with task id: (?P<id>{UUID}/task-\d+)\n"

RULES = (
    bk.Rule("result", re.compile(LAUNCH + rf"Task Description: Timer: {bk.DURATION}(?:, Prompt: (?P<label>[^\n]*))?"),
            "monitor", None, lambda m: (bk.seconds(m) or COMMAND_TTL) + TIMER_GRACE),
    bk.Rule("result", re.compile(LAUNCH + r"(?:Task Description: (?P<label>[^\n]*))?"), "command", None, COMMAND_TTL),
    bk.Rule("message", re.compile(r'(?P<id>\S+) Task id "[^"]+" finished\b'), None, "completed"),
    bk.Rule("message", re.compile(r'(?P<id>\S+) Task id "[^"]+" was cancell?ed\b'), None, "stopped"),
    bk.Rule("message", re.compile(r'(?P<id>\S+) Task id "[^"]+" (?:has )?(?:failed|errored|timed out)\b'), None, "failed"),
    # 其余是定时到点的提醒正文，或子代理回信；没见过的「Task id …」说法不当结束，等到期
    bk.Rule("message", re.compile(r'(?P<id>\S+) (?!Background command is still running|Task id ")'), None, "completed"),
    bk.Rule("system", re.compile(rf'The subagent .*? with id "(?P<id>{UUID})" encountered an error'), None, "failed"),
)
SUBAGENT = re.compile(STAMP + r"Created the following subagent")
CONVERSATION = re.compile(rf'"conversationId"\s*:\s*"({UUID})"')
# 一条系统消息只有一句，紧跟在外壳后面；正文后面几行是任务输出，里面的同样字样不算
MESSAGE = re.compile(r"(?:\A|<SYSTEM_MESSAGE>\n)\[Message\] (?:timestamp=\S+ )?sender=(\S+)(?: priority=\S+)? content=([^\n]*)")
ALL_STOPPED = "[Notice] All your subagents and background tasks have been stopped"
# 退出码只认工具自己写的固定头部，且任务号要和发信人一致；命令输出里的同样字样排在头部之后，不算
EXIT = re.compile(
    r'Task id "([^"]+)" finished with result:\n'
    r"(?:The tool's output was truncated[^\n]*\n\nHere is a preview[^\n]*\n)?(?:Duration: [^\n]*\n)?"
    r"Command exited with code (-?\d+)\.\n\n(?:Command output:|No output from the command\.)")
MARKS = (b"Tool is running as a background task", b"Created the following subagent", b"[Message] ")


def feed(book, row, ts):
    text, kind = row.get("content"), row.get("type")
    if not isinstance(text, str):
        return
    if row.get("source") == "MODEL" and kind == "GENERIC":
        if SUBAGENT.match(text):
            for cid in CONVERSATION.findall(text):
                bk.start(book, bk.Task(cid, "subagent", ts, COMMAND_TTL))
        else:
            bk.apply(book, RULES, "result", text, ts)
    elif row.get("source") == "SYSTEM" and kind == "SYSTEM_MESSAGE":
        m = MESSAGE.search(text)
        if not m:
            return
        sender, said = m.groups()
        out = EXIT.match(text, m.start(2))
        if out and out[1] == sender:
            code = int(out[2])
            bk.end(book, sender, "failed" if code else "completed", code=code)
        elif sender != "system":
            bk.apply(book, RULES, "message", f"{sender} {said}", ts)
        elif said.startswith(ALL_STOPPED):
            bk.clear(book)
        else:
            bk.apply(book, RULES, "system", said, ts)
