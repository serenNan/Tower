"""仅确认本次 /exit 新出现的两个框：Keep worktree，与「Background work is running」定时任务框。

定时任务框按交接书的「## 定时任务」清单逐项核对：框里每一条都必须是已交接的任务、选项与选中项
与本机现场一致，才按一次 Enter（选「Exit and stop tasks」，新会话按清单重建）。
未知后台任务、选项变化、引用文本一律不按键，把旧会话原样留着。
"""
import re
from pathlib import Path

from tower_app.features.sessions.resident import resident_restart_tasks as tasks

IDENTITY = ("name", "pane_id", "agent_session", "cwd")


KEEP_HEAD = "Exiting worktree session"
REMOVE_TEXT = "All changes and commits will be lost"


def _card_frame(lines, cwd):
    """新版圆角卡片：无 ▔ 分隔线、无 footer，Keep 为默认高亮项。"""
    frame = [line.strip() for line in lines if line.strip()]
    if not frame:
        return False
    start = max((i for i, line in enumerate(frame) if line == KEEP_HEAD),
                default=-1)
    if start < 0:
        return False
    card = frame[start:]
    if len(card) > 6:
        return False
    if any(line.startswith((">", "```", "~~~")) for line in card):
        return False
    keep = [line for line in card if line.startswith("Keep worktree")]
    remove = [line for line in card if line.startswith("Remove worktree")]
    return (len(keep) == 1 and len(remove) == 1
            and keep[0].endswith("Stays at " + cwd)
            and REMOVE_TEXT in remove[0])


def keep_frame(text, cwd):
    """只认现场底部活动框；引用、其他选项、其他 footer 均拒绝。"""
    lines = text.splitlines()
    separators = [i for i, line in enumerate(lines)
                  if re.fullmatch("▔{3,}", line.strip())]
    if not separators:
        return _card_frame(lines[-8:], cwd)
    start = separators[-1]
    if sum(line.lstrip().startswith(("```", "~~~"))
           for line in lines[:start]) % 2:
        return False
    frame = [line.strip() for line in lines[start + 1:] if line.strip()]
    if (len(frame) < 4 or frame[0] != "Exiting worktree session"
            or any(line.startswith((">", "```", "~~~")) for line in frame)
            or sum(line.startswith("❯") for line in frame) != 1
            or sum(bool(re.match(r"(?:❯ )?\d+\.", line)) for line in frame) != 2):
        return False
    return bool(re.fullmatch(r"❯ 1\. Keep worktree\s+Stays at " + re.escape(cwd),
                             frame[-3]) and re.fullmatch(
        r"2\. Remove worktree\s+All changes and commits will be lost\.", frame[-2])
        and frame[-1].lower() == "enter to confirm · esc to cancel")  # 2.1.357 起是小写


def keep_choice(text):
    """屏幕最底下正开着「退出隔离工作区」框、且高亮停在 Keep 上：只认框的结构，不比对目录。

    休眠用：会话中途才进隔离工作区时，窗格登记的目录还是主仓库，框里写的是工作区，两边本来就不一样；
    窗口窄时路径还会折成几行。选 Keep 只是把工作区原样留下，不删任何东西。
    """
    lines = text.splitlines()
    tops = [i for i, line in enumerate(lines) if re.fullmatch("▔{3,}", line.strip())]
    if not tops or sum(line.lstrip().startswith(("```", "~~~")) for line in lines[:tops[-1]]) % 2:
        return False
    frame = [line.strip() for line in lines[tops[-1] + 1:] if line.strip()]
    options = [line for line in frame if re.match(r"(?:❯ )?\d+\.", line)]
    return (len(options) == 2 and sum(line.startswith("❯") for line in frame) == 1
            and not any(line.startswith((">", "```", "~~~")) for line in frame)
            and bool(re.fullmatch(
                re.escape(KEEP_HEAD) + r" .*❯ 1\. Keep worktree\s+Stays at /.+ 2\. Remove worktree\s.+"
                r" enter to confirm · esc to cancel", " ".join(frame), re.I)))


class KeepWorktree:
    def __init__(self, system, data, handoff=None):
        self.system, self.data, self.sent = system, data, False
        self.handoff = Path(handoff) if handoff else None
        self.background_sent = False
        agent = data["agent"]
        # 与 System.agent 相同的 Claude 身份要求；不可信身份不发送按键，也不去读屏幕。
        trusted = agent.get("agent") == "claude"
        screen = system.read_pane(agent["pane_id"]) if trusted else ""
        # 本次 /exit 之前就已经开着的框不算「新出现」：那是旧会话现场，不归本次交接。
        self.previous = not trusted or keep_frame(screen, data["process"]["cwd"])
        self.previous_tasks = not trusted or tasks.has_frame(screen)

    def same_identity(self):
        agent = self.data["agent"]
        current = self.system.agent(agent["name"])
        if any(current.get(key) != agent[key] for key in IDENTITY):
            raise ValueError("确认 Keep 前会话身份变化")

    def confirm(self):
        if self.sent or self.previous:
            return
        agent = self.data["agent"]
        if not keep_frame(self.system.read_pane(agent["pane_id"]),
                          self.data["process"]["cwd"]):
            return
        self.same_identity()
        self.system.call("agent", "send-keys", agent["name"], "Enter")
        self.sent = True

    def confirm_tasks(self):
        """定时任务框：只在本次新出现、清单全部对上、第一项选中时按一次 Enter。"""
        if self.background_sent or self.previous_tasks:
            return
        agent = self.data["agent"]
        screen = self.system.read_pane(agent["pane_id"])
        board = tasks.frame(screen)
        if board is None or board["selected"] != 1:
            return
        if self.handoff is None:
            raise ValueError("出现定时任务退出框，但没给交接书路径，无法核对清单")
        try:
            declared = tasks.from_handoff(self.handoff)
        except ValueError as error:
            raise ValueError(f"出现定时任务退出框，但读不到交接书清单：{error}") from error
        why = tasks.verify_items(board, declared)
        if why:
            raise ValueError(why)
        self.same_identity()
        # 身份核完再看一眼：按 Enter 之前屏幕必须仍是这个框且仍是第一项。
        if tasks.frame(self.system.read_pane(agent["pane_id"])) != board:
            return
        self.system.call("agent", "send-keys", agent["name"], "Enter")
        self.background_sent = True
