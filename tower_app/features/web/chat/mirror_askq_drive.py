"""mirror_askq_drive.py — 在 Claude 的提问框里替用户按键：每按一步都读屏核对（光标在哪、勾了哪几项、字进没进去）再按下一步，对不上就停手。
view() 是纯函数。按键规则（2.1.358 实测，样本见 tests/fixtures/claude_ask_*_v358.txt）：
- 单选：数字键直接选中；光标停在「自己写」那项时数字会被当成文字打进去，要先移开。
- 多选：数字键勾选、光标不动；右方向键在多题里翻到下一题，只有一题时停到 Submit 行，再按回车才提交，没有确认页。
- 自己写：方向键移到那项直接打字；回车后单选直接作答，多选停到 Submit / Next 行，再按一次回车。
- 终端输入框里有没发的字时提问框点不动（页脚 Send or clear your message to answer），ctrl+s 收起草稿后才能答。"""
import re, subprocess, time

from tower_app.features.web.chat.mirror_askq import solid

GAP, TRIES, MAX_TEXT = 0.15, 14, 1000
# 选择题页脚；2.1.357 起改小写、方向键说明挪到最前，多选题写 space to toggle；光标停在「自己写」或 Submit 行时又是另两句
FOOT = re.compile(r"(?:(?:↑/↓ to navigate|←/→ to switch) · )*(?:enter to (?:select|submit|confirm)|space to toggle)\b.*esc to cancel", re.I)
SLIM, HEAD = re.compile(r"\s*esc to cancel\s*", re.I), re.compile(r"\s*Ask(?: · |  )")  # 很窄的窗口页脚只剩这一句，别的确认框也有，要连框头一起认
PARKED = re.compile(r"\s*(Send or clear your message to answer|You can answer in a moment)\b")
TYPE = re.compile(r"^(type something|other\b|输入其他|其他)", re.I)  # 「自己写」那项还没写字时的占位文字
BLANK = re.compile(r"(type something( else)?|other|输入其他|其他)[.。…]*", re.I)  # 整项就是占位文字 = 里面没写字
RULE = re.compile(r"^\s*[─━]{6,}")
ROW = re.compile(r"^([\s│]*)([❯›]?)(\s*)(\d)\.\s+(?:\[([ ✔✓xX☒])\]\s+)?(.*?)\s*$")
GO = re.compile(r"^(\s*)([❯›]?)(\s*)(?:Submit|Next)\s*$")


class Stop(Exception):
    """停手：args = (状态码, 给用户看的说明)。"""


def claude(pane):
    """这个会话是不是支持实测过的提问框自由输入按键驱动（由接入插件声明 FREE_TEXT_ASK）。"""
    import tower_app.features.sessions.ai as ai
    return bool(ai.fact(pane, "FREE_TEXT_ASK", False))


def foot(lines):
    """提问框页脚从第几行开始；窄窗口里会折成两三行。页脚下面还有别的字说明是旧输出，返回 None。"""
    idx = [i for i, ln in enumerate(lines) if ln.strip() and not RULE.match(ln)]
    at = next((idx[-k] for k in (1, 2, 3) if len(idx) >= k and FOOT.fullmatch(" ".join(lines[i].strip() for i in idx[-k:]))), None)
    if at is None and idx and SLIM.fullmatch(lines[idx[-1]]) and any(RULE.match(a) and HEAD.match(b) for a, b in zip(lines, lines[1:])):
        return idx[-1]
    return at


def parked(lines):
    """提问框在、但键都会进下面的输入框：返回那行提示的行号，没有返回 None。"""
    return next((i for i in range(len(lines) - 1, -1, -1) if PARKED.match(lines[i])), None)


def trim(screen):
    """只留到提问框为止：点不动的时候下面还有输入框和状态栏，会搅乱选项识别。"""
    lines = (screen or "").splitlines()
    at = parked(lines)
    return screen if at is None else "\n".join(lines[:at])


def _runs(lines):
    """从下往上找 n..1 连续、编号对齐在同一列的选项行 -> 每串 [(行号, 匹配)...]（1 在前）。"""
    rows = [(i, m, m.start(4)) for i, m in ((i, ROW.match(ln)) for i, ln in enumerate(lines)) if m]
    for k in range(len(rows) - 1, -1, -1):
        run, col = [rows[k]], rows[k][2]
        for r in reversed(rows[:k]):
            if run[-1][1][4] == "1":
                break
            if r[2] == col and int(r[1][4]) == int(run[-1][1][4]) - 1:
                run.append(r)
        if run[-1][1][4] == "1":
            yield [(i, m) for i, m, _ in reversed(run)], col


def view(screen):
    """屏幕 -> {"parked"} 或 {"cur": 光标所在项号 / "go"（Submit、Next 行）, "on": 勾上的项号, "rows": {项号: 整项文字}, "q": 题目, "review"}；
    不是提问框返回 None。用户打进去的字里也可能有「1.」，靠光标和编号对齐的列来分。"""
    lines = (screen or "").splitlines()
    end = foot(lines)
    if end is None:
        at = parked(lines)
        if at is not None:
            return {"parked": PARKED.match(lines[at])[1].startswith("Send")}
        end = len(lines)
    body = lines[:end]
    go = next((GO.match(ln) for ln in reversed(body) if ln.strip() and GO.match(ln)), None)
    for run, col in _runs(body):
        cur = next((int(m[4]) for _, m in run if m[2]), None)
        if cur is None and not (go and go[2] and go.end(3) - 3 == col):
            continue
        rows = {}
        for k, (i, m) in enumerate(run):
            stop = run[k + 1][0] if k + 1 < len(run) else len(body)
            tail = [ln.strip() for ln in body[i + 1:stop] if not (m[5] and GO.match(ln)) and not RULE.match(ln)]
            rows[int(m[4])] = "\n".join([m[6], *tail]).strip()
        review = len(rows) == 2 and solid(rows[1]) == "Submitanswers" and rows[2].startswith("Cancel")
        if end == len(lines) and not (review and not any(ln.strip() and not RULE.match(ln) for ln in lines[run[-1][0] + 1:])):
            return None  # 没有页脚的只认确认页（旧版确认页没有页脚），而且下面不能再有别的字
        top = next((j + 1 for j in range(run[0][0] - 1, -1, -1) if RULE.match(body[j])), 0)
        return {"cur": "go" if cur is None else cur, "rows": rows, "review": review, "q": solid("".join(body[top:run[0][0]])),
                "on": {int(m[4]) for _, m in run if (m[5] or " ") != " "}}
    # 字太长、窗口太矮时上面几项滚出了屏幕：只剩 Submit 行还认得
    return {"cur": "go", "rows": {}, "on": set(), "q": "", "review": False} if go and go[2] and end < len(lines) else None


def shown(screen):
    """提问框还在屏幕上吗（选项滚出去了也算在）。"""
    lines = (screen or "").splitlines()
    return bool(foot(lines) is not None or parked(lines) is not None or view(screen))


def _ends(screen, text):
    """选项滚出屏幕时，退一步只核对写进去的字的末尾就在页脚上面。"""
    lines = (screen or "").splitlines()
    end = foot(lines)
    body = [ln for ln in lines[:end or 0] if ln.strip() and not GO.match(ln)]
    return bool(end is not None and solid("".join(body)).endswith(solid(text)[-20:]))


class Form:
    def __init__(self, pane_id, read):
        self.pane_id, self.read, self.sent = pane_id, read, False

    def _herdr(self, verb, *args):
        try:
            r = subprocess.run(["herdr", "pane", verb, self.pane_id, *args], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            raise Stop(502, "herdr 没响应") from None
        if r.returncode != 0:
            raise Stop(502, "发送失败")
        self.sent = True

    def keys(self, *ks):
        self._herdr("send-keys", *ks)

    def look(self):
        return view(self.read()) or {}

    def wait(self, ok, why, tries=TRIES):
        """等屏幕变成想要的样子；等不到就停手。"""
        for n in range(tries):
            v = self.look()
            if ok(v):
                return v
            time.sleep(GAP)
        raise Stop(409, why + ("：已停手，请到终端看一眼" if self.sent else "：刷新再试"))  # 冒号前是固定的话，失败日志靠它记下停在哪一步

    def ready(self):
        """让提问框能按：输入框里有没发的字就先收起（Claude 自己会留着那段字）。"""
        v = self.look()
        if v.get("parked"):
            self.keys("ctrl+s")
        return self.wait(lambda v: v.get("cur"), "终端输入框里还有没发的字，提问框点不动")

    def on_question(self, q, why):
        """屏幕上正停在 q 这道题。"""
        self.wait(lambda v: v.get("cur") and solid(q)[:24] in v["q"], why)

    def goto(self, n):
        """光标移到第 n 项。"""
        for _ in range(4):
            v = self.wait(lambda v: v.get("rows"), "提问框变了")
            last = max(v["rows"])
            at = last + 1 if v["cur"] == "go" else v["cur"]
            if at == n:
                return v
            inner = v["rows"][last].count("\n") if at >= last > n else 0  # 「自己写」里有好几行时，方向键先在行里走
            self.keys(*["Down" if at < n else "Up"] * (abs(n - at) + inner))
            try:
                return self.wait(lambda v: v.get("cur") == n, "", 6)
            except Stop:
                continue  # 光标原先停在哪一行看不出来，没到位就再走一轮
        raise Stop(409, "光标没移到位：已停手，请到终端看一眼")

    def leave(self, typing):
        """光标停在「自己写」那项时先移开，否则数字会被当成文字打进去。"""
        if typing > 1 and self.look().get("cur") == typing:
            self.goto(typing - 1)

    def wipe(self, n):
        """清掉第 n 项里原来的字。"""
        v = self.goto(n)
        for _ in range(2 * v["rows"][n].count("\n") + 3):
            if BLANK.fullmatch(self.look().get("rows", {}).get(n, "")):
                break
            self.keys("ctrl+e", "ctrl+u")
            time.sleep(GAP)
        self.wait(lambda v: BLANK.fullmatch(v.get("rows", {}).get(n, "")), "那一项里原来的字没清掉")

    def drop(self, n):
        """多选题里「自己写」那项不要：终端里先写过的字清掉、勾也取消，不然会跟着一起交上去。"""
        v = self.look()
        if n not in v.get("on", ()):
            return
        if not BLANK.fullmatch(v["rows"][n]):
            self.wipe(n)
        self.leave(n)
        if n in self.look().get("on", ()):
            self.keys(str(n))
        self.wait(lambda v: v.get("rows") and n not in v["on"], "那一项里原来的字没清掉")

    def write(self, n, text):
        """在第 n 项里写 text：原来有字先清掉，写完核对字真的进去了。"""
        self.wipe(n)
        self._herdr("send-text", "\x1b[200~" + text + "\x1b[201~")
        want = solid(text)
        self.wait(lambda v: solid(v["rows"][n]) == want if v.get("cur") == n else not v and _ends(self.read(), text), "字没写进去")


def clean(text):
    """要写进终端的字：去掉控制字符（只留换行）和被截断的半个表情，首尾空白不要。"""
    text = text.encode("utf-8", "ignore").decode()
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", " ", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def answer(form, shapes, answers, texts, answered):
    """逐题作答并提交。shapes: [{"q","multi","opts"}]；answers 每题的项号；texts 每题自己写的字（没有为空）；answered() 真 = 记录里已经答完。"""
    form.ready()
    for i, (s, nums, text) in enumerate(zip(shapes, answers, texts)):
        own = len(s["opts"]) + 1
        form.on_question(s["q"], "没翻到下一题" if i else "确认框已变")
        form.leave(own)
        if s["multi"]:
            for n in sorted((form.look().get("on", set()) - {own}) ^ set(nums)):  # 终端里已经勾过的：一样的不动，多的取消
                form.keys(str(n))
                time.sleep(GAP)
            form.wait(lambda v: v.get("on", set()) - {own} == set(nums), "勾选没对上")
            if not text:
                form.drop(own)
        if text:
            form.write(own, text)
            form.keys("Enter")
        else:
            form.keys("Right" if s["multi"] else str(nums[0]))
        if s["multi"] and (text or len(shapes) == 1):
            form.wait(lambda v: v.get("cur") == "go" or v.get("review"), "没停到提交那一行")
            if form.look().get("cur") == "go":
                form.keys("Enter")
    return finish(form, answered)


def pick(form, card, n, enter):
    """单选题、确认页点第 n 项；enter = 带预览图的题，数字只移光标，要补回车。"""
    form.ready()
    form.on_question(card["q"], "确认框已变")
    form.leave(next((o["n"] for o in card["opts"] if o.get("type")), 0))
    form.keys(str(n), *(["Enter"] if enter else []))
    return 202, "已选择"


def finish(form, answered):
    """等到真的交上去才算数：碰到确认页按 1；提问框没了、记录里也不再等回答，才报已提交。读不到屏幕不算没了。"""
    gone = pressed = 0
    for _ in range(30):
        screen = form.read()
        if (view(screen) or {}).get("review") and not pressed:
            form.keys("1")
            pressed = 1
        gone = gone + 1 if screen and not shown(screen) else 0
        if gone >= 2 and answered():
            return 202, "已提交"
        time.sleep(GAP)
    raise Stop(504, "没确认交上去，请到终端看一眼，别直接重交")
