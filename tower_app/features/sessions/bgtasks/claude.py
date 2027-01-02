"""Claude：启动看工具结果（自带的字段优先，固定开头兜底），结束看 <task-notification> 的终态或 TaskStop 的成功结果。

正文、助手回复、读到的源码里出现同样字样都不算。后台指令没有自带期限，只等结束消息；
监视自带「expires in …」，到点自动收。监视的每条播报没有终态，不是结束。
"""
import json
import re

from tower_app.features.sessions.bgtasks import book as bk

NOTIFY = "<task-notification>"
NOTIFY_END = "</task-notification>"
AGENT_TTL = 2 * 3600  # 后台子代理：跑满两小时还没回通知就当丢了
MONITOR_TTL = 3600  # 监视的到期时间读不出来时的兜底

ID = r"(?P<id>[A-Za-z0-9_-]+)"
RULES = (
    bk.Rule("result", re.compile(r"Async agent launched successfully\..*?agentId: ?" + ID, re.S), "subagent", None, AGENT_TTL),
    bk.Rule("result", re.compile(r"Command running in background with ID: ?" + ID), "command"),
    bk.Rule("result", re.compile(rf"Monitor started \(task {ID}, expires in {bk.DURATION}"), "monitor", None,
            lambda m: bk.seconds(m) or MONITOR_TTL),
)
STOP_SAID = re.compile(r"Successfully stopped task: " + ID)
# 老记录没有自带字段、写法又对不上规则时的兜底：只认正文以它开头的，夹在输出里的是引用
LAUNCH = ("Async agent launched", "Command running in background with ID:")
LAUNCH_ID = re.compile(r"(?:ID:|id:|agentId:)\s*([A-Za-z0-9_-]{3,})")
MARKS = tuple(m.encode() for m in (
    "Async agent launched", "Command running in background with ID", "Monitor started (task",
    '"backgroundTaskId"', '"async_launched"', '"timeoutMs"', NOTIFY, '"TaskStop"', "Successfully stopped task"))

NOTIFY_ID = re.compile(r"<(task-id|tool-use-id)>(.*?)</\1>", re.S)
STATUS = re.compile(r"<status>(.*?)</status>", re.S)
EVENT = re.compile(r"<event>(.*)</event>|<event>(.*)\Z", re.S)  # 播报里可能夹着假的收尾标签，取最后一个；缺收尾就到末尾
ENDED = {"completed": "completed", "failed": "failed", "killed": "stopped", "stopped": "stopped",
         "cancelled": "stopped", "canceled": "stopped"}
# 监视到期、输出太多被停、超时只发一条播报，没有结束状态；整条播报就是这句才算，脚本输出里夹着的不算
WATCH_OVER = re.compile(r"\s*(?:\[Monitor (?:expired after|stopped)[^\n]*\]|Monitor timed out[^\n]*)\s*")


def ended(text):
    """正文里的通知 -> {任务 id: 终态}。逐条看：有终态、或监视自己的收尾播报才算；进度播报不算。

    真实通知同时带后台任务 id 和发起它的工具调用 id，两个都收。结尾标签可能缺，到下一条或末尾为止。"""
    out = {}
    for part in text.split(NOTIFY)[1:]:
        body = part.split(NOTIFY_END, 1)[0]
        event = EVENT.search(body)
        head = EVENT.sub("", body)  # 播报内容是脚本输出，里面的标签不作数
        status = STATUS.search(head)
        if status:
            state = ENDED.get(status[1].strip().lower())
        else:
            state = "stopped" if event and WATCH_OVER.fullmatch(event[1] or event[2] or "") else None
        if state:
            out.update((tid.strip(), state) for _, tid in NOTIFY_ID.findall(head))
    return out


def launch(extra, text, ts=None, tool_id=""):
    """一条工具结果 -> 它启动的 Task，没启动返回 None。

    工具自带的字段优先：后台指令给 backgroundTaskId，子代理给 agentId，监视和工作流给 taskId。
    tool_id：连任务号都没写时拿工具调用号顶上（完成通知里也带它）；不给就不顶。"""
    text = text.lstrip()
    book = bk.fresh()
    bk.apply(book, RULES, "result", text, ts)
    said = next(iter(book["open"].values()), None)
    got = extra if isinstance(extra, dict) else {}
    if got.get("backgroundTaskId"):
        return bk.Task(str(got["backgroundTaskId"]), "command", ts, None)
    if got.get("status") == "async_launched" or "timeoutMs" in got:
        tid = got.get("taskId") or got.get("agentId")
        if tid and said and said.id == str(tid):
            return said
        if tid:
            kind = "monitor" if "timeoutMs" in got else "other" if got.get("taskId") else "subagent"
            return bk.Task(str(tid), kind, ts, MONITOR_TTL if kind == "monitor" else AGENT_TTL)
    if said or not text.startswith(LAUNCH):
        return said
    found = LAUNCH_ID.search(text)
    tid = found[1] if found else tool_id
    return bk.Task(tid, "subagent" if text.startswith(LAUNCH[0]) else "command", ts, None) if tid else None


def stopped_ids(block, text):
    """TaskStop 的结果 -> 确实停掉的任务 id；报错、格式不对、话里和字段里不是同一个任务都不算。"""
    if block.get("is_error"):
        return set()
    try:
        got = json.loads(text)
    except ValueError:
        return set()
    task = got.get("task_id") if isinstance(got, dict) else None
    said = STOP_SAID.match(str(got.get("message") or "")) if task else None
    return {task} if said and said["id"] == task else set()


def notices(row):
    """一行记录 -> {任务 id: 终态}。真实通知只有三种落点：单独一条用户消息、排队行、附件；都以通知标签开头。

    助手回复、工具输出、整段历史的快照里出现的是引用。"""
    kind, msg = row.get("type"), row.get("message")
    if kind == "attachment":
        got = row.get("attachment")
        if isinstance(got, dict) and got.get("type") == "prompt_snapshot":
            return {}
        return ended(json.dumps(row, ensure_ascii=False).replace("\\n", "\n"))
    if kind == "queue-operation":
        texts = [row.get("content")]
    elif kind == "user" and isinstance(msg, dict):
        c = msg.get("content")
        texts = [b.get("text") for b in c if isinstance(b, dict) and b.get("type") == "text"] if isinstance(c, list) else [c]
    else:
        return {}
    out = {}
    for text in texts:
        if isinstance(text, str) and text.lstrip().startswith(NOTIFY):
            out.update(ended(text))
    return out


def _text(block):
    c = block.get("content")
    return c if isinstance(c, str) else "".join(
        i["text"] for i in c or [] if isinstance(i, dict) and isinstance(i.get("text"), str))


def feed(book, row, ts):
    for tid, state in notices(row).items():
        bk.end(book, tid, state)
    msg = row.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    for b in content if isinstance(content, list) else []:
        if not isinstance(b, dict):
            continue
        call = str(b.get("tool_use_id") or "")
        if b.get("type") == "tool_use" and b.get("name") == "TaskStop" and row.get("type") == "assistant":
            book["calls"][str(b.get("id"))] = "stop"
        elif b.get("type") == "tool_result" and row.get("type") == "user":
            text = _text(b)
            if book["calls"].pop(call, None):  # 停掉的不一定再来通知
                old = None if b.get("is_error") or text.startswith("{") else STOP_SAID.match(text)  # 老版只回一句话
                for tid in {old["id"]} if old else stopped_ids(b, text):
                    bk.end(book, tid, "stopped")
            elif task := launch(row.get("toolUseResult"), text, ts, call):
                bk.start(book, task)
