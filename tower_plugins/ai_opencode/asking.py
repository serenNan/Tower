"""OpenCode 的提问界面：题目从只读 SQLite 取，屏幕只用来确认界面还在；发完键以它自己的记录为准。"""
import re
import time

import tower_app.features.web.chat.mirror_askq as askq
from tower_app.features.web.core import fail_log
from tower_plugins.ai_opencode import question as questions

FOOTER = re.compile(r"(?:↑↓\s*select|⇆\s*tab).*\besc\s*dismiss", re.I)


def ask_screen(screen):
    """OpenCode 提问界面脚注实测三种：
    单选「↑↓ select  enter submit  esc dismiss」，多选「⇆ tab  ↑↓ select  enter toggle  esc dismiss」，
    确认页「⇆ tab  enter submit  esc dismiss」。
    脚注不在最后一行——底下还有「• OpenCode 1.19.3」状态栏，所以在末尾几行里找。"""
    tail = [ln.strip() for ln in (screen or "").splitlines() if ln.strip() and not ln.lstrip().startswith("─")]
    return any(FOOTER.search(ln) for ln in tail[-4:])


def shows(screen, c):
    """屏幕上能否认到当前这道题：问题文字，或前几个选项文字，任一命中即可。"""
    text = askq.norm(screen)
    probe = [c.get("q") or ""] + [o.get("t") or "" for o in (c.get("opts") or [])[:2]]
    return any(p and askq.norm(p)[:24] in text for p in probe)


def asking(pane, screen):
    """OpenCode 用「SQLite 有未答问题 + 屏幕是提问界面」双判：只看 herdr 状态会滞后，
    答完还显示等确认时消息就发不出去；只看 SQLite 又可能在界面画出来之前抢判。"""
    if not pane.get("sid"):
        return False
    try:
        q = questions.pending(pane["sid"])
    except Exception:
        fail_log.note()
        return False
    return bool(q and ask_screen(screen))


def question(pane):
    """OpenCode：题目从只读 SQLite 取（不靠读屏猜），选项形状与 Claude 相同。
    读不到给 {"q": "", "opts": []}，页面照旧提示到 Mac 处理，不伪造选项。"""
    q = None
    if pane.get("sid"):
        try:
            q = questions.pending(pane["sid"])
        except Exception:
            fail_log.note()
            q = None
    return q or {"q": "", "opts": []}


CONFIRM_WAIT = (0.1, 0.2, 0.3, 0.4, 0.5)   # 发键后应用落库有延迟，实测要等一下才看得到（累计 1.5s 上限）


def answered(c):
    """OpenCode 发完键后以 SQLite 状态为准：问题不再 running 才算成功；不重复发键。
    先短等再看——实测按键生效与应用落库之间有间隔，立刻查会读到旧状态。"""
    qid = (c or {}).get("id")
    if not qid:
        return 202, "已选择"   # 读不到 id 的极少数情况，按已发键处理，不谎报未发送
    done = None
    for wait in CONFIRM_WAIT:
        time.sleep(wait)
        try:
            done = questions.answered(qid)
        except Exception:
            fail_log.note()
            done = None
        if done is True:
            return 202, "已选择"
    if done is False:
        return 502, "已发送但未能确认，请到终端核对"
    return 502, "已发送，未能确认结果，请刷新再看"
