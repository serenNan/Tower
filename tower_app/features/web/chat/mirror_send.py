"""镜像发送终端入口：与撤销按 pane 互斥，明确空输入框后才提交，提交后用输入框清空来确认。"""
import json
import re
import subprocess
import sys
import time

import tower_app.features.web.chat.mirror_askq_drive as askq_drive
import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_draft as mirror_draft
import tower_app.features.sessions.herdr_cli as pb

BOXES = {}
ENTERS = 3  # 回车被吞时最多补几次
RESIDUE = ("[Pasted text", "[Pasted Content")  # Claude 折行标记 / Codex 长文折叠标记
FOLDED_LINES = re.compile(r"^\[Pasted text #\d+ \+(\d+) lines?\]$")  # Claude 多行粘贴折叠标记（+1 line / +N lines）
ATTACH = re.compile(r"\[(?:手机发来|附) \d+ 个文件\]|/\.local/uploads/")  # 页面把附件路径拼进正文：终端要慢慢把图片路径转成 [Image #N]
ATTACH_POLLS, ATTACH_WAIT = 40, 15.0  # 等占位出现/回显的最多轮数与秒数
SCRUB_MAX = 40  # 发前清旧草稿的安全上限：多行草稿一轮清末行，按实际行数给轮次，超过上限一个清键都不发


class _IdentityUnconfirmed(Exception):
    pass


class _Terminal:
    def __init__(self, pane_id, still_current):
        self.pane_id = pane_id
        self.still_current = still_current
        self.prompt_accepted = False

    def check_identity(self):
        if self.still_current is None:
            return
        try:
            current = self.still_current()
        except Exception as exc:
            raise _IdentityUnconfirmed from exc
        if not current:
            raise _IdentityUnconfirmed

    def prompt(self, text):
        self.check_identity()
        result = _send(self.pane_id, text)
        self.prompt_accepted = result[0] == 202
        return result

    def key(self, key):
        self.check_identity()
        try:
            subprocess.run(["herdr", "pane", "send-keys", self.pane_id, key],
                           capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return False
        return True


def send(pane, text, *, still_current=None):
    if why := ai.no_send(pane):
        return 403, why
    from tower_app.features.sessions import session_gate
    from tower_app.features.web.core import mirror_plugins
    pid = (pane or {}).get("id")
    if pid:
        ok, why, _ = session_gate.ensure_awake(pid)
        if not ok:
            return 502, why
        pane = dict(pane, sleeping=False)
    terminal = _Terminal(pane["id"], still_current)
    try:
        res = _send_to_pane(pane, text, terminal)
        if res and res[0] in (200, 202) and pid:
            mirror_plugins.ask("session.activity_touch", pid, safe=True)
        return res
    except _IdentityUnconfirmed:
        if terminal.prompt_accepted:
            return 504, "结果未确认：无法核实会话身份，已停止按键，请到 Mac 上核对，勿直接重发"
        return 409, "无法核实会话身份，未投递"


def _send_to_pane(pane, text, terminal):
    send_key = terminal.key
    pane_id = pane["id"]
    parser = BOXES.get(pane.get("agent")) or ai.fact(pane, "input_text")
    disabled = ai.fact(pane, "composer_disabled")
    from tower_app.features.web.chat import mirror_queue_take  # 它也要用本模块，放这里免得互相等
    with mirror_draft.pane_lock(pane_id):
        if why := mirror_queue_take.stuck(pane):
            return 409, why
        box = None
        if parser:
            box, screen = _box_screen(pane_id, parser, disabled)
            if disabled and box is None and disabled(screen):
                return 409, '终端输入框不可用，请先退出回退浏览；未发送'
            if pane.get("status") == "等确认" or _prompting(screen):
                return 409, "会话在等确认，请先处理确认框再发送"
            # 认不出输入框多半是界面瞬时状态或新版式：只有终端可能真留着我们的字时才拦，否则照常发。
            if box is None and (mirror_draft.recent_undo(pane_id) or mirror_draft.typed(pane_id, pane)):
                return 409, "读不到终端输入框，暂未发送，请重试或到 Mac 上处理"
            if box:
                # 发送绝对优先：读得出输入框、又不在确认框/选单里，就把这坨字清掉再发新文。
                # 清完读回为空才继续；读回还有字或读不回 -> 409 停手（绝不补回车、绝不在旧字上叠新字）。
                if not _scrub_box(pane_id, parser, send_key):
                    print(f"[send] 拒发 {pane_id} 输入框里的旧稿没清掉（原文不落盘）", file=sys.stderr)
                    return 409, "终端可能剩部分旧稿，请勿按回车，直接在 Tower 重试"
                box = ""  # 已清空：发后按「输入框空了才算提交」校验
        # 发前读不出输入框（忙时重绘的瞬间）也要确认：确认只认「与本条全等」，认不出的内容一概不碰
        attached = box in ("", None) and ai.fact(pane, "WAIT_ATTACH", False) and ATTACH.search(text)
        base = _echoes(pb._herdr("pane", "read", pane_id, "--source", "visible", "--ansi"), text) if attached else 0
        result = terminal.prompt(text)
        if result[0] == 202:
            mirror_draft.mark_sent(pane_id, text)
        if result[0] == 202 and attached:  # 图片还在处理时回车会被吞、输入框暂时是空的：空框不算提交，要等到占位出现或回显
            return _confirm_attached(pane_id, text, parser, base, send_key) or result
        if result[0] == 202 and box == "":  # 发前确认过输入框是空的，发后才分得清留在里面的是不是这条
            state, left, busy = _confirm_submitted(pane_id, text, parser, send_key, ai.fact(pane, "busy", mirror_draft.busy))
            if state == "ours" and ai.can(pane, "receipt") and busy:
                print(f"[send] {pane_id} 会话在跑，输入框里仍是这条：按已排队处理，不清不报未发送", file=sys.stderr)
                return result  # 忙时输入进队列，终端 UI 消化回车拖后；清输入框反而可能冲掉已排队的字
            if state == "ours" and ai.fact(pane, "CLEAR_UNSENT", False):
                return _unsent(pane_id, text, left, send_key)  # 补回车也没提交：不能报已发送，还要把终端残留清掉
            # 没有网页回执卡兜底的工具：清不干净就不能报已发送，只能如实说未确认。
            if not ai.fact(pane, "CLEAR_UNSENT", False) and state != "cleared":
                return 504, {"ours": "结果未确认：文字仍在终端输入框；请到 Mac 上确认，勿直接重发",
                             "folded": "结果未确认：输入框是折叠草稿，分不清是不是这条；请到 Mac 上确认，勿直接重发"
                             }.get(state, "结果未确认：读不到终端输入框；请到 Mac 上确认，勿直接重发")
        return result


def _busy(pane_id):
    return mirror_draft.busy(pb._herdr("pane", "read", pane_id, "--source", "visible", "--ansi"))


def _clear_box(pane_id, mine, send_key):
    """清终端输入框（先移行尾再清行，逐轮读屏确认）；mine(内容) 为假就停手，清不干净就放弃，不硬来。"""
    for _ in range(3):
        for k in ("ctrl+e", "ctrl+u"):
            if not send_key(k):
                return False
        time.sleep(0.2)
        left = _box(pane_id, mirror_draft.input_text)
        if left == "":
            return True
        if left is None or not mine(left):
            return False  # 读不出或清的过程中被换了内容：停手，别把人家的字也冲掉
    return False


def _scrub_box(pane_id, parser, send_key):
    """发送前的清理：逐轮 ctrl+e/ctrl+u，每轮读屏复读。读完为空才算清干净（多行草稿一轮清一行，
    所以按读到的实际行数给足轮次，行数超安全上限的一个键都不发）；内容不变、变长或读不回都立刻停手，不无限重试。
    动手前先复读一次：已经是空的直接成功（首读可能是重绘瞬间），认不出也直接停手，一个键都不发。"""
    prev = _box(pane_id, parser)
    if prev == "":
        return True
    if prev is None:
        return False
    lines = max(1, prev.count("\n") + 1)
    if lines > SCRUB_MAX:
        print(f"[send] {pane_id} 输入框草稿 {lines} 行，超过清理上限 {SCRUB_MAX}，不按键", file=sys.stderr)
        return False
    rounds = 0
    while rounds < lines:
        for k in ("ctrl+e", "ctrl+u"):
            if not send_key(k):
                return False
        time.sleep(0.2)
        left = _box(pane_id, parser)
        if left == "":
            mirror_draft.clear_typed(pane_id)
            return True
        if left is None or len(left) >= len(prev):
            return False
        prev, rounds = left, rounds + 1
    return False


# 没发出、但原文还在终端输入框里：重发会变成两份，分享审批据此锁住不再投
LEFT_MULTILINE = "回车没按进去，这条没发出。整段原文还留在 Mac 终端输入框里：请到终端按回车发出，或删掉，不要在这里重发"
LEFT_IN_BOX = "回车没按进去，这条没发出，终端输入框里还留着这段字：请到 Mac 终端里按回车发出或删掉"


def _unsent(pane_id, text, left, send_key):
    """回车补救后文字仍卡在终端输入框：如实报没发出。
    多行消息不自动清：ctrl+e/ctrl+u 一次只清末行，会留下残缺稿，用户照提示按回车就发出半截；整段原文留在终端交给人处理。
    单行先再读一次屏，确认仍是原文才清，清掉免得下一条被当成「没发完的字」。"""
    if "\n" in text.strip() or "\n" in (left or "").strip():
        return 409, LEFT_MULTILINE
    now = _box(pane_id, mirror_draft.input_text)
    if now is not None and _squash(now) == _squash(text) and _clear_box(pane_id, lambda cur: _squash(cur) == _squash(text), send_key):
        return 409, "回车没按进去，这条没发出，终端输入框已清空"
    return 409, LEFT_IN_BOX


def _squash(text):
    return "".join((text or "").split())


def _own_folded(left, text, parser):
    """Claude/pi 发前已确认空框，发后输入框恰是单个 `[Pasted text #N +M lines]` 且折行数与刚发多行正文一致 -> 本条粘贴。"""
    if parser is not mirror_draft.input_text:
        return False
    m = FOLDED_LINES.fullmatch((left or "").strip())
    if not m:
        return False
    extra = (text or "").replace("\r\n", "\n").count("\n")
    return extra >= 1 and int(m.group(1)) == extra


def _confirm_submitted(pane_id, text, parser, send_key, is_busy=mirror_draft.busy):
    """herdr 写完文字固定等 0.3 秒就回车；机器忙或长消息时终端还在处理粘贴，回车被吞，文字留在输入框没提交。
    发后输入框里仍是这一条明文（完整内容校验，不截前缀）就补回车，最多 ENTERS 次、每次多等一会再读屏，
    最后一次回车也要读屏确认；别人新写的草稿不碰，文字绝不重发。
    折叠标记默认不补回车（无法确认归属）；仅 Claude/pi 发前空框且发后恰为单个 `[Pasted text #N +M lines]`
    且 M 与本条多行正文折行数一致时，才视为本条粘贴补回车。
    返回 (状态, 最后读到的内容, 读屏时会话是否在跑)：cleared=已清空确认提交，ours=补满回车仍是我们的内容，
    folded=输入框是折叠标记（分不清归属），unknown=读不出，other=换成了别人的字。"""
    parser = parser or mirror_draft.input_text
    want = _squash(text)  # 完整内容，截前缀会让同前缀不同尾部的草稿被误当成本条
    left, busy = None, False
    for n in range(ENTERS + 1):
        time.sleep(0.3 + 0.2 * n)
        screen = pb._herdr("pane", "read", pane_id, "--source", "visible", "--ansi")
        left = parser(screen)
        busy = is_busy(screen)
        if left is None:
            return "unknown", None, busy
        if not left:
            return "cleared", "", busy
        own_fold = _own_folded(left, text, parser)
        if not own_fold and (left or "").strip().startswith(RESIDUE):  # 折叠标记要拿原样比，squash 会吃掉内部空格
            print(f"[send] {pane_id} 输入框是折叠草稿，无法确认归属，不补回车", file=sys.stderr)
            return "folded", left, busy
        if not own_fold and _squash(left) != want:
            return "other", left, busy
        if n == ENTERS:
            break
        note = f"折叠粘贴（{left.strip()}）" if own_fold else "文字"
        print(f"[send] {pane_id} {note}留在输入框未提交，补回车", file=sys.stderr)
        if not send_key("Enter"):
            return "ours", left, busy
    return "ours", left, busy


def _echoes(screen, text):
    """对话区（输入框上方）里 `❯ [Image #N]原文` 回显的条数：发后比发前多就是这条已进会话。
    原文取前 20 字匹配：回显行会按终端宽度折行，整行比对会漏。"""
    lines = [mirror_draft.ANSI.sub("", ln) for ln in (screen or "").splitlines()]
    rules = [i for i, ln in enumerate(lines) if mirror_draft.RULE.match(ln)]
    first = next((_squash(ln) for ln in text.splitlines() if ln.strip()), "")
    first = "" if first.startswith("[附") else first[:20]
    return sum(1 for ln in lines[:rules[-1] if rules else len(lines)]
               if re.match(r"\s*[❯>]", ln) and "[Image #" in ln and first in _squash(ln))


def _confirm_attached(pane_id, text, parser, base, send_key):
    """带图消息发后：输入框为空不等于提交（占位晚到、回车早被吞）。轮询到占位出现就补回车，最多 ENTERS 次（忙会话也补：
    忙时回车只是入队，且这里被吞的是图片处理期间的回车，不是排队慢）；补回车后框空，或对话区多了回显，才算提交；
    补满仍卡着按「没发出」；框里是别人的字（或只剩占位）不碰，末尾是本条但前面还有别的字也按「没发出」；等满仍没见占位也没见回显：不报已发送。
    返回 None 表示按原来的 202 交付（含别人的草稿）；读不出屏或没法确认返回 504。"""
    want, entered, t0 = mirror_draft.attach_norm(text), 0, time.time()
    for _ in range(ATTACH_POLLS):
        time.sleep(0.4)
        screen = pb._herdr("pane", "read", pane_id, "--source", "visible", "--ansi")
        box = parser(screen)
        if box is None:
            continue
        if box:
            have = mirror_draft.attach_norm(box)
            if want and have != want and have.endswith(want):
                return _unsent(pane_id, text, box, send_key)  # 前面还挂着我们自己上一条（504 后晚到的占位）：混在一起，不替它按回车，如实报没发出
            if not want or have != want:
                return None
            if entered >= ENTERS:
                break
            print(f"[send] {pane_id} 带图消息占位已出现、仍在输入框，补回车 {entered + 1}", file=sys.stderr)
            if not send_key("Enter"):
                return _unsent(pane_id, text, box, send_key)
            entered += 1
        elif entered or _echoes(screen, text) > base:
            return None
        elif time.time() - t0 > ATTACH_WAIT:
            break
    left = _box(pane_id, parser)
    if left and want and mirror_draft.attach_norm(left) == want:
        return _unsent(pane_id, text, left, send_key)
    if left or (left == "" and entered):
        return None  # 框里是别人的字，或补回车后已清空
    return 504, "结果未确认：带图消息没见到进会话，请到 Mac 上确认，勿重发"


def prompting(pane_id):
    """这会儿屏幕上是不是正弹着确认框或选单。"""
    return _prompting(pb._herdr("pane", "read", pane_id, "--source", "visible", "--ansi"))


def _prompting(screen):
    """读不出输入框时，核对屏幕底部是不是带光标的确认框/选单（如 Do you want to proceed? / Switch model?）。"""
    clean = mirror_draft.ANSI.sub("", screen or "")
    if askq_drive.view(clean):  # 光标停在提问框的 Submit 行、或提问框等着先发掉草稿时，下面那条认不出来
        return True
    tail = "\n".join(clean.splitlines()[-20:])
    if not re.search(r"^\s*[❯›▶➤]\s*\d\.\s+\S", tail, re.M):
        return False
    import tower_app.features.web.core.mirror_approve as appr
    return bool(appr.parse_prompt(tail))


def _box_screen(pane_id, parser=None, disabled=None):
    """读屏认输入框，认不出再读两次；返回 (box, 最后一次读到的 screen)。"""
    parser = parser or mirror_draft.input_text
    screen = ""
    for n in range(3):
        screen = pb._herdr("pane", "read", pane_id, "--source", "visible", "--ansi")
        box = parser(screen)
        if box is not None or (disabled and disabled(screen)):
            return box, screen
        if n < 2:
            time.sleep(0.15)
    print(f"[send] 认不出输入框 {pane_id}（{len((screen or '').splitlines())} 行，屏幕原文不落盘）", file=sys.stderr)
    return None, screen


def draft(pane_id, agent):
    """终端输入框里还没发的字；没有、认不出都是空的。"""
    return _box_screen(pane_id, BOXES.get(agent) or ai.fact(dict(id=pane_id, agent=agent), "input_text"))[0] or ""


def _box(pane_id, parser=None):
    """读屏认输入框，认不出再读两次；仍认不出把屏幕尾部记进镜像日志供排查，返回 None。"""
    return _box_screen(pane_id, parser)[0]


def _send(pane_id, text):
    try:
        r = subprocess.run(["herdr", "agent", "prompt", pane_id, text], capture_output=True, text=True, timeout=15)
    except subprocess.TimeoutExpired:
        return 504, "herdr 提交超时，可能已发送；不要自动重试"
    except OSError:
        return 502, "herdr 没响应"
    if r.returncode == 0:
        return 202, "已发送"
    try:
        err = json.loads(r.stdout or r.stderr)["error"]
    except (ValueError, KeyError, TypeError):
        err = {"message": (r.stderr or r.stdout).strip()[:200]}
    if err.get("code") == "agent_blocked":
        return 409, "会话在等确认，先到 Mac 上处理"
    return 502, err.get("message") or "发送失败"
