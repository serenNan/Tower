"""直发信封与粘贴壳解析公共件：格式只在这里定义一次，供核心对话流与插件共用。"""
import re

# 信封格式只这一份：envelope() 按它拼，parse_envelope() 按它拆，看板也只调 parse_envelope。
FROM = "来自 %s："                        # 无 pane：一行抬头 + 正文
FROM_PANE = "来自 %s（%s）："             # 有 pane：抬头带 pane 号
REPLY = '— 回复：python3 ~/Projects/Tower/bin/msg.py say %s "<正文>"'
_HEAD = re.compile(r"\A来自 (?P<name>[^\n]*?)(?:（(?P<pane>[A-Za-z0-9_.:-]+)）)?：\n(?P<rest>.*)\Z", re.S)
# Claude Code 把多行输入当粘贴，transcript 里整条消息被包成 <pasted_content id=…>…</pasted_content id=…>
# （前两个换行、后一个换行；id 每会话一个）。开头可有 [Image #N] 标记；每个壳两端 id 必须相同。
# 一条里偶有多个壳：整条全由「壳 + 空白」组成才逐个去壳，壳外有别的字就整条不动。
_PRE = re.compile(r"\A\s*(?:\[Image #\d+\]\s*)*")
_SHELL = re.compile(r'<pasted_content id="(?P<id>[^"\s>]+)">\n?(?P<body>.*?)\n?</pasted_content id="(?P=id)">\s*', re.S)
_REPLY_HEAD, _REPLY_TAIL = REPLY.split("%s")   # REPLY 只有一处占位：拆开再转义，占位处换成 pane 捕获
# 老对话里的命令没有 bin/ 这一段，照样要认得
_REPLY_LINE = re.compile(r"\A" + re.escape(_REPLY_HEAD).replace("bin/", "(?:bin/)?") + r"([A-Za-z0-9_.:-]+)" + re.escape(_REPLY_TAIL) + r"\Z")


def envelope(sender_name, text, sender_pane=""):
    """首字符是「来」：对方终端不会把它当成 / 或 ! 开头的命令。"""
    head = (FROM_PANE % (sender_name, sender_pane)) if sender_pane else (FROM % sender_name)
    body = f"{head}\n{text}"
    if sender_pane:
        body += "\n" + REPLY % sender_pane
    return body


def _unwrap(text):
    """-> (去壳后的文字, 壳的个数)；不是「整条都是壳」就原样 + 0。"""
    if not isinstance(text, str):
        return text, 0
    pre = _PRE.match(text)
    pos, bodies = pre.end(), []
    while pos < len(text):
        m = _SHELL.match(text, pos)
        if not m:
            return text, 0
        bodies.append(m.group("body"))
        pos = m.end()
    return (pre.group().lstrip() + "\n".join(bodies), len(bodies)) if bodies else (text, 0)


def unwrap_paste(text):
    """去掉 Claude Code 给整条消息套的 <pasted_content> 壳，只留里面的正文；不是整条包装就原样还给。"""
    return _unwrap(text)[0]


def parse_envelope(text):
    """信封 -> {name, pane, body}；不是信封（普通用户输入）返回 None。永不抛异常。

    抬头后面必须换行才是信封（「来自 x：这句」仍是普通用户输入）。名字里可以带「：」，靠
    「：必接换行」认出发头，名字非贪婪回溯到最后那个冒号。回复提示只对带 pane 的信封剥一行：
    正文自己末行就是「— 回复：…」时也能原样还原。
    被粘贴壳包住的信封更严：只认单壳，且带 pane 的必须有末尾回复行（envelope() 对带 pane 的必加），
    否则是用户整条粘贴了别人的直发消息，不算 agent 消息。
    """
    text, shells = _unwrap(text)          # 被包成粘贴的信封（transcript 里的真实形态）先去壳
    if shells > 1 or not isinstance(text, str) or not text.startswith("来自 "):
        return None
    head = _HEAD.match(text)
    if not head:
        return None
    body, pane = head.group("rest"), head.group("pane") or ""
    lines = body.split("\n")
    tail = _REPLY_LINE.match(lines[-1].strip()) if pane and lines else None
    if shells and pane and not tail:
        return None
    if tail:                              # 最后一行是本工具自己加的回复提示：去掉它
        body = "\n".join(lines[:-1])
    return {"name": head.group("name") or "其他会话", "pane": pane, "body": body}
