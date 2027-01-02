"""会话资料：写工具作者归属，加同号任务时间窗/标题兜底；链接限于允许的栏目根。
优先自身 worktree，再回主仓库；作者记录可以跨 handoff 来源取并集。"""
import os, re, threading, time
from pathlib import Path
from functools import lru_cache
from urllib.parse import quote

from tower_app.features.web.core import mirror_plugins as plugins
import tower_app.features.web.core.mirror_docs as docs
import tower_app.features.web.home.stage_bar as stage_bar
from tower_app.features.web.core.mirror_mask import display

KINDS = ("修改方案", "确认稿", "问卷", "复盘", "总结", "提问清单", "摸底", "方案", "原理")  # 先中先得，「修改方案」要排在「方案」前
FLAT = ("tower", "dock")
SCAN_WAIT = 3
_COLLECT_STUCK = {}
CACHE_TTL = 3
_FLAT_CACHE, _FLAT_LOCK = {}, threading.Lock()
_SCANNED = {}
_INFO = {}  # (path, mtime_ns, size) -> 页面标题
_MATCHES = {}  # (任务键, 相关页面签名) -> 兜底匹配结果


class Catalog(list):
    """一次请求的路径列表与已验证元数据；调用者筛选时不再访问文件系统。"""
    def __init__(self):
        super().__init__()
        self.metadata, self.folders, self.matches = {}, {}, {}


def file_info(path, files=None):
    d = files.metadata.get(path) if isinstance(files, Catalog) else info(path)
    return dict(d) if d else None


def _in_folder(path, folder, files):
    folders = files.folders.get(path, ()) if isinstance(files, Catalog) else (os.path.dirname(path),)
    return os.path.abspath(folder) in folders


def kind(name):
    return next((k for k in KINDS if k in name), "")


@lru_cache(maxsize=4096)
def stem(name):
    return re.sub(r"^#[A-Za-z0-9]+ ", "", os.path.splitext(name)[0])


def title(name):
    """显示用标题：文件名是「会话标题 · 子题」时优先显示子题。"""
    return stem(name).rsplit(" · ", 1)[-1].strip() or stem(name)


def reader_url(pane, frm="/"):
    """某会话的阅读视图（/docs/r），frm 是返回要回到的页面。"""
    return f"/docs/r?pane={quote(pane, safe='')}&from={quote(frm, safe='')}"


def info(path):
    """讲解页本地路径 -> dict(col, rel, key, url, title, kind, mt, old)；不在栏目根里或读不到返回 None。"""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    s = docs.split(path)
    if not s or not docs.locate(*s):
        return None
    col, rel = s
    name = os.path.basename(rel)
    data = dict(col=col, rel=rel, key=f"{col}/{rel}", url=f"/f/{col}/{quote(rel)}", title=display(title(name)), kind=kind(name), mt=stat.st_mtime,
                mtime_ns=stat.st_mtime_ns, size=stat.st_size, old="（旧版）" in name, source="worktree " + rel.split("/")[1] if rel.startswith("@worktree/") else "")
    page = path, stat.st_mtime_ns, stat.st_size  # 每次仍校验路径；只缓存读文件取标题这一步
    if page not in _INFO:
        if len(_INFO) >= 2048:
            _INFO.clear()
        _INFO[page] = stage_bar._page_title(path, data)
    data["page"] = _INFO[page]
    data["done"] = stage_bar.page_done(path, data)
    return data


def _done(ds, seen_map):
    for d in ds:
        d["unread"] = bool(plugins.ask("docs.seen_unread", d["key"], d["mt"], seen_map, default=False, safe=True))
    return sorted(ds, key=lambda d: -d["mt"])


def context_task(task, cwd):
    """实时 cwd 在 worktree 内时使用其根；台账 repo 为空时用实时 cwd 兜底，不改写台账。"""
    if not task or not cwd:
        return task
    if "/.claude/worktrees/" in cwd:
        main, tail = cwd.split("/.claude/worktrees/", 1)
        return {**task, "repo": main + "/.claude/worktrees/" + tail.split("/")[0]}
    if not (task.get("repo") or "").strip():
        return {**task, "repo": cwd}
    return task


def task_dirs(task):
    repo = (task or {}).get("repo") or ""
    if not repo:
        return []
    main = repo.split("/.claude/worktrees/")[0]
    return [os.path.join(r, ".local", "handoff") for r in dict.fromkeys((repo, main))]


def _authored(pane, files):
    files = flat_files() if files is None else files
    result = []
    for path in plugins.ask("docs.author_paths", pane, default=(), safe=True) or ():
        if not stage_bar.is_page(path):  # 作者记录收 .html/.md，md 只认带讲解页标记的
            continue
        if isinstance(files, Catalog) and path not in files.metadata:
            files.metadata[path] = info(path)
        if d := file_info(path, files):
            result.append(d)
    return result


def _union(*groups):
    return sorted({d["key"]: dict(d) for ds in groups for d in ds}.values(), key=lambda d: -d["mt"])  # 复制：缓存里的 dict 不被 unread 改写


def for_task(task, files=None, pane=None):
    pane = pane if pane is not None else plugins.ask("docs.author_pane_for", task.get("pane"), default=None, safe=True)
    files = flat_files() if files is None else files
    own = _authored(pane, files)
    if not (task.get("repo") and task.get("id")):
        return own
    if pane:
        task = {**task, "pane_name": pane.get("name", "")}
    key = _match_key(task)
    if isinstance(files, Catalog) and key in files.matches:
        return _union(own, files.matches[key])
    prefixes = tuple(f"#{token} " for token in stage_bar._tokens(task))
    fallback = []
    for folder in task_dirs(task):
        ps = [p for p in files if _in_folder(p, folder, files)
              and os.path.basename(p).startswith(prefixes)]
        metadata = {p: file_info(p, files) for p in ps}
        # 目录快照每 3 秒重建；这条任务相关的页面没变，匹配结果就跨快照沿用。
        sig = key, tuple((p, d["mtime_ns"], d["size"]) for p, d in metadata.items() if d)
        if sig not in _MATCHES:
            if len(_MATCHES) >= 2048:
                _MATCHES.clear()
            _MATCHES[sig] = [metadata[p] for p in stage_bar.doc_paths(task, ps, metadata)]
        fallback = _MATCHES[sig]
        if fallback:
            break
    if isinstance(files, Catalog):
        files.matches[key] = fallback
    return _union(own, fallback)


def _match_key(task):
    import tower_app.features.web.home.mirror_docs_index as dix
    path = dix.tasks_path()
    try:
        stat = path.stat()
        version = str(path), stat.st_mtime_ns, stat.st_size
    except OSError:
        version = str(path), None
    return version, tuple(task.get(k) for k in ("id", "repo", "created", "updated", "state", "title", "pane_name"))


def _scanned_info(path):
    """扫描里 locate 刚校验过路径；文件没改就沿用上次的 info，不再重复 split/realpath。"""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    key = path, stat.st_mtime_ns, stat.st_size
    if key not in _SCANNED:
        if len(_SCANNED) >= 2048:
            _SCANNED.clear()
        _SCANNED[key] = info(path)
    return dict(_SCANNED[key]) if _SCANNED[key] else None


def _collect(col, root, wait):
    """扫描和元数据验证共用一次等待；挂住的栏目不重复启动线程。"""
    key, box = (col, str(root)), []
    thread = _COLLECT_STUCK.get(key)
    if thread and thread.is_alive():
        return None
    def collect():
        rows, deadline = [], time.monotonic() + wait
        try:
            scanned = docs.safe_scan(col, root, wait=wait)
            if scanned is None:
                box.append(None)
                return
            for rel, _ in scanned:
                if time.monotonic() >= deadline:
                    break
                path = docs.locate(col, rel)
                d = _scanned_info(path) if path else None
                if d and stage_bar.recent_doc(path, d["mt"]):
                    parts = rel.split("/", 2)
                    folder = root.parent.parent / ".claude/worktrees" / parts[1] / ".local/handoff" if rel.startswith("@worktree/") else root
                    rows.append((path, d, (os.path.abspath(folder), os.path.dirname(path))))
        except OSError:
            box.append(None)
            return
        box.append(rows if time.monotonic() < deadline else None)
    thread = threading.Thread(target=collect, daemon=True)
    thread.start()
    thread.join(wait)
    if box:
        _COLLECT_STUCK.pop(key, None)
        return box[0]
    _COLLECT_STUCK[key] = thread
    return None


def flat_files(wait=None):
    """三秒内复用栏目快照；并发只扫一次，超时保留该栏目上次结果。"""
    roots, wait = docs.roots(), SCAN_WAIT if wait is None else wait
    key = (tuple((col, str(root)) for col, root in sorted(roots.items())), tuple(FLAT), wait)
    with _FLAT_LOCK:
        hit = _FLAT_CACHE.get(key)
        if hit and 0 <= time.monotonic() - hit[0] < CACHE_TTL:
            return hit[1]
        out = Catalog()
        for col in FLAT:
            root = roots.get(col)
            rows = _collect(col, root, wait) if root else []
            if rows is None:
                previous = hit[1] if hit else Catalog()
                rows = [(p, previous.metadata[p], previous.folders[p]) for p in previous
                        if previous.metadata[p]["col"] == col]
            for path, d, folder in rows:
                if not stage_bar.recent_doc(path, d["mt"]):
                    continue
                out.append(path)
                out.metadata[path], out.folders[path] = d, folder
        if len(_FLAT_CACHE) >= 64:
            _FLAT_CACHE.pop(next(iter(_FLAT_CACHE)))
        _FLAT_CACHE[key] = (time.monotonic(), out)
        return out


def for_name(name, files=None, cwd=None):
    n = (name or "").strip().lower()
    if len(n) < 2 or n.startswith("#"):
        return []
    files = flat_files() if files is None else files
    ps = [p for p in files if stem(os.path.basename(p)).lower().startswith(n)]
    if "/.claude/worktrees/" in (cwd or ""):
        task = context_task({"repo": ""}, cwd)
        for folder in task_dirs(task):
            own = [p for p in ps if _in_folder(p, folder, files)]
            if own:
                ps = own
                break
        else:
            ps = []
    return [d for d in (file_info(p, files) for p in ps) if d]


def for_pane(pane_name, task, files=None, seen_map=None, cwd=None, pane=None):
    """作者主判据与编号/名字兜底取并集，最新在前（带 unread）。"""
    if pane is not None and not pane.get("sid"):
        pane = plugins.ask("docs.author_pane_for", pane.get("id"), False, default=None, safe=True) or pane
    pane = pane if pane is not None else plugins.ask("docs.author_pane_for", (task or {}).get("pane"), default=None, safe=True)
    ds = for_task(context_task(task, cwd), files, pane) if task else _union(_authored(pane, files), for_name(pane_name, files, cwd))
    return _done(ds, plugins.ask("docs.seen_load", default={}, safe=True) if seen_map is None else seen_map)


def branch(repo):
    """worktree 目录 -> 分支名；不是 worktree 或读不到返回 ''。不跑 git，直接读 HEAD。"""
    if "/.claude/worktrees/" not in (repo or ""):
        return ""
    try:
        g = Path(repo) / ".git"
        gd = Path(g.read_text().split("gitdir:", 1)[1].strip()) if g.is_file() else g
        m = re.match(r"ref: refs/heads/(.+)", (gd / "HEAD").read_text().strip())
    except (OSError, IndexError):
        return ""
    return m.group(1) if m else ""


def company(task):
    """台账线的公司 -> {name, doc(/f/ 链接或 None), key(栏目/相对路径), folder(bool)}；没有公司返回 None。"""
    co = (task or {}).get("company")
    if not co:
        return None
    pg = plugins.ask("company.page", co, safe=True)
    s = docs.split(str(pg)) if pg else None
    return dict(name=display(co), doc=docs.to_url(str(pg)) if s else None, key=f"{s[0]}/{s[1]}" if s else None, folder=bool(plugins.ask("company.folder", co, safe=True)))


def worktree(task):
    repo = (task or {}).get("repo") or ""
    return dict(path=repo, branch=branch(repo)) if "/.claude/worktrees/" in repo else None
