"""mirror_docs.py — iPad 只读镜像的栏目根、安全取文件、限时扫目录（给 mirror_server.py / mirror_docs_view.py 用）。
栏目根每次调用时读环境（TOWER_MIRROR_ROOTS 为 JSON {栏目: 绝对路径}，缺省见 roots()）。"""
import itertools, json, os, threading, time
from pathlib import Path
from urllib.parse import quote

from tower_app import local_config
import tower_app.features.web.home.stage_bar as stage_bar


HOME = Path.home()
TYPES = {".md": "text/plain; charset=utf-8", ".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8", ".png": "image/png",
         ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".svg": "image/svg+xml",
         ".webp": "image/webp", ".css": "text/css; charset=utf-8", ".pdf": "application/pdf"}
NAMES = {"tower": "Tower", "dock": "业务项目", "kehu": "发客户", "lingdao": "发领导", "companies": "公司页", "daily": "日报"}
FLAT = ("tower", "dock")  # 只列根下、按 #编号 分组的栏目
SHALLOW = FLAT + ("daily",)  # 扫描不递归子目录的栏目（日报只看最外层）
SCAN_LIMIT, WORKTREE_LIMIT = 10000, 100
_BUDGET = threading.local()
ROOT_TTL = 3
_ROOT_CACHE, _ROOT_LOCK = {}, threading.Lock()


def _root_real(root):
    """只缓存目录根的解析；文件路径每次重新解析，根最多三秒重新校验。"""
    key = os.fspath(root)
    with _ROOT_LOCK:
        now = time.monotonic()
        hit = _ROOT_CACHE.get(key)
        if hit and 0 <= now - hit[0] < ROOT_TTL:
            return hit[1]
        real = os.path.realpath(root)
        if len(_ROOT_CACHE) >= 2048:
            _ROOT_CACHE.clear()
        _ROOT_CACHE[key] = (now, real)
        return real


def main_repo():
    """本脚本所在仓库根；在 worktree 里则截回主仓库（同 stage_bar.doc）。脚本位置不会变，解析一次复用（每次轮询要调几百次）。"""
    return _MAIN_REPO or _main_repo()


_MAIN_REPO = None


def _main_repo():
    global _MAIN_REPO
    _MAIN_REPO = Path(str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0])
    return _MAIN_REPO


def _plugins():
    from tower_app.features.web.core import mirror_plugins  # 它要经日志模块回到这里，放顶层会成环
    return mirror_plugins


def roots():
    env = os.environ.get("TOWER_MIRROR_ROOTS")
    if env:
        return {k: Path(v) for k, v in json.loads(env).items()}
    return {"tower": main_repo() / ".local" / "handoff",
            **({"dock": biz / ".local" / "handoff"} if (biz := local_config.folder("TOWER_BIZ_REPO")) else {}),
            "kehu": HOME / "Desktop/发客户/发客户", "lingdao": HOME / "Desktop/发客户/发领导",
            **({"companies": pages} if (pages := _plugins().ask("company.docs", safe=True)) else {}),
            **({"daily": daily} if (daily := local_config.folder("TOWER_DAILY_DIR")) else {})}


def _inside(path, root):
    return os.path.realpath(path).startswith(_root_real(root) + os.sep)


def _worktrees(col, root):
    if col not in FLAT or root.name != "handoff" or root.parent.name != ".local":
        return None
    repo = root.parent.parent
    tree = repo / ".claude" / "worktrees"
    return tree if _root_real(tree).startswith(_root_real(repo) + os.sep) else None


def _source(col, root, name):
    tree = _worktrees(col, root)
    if tree is None or not name or name.startswith((".", "_")) or "/" in name:
        return None
    wt = tree / name
    handoff = wt / ".local" / "handoff"
    expected = os.path.join(_root_real(tree), name)
    if _root_real(wt) != expected or _root_real(handoff) != os.path.join(expected, ".local", "handoff"):
        return None
    return handoff


def source_roots(col, root=None):
    """栏目来源 -> (虚拟前缀, handoff 根)；只枚举一层 worktree，共享扫描预算。"""
    root = Path(root) if root is not None else roots().get(col)
    if root is None:
        return
    yield "", root
    tree = _worktrees(col, root)
    if tree is None:
        return
    try:
        with os.scandir(tree) as entries:
            for entry in itertools.islice(entries, WORKTREE_LIMIT):
                if time.monotonic() >= getattr(_BUDGET, "deadline", float("inf")):
                    break
                handoff = _source(col, root, entry.name)
                if handoff and handoff.is_dir():
                    yield f"@worktree/{entry.name}/", handoff
    except OSError:
        return


def locate(col, rel):
    """栏目 + 已 unquote 的相对路径 -> 安全的真实文件路径（白名单扩展名、不逃出根）；不行返回 None。"""
    if col == "pinned":
        return _plugins().ask("docs.locate_pinned", rel, safe=True)
    root = roots().get(col)
    if root is None or not rel or "\0" in rel or any(p.startswith((".", "_")) for p in rel.split("/")):
        return None
    if rel.startswith("@worktree/"):
        parts = rel.split("/", 2)
        if len(parts) != 3:
            return None
        root, rel = _source(col, root, parts[1]), parts[2]
        if root is None or not root.is_dir():
            return None
    real = os.path.realpath(root / rel)
    if not real.startswith(_root_real(root) + os.sep) or not os.path.isfile(real):
        return None
    suffix = os.path.splitext(real)[1].lower()
    if suffix == ".md" and "/.local/handoff/" not in real:
        return None
    return real if suffix in TYPES else None


def split(path):
    """本地绝对路径 -> (栏目, 相对路径)；不在任何栏目根内返回 None。"""
    lexical, real = os.path.abspath(path), os.path.realpath(path)
    for col, root in roots().items():
        bases = {os.path.abspath(root) + os.sep, _root_real(root) + os.sep}
        if any(lexical.startswith(base) for base in bases):
            return (col, os.path.relpath(real, _root_real(root))) if _inside(real, root) else None
        tree = _worktrees(col, root)
        if tree is None:
            continue
        bases = {os.path.abspath(tree) + os.sep, _root_real(tree) + os.sep}
        base = next((base for base in bases if lexical.startswith(base)), None)
        if base is None:
            continue
        name = lexical[len(base):].split(os.sep)[0]
        handoff = _source(col, root, name)
        if handoff and _inside(real, handoff):
            return col, f"@worktree/{name}/" + os.path.relpath(real, _root_real(handoff))
        return None
    return None


def to_url(path):
    """本地绝对路径 -> /f/<栏目>/<相对路径>；不在任何栏目根内返回 None。"""
    s = split(path)
    return f"/f/{s[0]}/{quote(s[1])}" if s else None


def _scan(root, recursive):
    """-> [(相对路径, mtime)]，跳过 . 和 _ 开头的文件/目录。"""
    out, pending, remaining = [], [root], getattr(_BUDGET, "remaining", SCAN_LIMIT)
    base, now = _root_real(root) + os.sep, time.time()
    while pending and remaining > 0:
        if time.monotonic() >= getattr(_BUDGET, "deadline", float("inf")):
            break
        try:
            with os.scandir(pending.pop()) as entries:
                while remaining > 0 and time.monotonic() < getattr(_BUDGET, "deadline", float("inf")):
                    entry = next(entries, None)
                    if entry is None:
                        break
                    remaining -= 1
                    if entry.name.startswith((".", "_")):
                        continue
                    try:
                        if recursive and entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                        elif entry.name.lower().endswith((".html", ".md")) and entry.is_file() and stage_bar.is_page(entry.path) and os.path.realpath(entry.path).startswith(base):
                            mt = entry.stat().st_mtime
                            if stage_bar.recent_doc(entry.path, mt, now):
                                out.append((os.path.relpath(entry.path, root), mt))
                    except OSError:
                        continue
        except OSError:
            continue
    if hasattr(_BUDGET, "remaining"):
        _BUDGET.remaining = remaining
    return out


_STUCK = {}  # 栏目 -> 还卡着的读取线程（launchd 下没给「桌面」权限时 os.walk 会一直挂住）


def safe_scan(col, root, wait=3):
    """限时扫栏目 -> [(相对路径, mtime)]；目录不存在返回 []，超时或上次还卡着返回 None（调用方显示「读不到」）。"""
    root = Path(root)
    t = _STUCK.get(col)
    if t and t.is_alive():
        return None
    box = []
    def scan():
        out = []
        _BUDGET.deadline, _BUDGET.remaining = time.monotonic() + wait, SCAN_LIMIT
        try:
            for prefix, source in source_roots(col, root):
                if _BUDGET.remaining <= 0 or time.monotonic() >= _BUDGET.deadline:
                    break
                if source.is_dir():
                    before = _BUDGET.remaining
                    rows = _scan(source, col not in SHALLOW)[:before]
                    out.extend((prefix + rel, mt) for rel, mt in rows)
                    _BUDGET.remaining = min(_BUDGET.remaining, before - len(rows))
        except OSError:
            pass
        box.append(out)
    t = threading.Thread(target=scan, daemon=True)
    t.start()
    t.join(wait)
    if box:
        _STUCK.pop(col, None)
        return box[0]
    _STUCK[col] = t
    return None
