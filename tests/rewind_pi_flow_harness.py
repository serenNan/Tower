"""pi rewind 流程测试共用：夹具屏、`_Harness`（按顺序喂屏 + 记录按键）、常见读屏序列。

断言分别放 `test_rewind_pi_flow.py`（导航/两步确认/开菜单/取消）与
`test_rewind_pi_flow_search.py`（屏外原生搜索）；这里只提供它们共享的东西，避免两边各抄一份。
"""
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.ai_pi.rewind as pw
import tower_plugins.ai_pi.rewind_history as ph
import tower_plugins.ai_pi.rewind_screen as ps

FX = Path(__file__).parent / "fixtures"
OPEN = (FX / "pi_tree_open.txt").read_text()        # 光标在丙（7/7）
ON_YI = (FX / "pi_tree_on_user_yi.txt").read_text()  # 光标在乙（4/7）
SUMMARY = (FX / "pi_tree_summarize.txt").read_text()
DONE = (FX / "pi_tree_navigated.txt").read_text()
TREE = FX / "pi_session_tree.jsonl"
BRANCH = FX / "pi_session_branch.jsonl"
RULE = "─" * 40
IDLE = f" 只回答甲两个字，不要别的\n\n 甲\n\n{RULE}\n\n{RULE}\n/tmp/rewind-probe/pi\n"
NO_NAVIGATED = f" 只回答乙两个字，不要别的\n\n{RULE}\n\n{RULE}\n/tmp/rewind-probe/pi\n"
DRAFT = f"x\n\n{RULE}\n> 我打了一半的字\n{RULE}\n/tmp/rewind-probe/pi\n"
PANE = {"id": "w1:p4", "agent": "pi", "sid": "x", "status": "空闲"}


def _load(path):
    with mock.patch.object(ph, "path", return_value=str(path)):
        return ph.load(PANE)


class _Harness:
    """按顺序喂屏幕；记录发出的按键。最后一张屏幕粘住不动（代表状态没再变）。"""

    def __init__(self, screens, path=BRANCH):
        self.entries, self.by_id = _load(path)
        self.seq = list(screens)
        self.sent = []

    def typed(self, pid, text):
        self.sent.append(("text", text))
        return True

    def read(self, pid=None):
        return self.seq[0] if len(self.seq) == 1 else self.seq.pop(0)

    def keys(self, pid, *ks):
        self.sent.append(ks)
        return True

    def __enter__(self):
        self._m = [mock.patch.object(ps, "read", self.read),
                   mock.patch.object(ps, "keys", self.keys),
                   mock.patch.object(ps, "type_text", self.typed),
                   mock.patch.object(ph, "load", lambda _p: (self.entries, self.by_id)),
                   mock.patch.object(ph, "remember", lambda *a: None),
                   mock.patch.object(pw.time, "sleep", lambda *a: None),
                   # 屏幕操作（移光标/搜索/退出）已搬进 ps，它自己的 sleep 也要压掉
                   mock.patch.object(ps.time, "sleep", lambda *a: None)]
        for m in self._m:
            m.start()
        return self

    def __exit__(self, *a):
        for m in reversed(self._m):
            m.stop()


HELP = ("  ↑/↓ move · ←/→ page · option+←/→ branch · ctrl+x copy · shift+l label · shift+t label time · "
        "filters ctrl+d/t/u/l/a · cycle ctrl+o/shift+ctrl+o")


def _tree(body, count, q=""):
    """造一张树面板屏：body 是可见节点行（光标行以 `› ` 开头），count 是 `(n/m)`。"""
    return f"""────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
   Session Tree
{HELP}
  Type to search:{(" " + q) if q else ""}
────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

{body}
  ({count})

────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
/tmp/rewind-probe/pi
"""


# 真实的屏外场景：光标停在叶（丙）上，它上方的「甲」已经滚出这一屏（不在可见行里）。
# 目标 = 甲（78897aef）——在光标节点的祖先链上，所以 _branch 能认出分支，但屏上找不到它。
OFF_SCREEN = _tree("""  • [system]
  • user: 只回答乙两个字，不要别的
  • assistant: 乙
› • assistant: 丙""", "4/7")

# 用原生搜索词过滤后：只剩目标那一条，光标落在它上面
ON_JIA = _tree("› • user: 只回答甲两个字，不要别的", "1/1")

JIA = "78897aef"  # 树上第一条用户消息「只回答甲两个字，不要别的」
Q_JIA = "只回答甲两个字，不要别的"


def _with_query(screen, q):
    """把树面板底部 `Type to search:` 换成带词的样子（pi 会把 query 显示在这行）。"""
    return screen.replace("  Type to search:", f"  Type to search: {q}", 1)


def _search_seq(filtered, q=Q_JIA):
    """屏外目标的完整读屏序列，与拆分后的控制流逐次对齐：
    pick 读 1 次（判面板+取行）-> _move_to 读 1 次（判屏外）-> type_search.wait_on 读 1 次
    （见到 query）-> 复核读 1 次（已过滤）-> move_to 读 1 次（光标已在目标）->
    on_row 读 1 次 -> 两步确认各读 1 次。
    """
    return [OFF_SCREEN, OFF_SCREEN,
            _with_query(filtered, q), filtered, filtered, filtered,
            SUMMARY, SUMMARY, DONE]


def run(screens, key="e62fccee", path=BRANCH):
    with _Harness(screens, path) as h:
        return pw.pick(PANE, key), h.sent

