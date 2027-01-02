"""同一个「这个会话该看哪个 worktree」的解析，改动 / 历史 / 顶部徽标共用。

顺序：URL 显式给且通过白名单 -> 该会话手选且仍通过白名单 -> 自己所在的非主 worktree
-> 主树会话的任务归属（已核执行者 cwd / 成功创建）-> 自动推断（最近写入 / 命令所在树 / 上次进入且还在的树）-> 现状 cwd。任务归属只证明"这任务拥有这棵树"，不证明"会话正在这里改文件"；
主树无证据或只有只读弱候选时 recognized/main；任务归属冲突/多候选不挑。

只读 Git；手选写入只在 POST 里做，手选的树没了也不清存档（「打开工作区」继续 409，直到用户重选），只在结果里带 pick_gone 让面板提示。
不合法的值一律当没给，不回显。
"""
import os

from tower_plugins.git_changes import mirror_git

from tower_app.features.web.core import fail_log
import tower_plugins.git_changes.mirror_git_own as mirror_git_own
import tower_plugins.git_changes.mirror_git_pick as mirror_git_pick
import tower_plugins.git_changes.mirror_git_recent as mirror_git_recent
import tower_plugins.git_changes.mirror_git_task_scope as mirror_git_task_scope
import tower_plugins.git_changes.mirror_git_worktree as mirror_git_worktree
from tower_app.features.web.core.mirror_transcript import transcript_path


def task_scope(pane, info=None, panes=None):
    """任务归属一层；异常按无证据处理，绝不影响面板可用性。

    panes 是调用方本次请求已经取到的 pane 快照（feed / 改动接口本来就有），
    传进来就不必为核父子再列一次 pane，也不扫别的会话日志。"""
    try:
        return mirror_git_task_scope.task_scope(pane, info, panes)
    except Exception:
        fail_log.note()
        return {"status": "unidentified", "path": None, "reason": "error", "candidates": []}


def _valid(value, options, real=None):
    """只认当前 git worktree list 里真实存在的路径（realpath 相等），别的一律不算。"""
    if not isinstance(value, str) or not value.startswith("/"):
        return ""
    if real is None:
        real = os.path.realpath(value)
    return next((o["path"] for o in options if o["path"] == real and not o.get("prunable")), "")


def _by_real(options):
    """realpath -> option，避免每次都从选项列表里线性找。"""
    return {o["path"]: o for o in options}


def resolve(pane, wt=None, panes=None):
    """-> {cwd, selected, source, options, branch, main}；cwd 是要读的那个树，找不到就 None。

    每次解析对 cwd 与外部传入的 wt / 手选值各只 realpath 一次；树路径本身已在
    `mirror_git_worktree.listed()` 刷新时规整过，这里不再逐树规范化。
    """
    out = {"cwd": None, "selected": "", "source": "none", "options": [], "branch": "", "main": False,
           "status": "unidentified", "reason": "", "candidates": [], "involved": [], "pick_gone": "", "last": ""}
    path = transcript_path(pane) if isinstance(pane, dict) and pane else None
    cwd, strong, weak = mirror_git.evidence(path) if path else (None, [], [])
    if not cwd:
        return {**out, "error_code": "no_transcript"}
    missing = not os.path.isdir(cwd)
    info = _listed(cwd)
    options = mirror_git_worktree.options(cwd, info)
    if not options:
        if missing:
            return {**out, "error_code": "path_missing"}
        out.update(cwd=cwd, source="cwd", status="recognized")
        return out
    sid = (pane.get("sid") or (pane.get("agent_session") or {}).get("value")) if isinstance(pane, dict) else None
    index = _by_real(options)
    roots = mirror_git_worktree._roots(info)
    here = mirror_git_worktree.owner(cwd, roots) or ""
    chosen, source = "", "cwd"
    picked = mirror_git_pick.get(sid)
    for value, kind in ((wt, "url"), (picked, "pick")):
        if not chosen and isinstance(value, str) and value.startswith("/"):
            hit = _valid(value, options, os.path.realpath(value))
            if hit:
                chosen, source = hit, kind
    gone = bool(picked) and picked != chosen and not os.path.isdir(picked)  # 存档原样保留，只提示
    out["pick_gone"] = os.path.basename(picked.rstrip("/")) if gone else ""
    if missing and not chosen:
        main = next((o["path"] for o in options if o.get("main")), "")
        out["last"] = mirror_git_own.gone(path) if main else ""
        if not out["last"]:
            return {**out, "options": options, "error_code": "path_missing"}
        chosen = main                      # 自己的树干完被删了：回主树，由面板接着显示那个分支改过什么
    scope = {"status": "unidentified", "path": None, "reason": "", "candidates": []}
    if not chosen:
        chosen, source, scope = _automatic(pane, cwd, (strong, weak), info, index, here, panes)
        if source in ("cwd", "auto") and index.get(here, {}).get("main") and not _settling(scope) and not scope.get("path"):
            chosen, source, scope = _own(pane, path, (strong, weak), index, roots, here, panes, (chosen, source, scope), out)
    if not os.path.isdir(chosen):
        return {**out, "options": options, "error_code": "path_missing"}
    hit = index.get(chosen)
    out.update(cwd=chosen, selected=chosen, source=source, options=options,
               branch=(hit or {}).get("branch", ""), main=bool((hit or {}).get("main")))
    out.update(_status(scope, source))
    out["involved"] = sorted(set(mirror_git_recent.involved(here, strong, weak, roots, index))
                             | {c for c in out["candidates"] if c in index and not index[c].get("main")})
    if source == "cwd" and out["main"] and (not scope.get("candidates") or scope.get("reason") == "weak"):
        out["reason"] = "main-write" if scope.get("via") == "write" else "main"  # 有主树写证据 / 没证据只能兜底
    return out


def _automatic(pane, cwd, evidence, info, index, here, panes):
    """自己的非主树 -> 主树的任务归属 -> 最近写入/活动 -> cwd；读类只列候选。"""
    strong, weak = evidence
    roots = mirror_git_worktree._roots(info)
    if here and not index[here].get("main"):
        return here, "cwd", {"status": "recognized", "path": None, "reason": "session", "candidates": []}
    if not here:
        return cwd, "unidentified", {"status": "unidentified", "path": None, "reason": "no-evidence", "candidates": []}
    scope = _scope(pane, info, index, panes)
    chosen, source = scope.get("path") or "", "scope"
    if not chosen and not _settling(scope):
        # 任务归属已给出结论（无候选）才回落；索引中/多候选时绝不用 auto 替它挑
        auto = mirror_git_worktree.pick(cwd, (strong, weak), info)
        if auto:
            chosen, source = index.get(auto, {}).get("path", ""), ("cwd" if auto == here else "auto")
            scope = {**scope, "via": "write"}
    if not chosen:
        newest = mirror_git_recent.latest(scope, strong, weak, roots) if scope.get("status") == "ambiguous" else ""
        if newest:  # 多候选仍标待定，但默认看最近写入 / 最近活动的那棵，不再停在主树
            return newest, "recent", scope
        chosen, source = here or cwd, "unidentified"
        if not _settling(scope) and not scope.get("candidates"):
            _, owners = mirror_git_worktree._tally(strong + weak, roots)
            candidates = sorted(p for p in owners if not index[p].get("main"))
            if candidates:
                scope = {**scope, "candidates": candidates, "reason": "weak"}
            if index.get(here, {}).get("main") and scope.get("reason") in ("", "no-evidence", "disabled", "weak"):
                source = "cwd"
    return chosen, source, scope


def _own(pane, path, evidence, index, roots, here, panes, found, out):
    """主树会话再看自己的痕迹：命令在哪棵树里跑、上次进的树还在不在；都没有就维持 found。"""
    chosen, _, scope = found
    if chosen != here:
        return found                                   # 编辑工具已经指到别的树

    def homes():
        rows = panes if panes is not None else mirror_git_own.panes()
        return {mirror_git_worktree.owner(mirror_git._cwd(transcript_path(p)), roots)
                for p in rows if p.get("id") != pane.get("id")}
    tree, why, out["last"] = mirror_git_own.tree(path, here, evidence[0], index, roots, homes)
    return (tree, "auto", {**scope, "via": why}) if tree else found


def _listed(cwd, fresh=False):
    """目录删掉后，仍可用缓存或最近存在父目录的仓库列表手选其他树。"""
    info = mirror_git_worktree.listed(cwd, fresh=True) if fresh else mirror_git_worktree.listed(cwd)
    if not info.get("trees") and not os.path.isdir(cwd):
        parent = os.path.dirname(cwd)
        while parent != os.path.dirname(parent) and not os.path.isdir(parent):
            parent = os.path.dirname(parent)
        info = mirror_git_worktree.listed(parent, fresh=True) if fresh else mirror_git_worktree.listed(parent)
    return info


def _scope(pane, info, index, panes=None):
    """任务归属：只采信白名单内的树；判定结果原样带上（含候选，绝不挑一棵）。"""
    scope = mirror_git_recent.prune(task_scope(pane, info, panes), index)
    path = scope.get("path")
    if path and index.get(os.path.realpath(path)):
        return {**scope, "path": index[os.path.realpath(path)]["path"]}
    if path:
        return {**scope, "path": None, "status": "unidentified", "reason": "tree-gone"}
    return scope


def _settling(scope):
    """任务归属还没给结论：索引中，或已有多候选。这两种状态下不许别人替它拍板。"""
    if scope.get("reason") == "indexing":
        return True
    return (scope.get("status") or "") == "ambiguous"


def _status(scope, source):
    """三态只由"谁定的这棵树"决定；但任务归属未定稿时，手选/URL 之外一律不许被改写。"""
    cands = scope.get("candidates") or []
    if source in ("url", "pick"):
        return {"status": "recognized", "reason": "picked", "candidates": cands}
    if _settling(scope):
        ambiguous = (scope.get("status") or "") == "ambiguous"
        reason = scope.get("reason") or ("" if ambiguous else "indexing")
        return {"status": "ambiguous" if ambiguous else "unidentified",
                "reason": reason, "candidates": cands}
    if source in ("cwd", "auto", "scope"):
        reason = "task" if source == "scope" else (scope.get("via") if scope.get("via") in ("cmd", "last") else "session")
        return {"status": "recognized", "reason": reason, "candidates": cands}
    return {"status": "unidentified", "reason": scope.get("reason") or "no-evidence",
            "candidates": cands}


def picked(pane):
    """该会话手选的树（原始值，未校验、不读 Git）；只用来给缓存/在途请求分桶。"""
    if not isinstance(pane, dict) or not pane:
        return ""
    return mirror_git_pick.get(pane.get("sid") or (pane.get("agent_session") or {}).get("value"))


def block(pane, wt=None, panes=None):
    """给前端的通用块：选项列表 + 当前选中 + 来源 + 分支 + 三态；任何一方都用它，保证三者同源。"""
    r = resolve(pane, wt, panes)
    return {**({"error_code": r["error_code"]} if r.get("error_code") else {}),
            "worktree": {"selected": r["selected"], "source": r["source"], "branch": r["branch"],
                         "status": r["status"], "reason": r["reason"], "candidates": r["candidates"],
                         "main": r["main"], "options": r["options"], "involved": r["involved"],
                         "pick_gone": r["pick_gone"], "last": r.get("last", "")}, "cwd": r["cwd"]}


def badge(pane, data, panes=None, r=None):
    """把选择挂到 Git 摘要上；调用方已解析过就传 r，不再另算一遍。"""
    r = r if r is not None else resolve(pane, None, panes)
    if not data or not r.get("selected"):
        return data
    return {**data, "wt": r["selected"], "wtStatus": r["status"], "wtReason": r["reason"],
            "wtCandidates": r["candidates"],
            "worktree": {"selected": r["selected"], "source": r["source"], "branch": r["branch"],
                         "status": r["status"], "reason": r["reason"], "candidates": r["candidates"],
                         "main": r["main"], "options": r["options"], "involved": r["involved"],
                         "pick_gone": r["pick_gone"], "last": r.get("last", "")}}


AGENTS = ("claude", "codex", "pi", "agy")


def is_git_agent(pane):
    """哪些 agent 有 Git 面板/徽标；pi、agy 与 claude/codex 同待遇（同样能取到 cwd）。"""
    return bool(pane) and pane.get("agent") in AGENTS


def save(pane, value):
    """POST 才写：value 必须命中当前 worktree 列表（空 = 回自动）。不合法回 False 且一字不写。"""
    if not isinstance(pane, dict) or not pane:
        return False
    path = transcript_path(pane)
    cwd = mirror_git.evidence(path)[0] if path else None
    if not cwd:
        return False
    options = mirror_git_worktree.options(cwd, _listed(cwd))
    sid = pane.get("sid") or (pane.get("agent_session") or {}).get("value")
    if not sid:
        return False
    if not isinstance(value, str):
        return False
    if not value:
        mirror_git_pick.set(sid, "")
        return True
    ok = _valid(value, options)
    if not ok:
        fresh = _listed(cwd, fresh=True)
        ok = _valid(value, mirror_git_worktree.options(cwd, fresh))
    if not ok:
        return False
    mirror_git_pick.set(sid, ok)
    return True
