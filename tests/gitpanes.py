"""测试用「真实 pane + 真实 resolve」装置。

/ gitchanges 的 cwd 现在由 mirror_git_resolve 统一裁决，这些单测不再直接 patch `_cwd`；
改成装上真实形状的 pane 列表和 transcript 证据，让选择逻辑照生产路径跑一遍。
"""
import os
import tempfile
from pathlib import Path
from unittest import mock

from tower_plugins.git_changes import mirror_git_changes_api as chg
import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_worktree as wt

AGENT = "claude"


def panes(cwds, default="/repo"):
    """pid -> pane 字典；cwds 里 None 表示读不到 cwd（无 Git 面板）。"""
    out, ev = [], {}
    for pid, cwd in cwds.items():
        out.append({"id": pid, "sid": "sid-" + pid, "agent": AGENT})
        ev["/t/" + pid + ".jsonl"] = (cwd, [], [])
    out_default = (default, [], [])
    return out, ev, out_default


def install(case, cwds, trees=(), default="/repo"):
    """装到 case 上：pane 列表、transcript 路径、证据 cwd、worktree 列表、手选库临时文件。"""
    case.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
    rows, ev, fallback = panes(cwds, default)
    tmp = tempfile.TemporaryDirectory()
    case.enterContext(tmp)
    case.enterContext(mock.patch.dict(os.environ,
                                      {"TOWER_MIRROR_GIT_PICK": str(Path(tmp.name) / "pick.json")}))
    case.enterContext(mock.patch.object(chg.sess, "sessions", lambda **_: [("g", rows)]))
    case.enterContext(mock.patch.object(res, "transcript_path",
                                        lambda pane: "/t/" + pane["id"] + ".jsonl" if pane else None))
    case.enterContext(mock.patch.object(res.mirror_git, "evidence",
                                        side_effect=lambda path: ev.get(path, fallback)))
    case.enterContext(mock.patch.object(wt, "listed",
                                        lambda cwd, fresh=False: {"repo": "", "trees": list(trees)}))
    return {row["id"]: row for row in rows}
