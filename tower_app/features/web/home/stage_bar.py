"""stage_bar.py — 任务卡里的横向步骤条 + 找该线最新讲解页。
阶段表与 tower_app/ledger/stages.py 一致（tests/test_stage_bar.py 校验两边同步）。"""
import html, json, os, re, time
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

FLOWS = {
    "改码": ["接单", "排查", "方案", "等批", "实现", "审核", "合并", "部署", "关闭"],
    "只读": ["接单", "调研", "出结果", "等批", "等回复", "关闭"],
}
ONLY_RO = set(FLOWS["只读"]) - set(FLOWS["改码"])


def _ts(s):
    try:
        return time.mktime(time.strptime(s, "%Y-%m-%dT%H:%M"))
    except (TypeError, ValueError):
        return None


def _stay(h):
    return f"已 {h // 24} 天" if h >= 48 else f"已 {h}h"


def bar(task, waiting=False, now=None):
    """-> 步骤条 HTML；没设过阶段返回空串。waiting=当前点标橙（在等人）；同阶段 ≥24h 标红字。"""
    stage = task.get("stage")
    flow = task.get("flow") if task.get("flow") in FLOWS else ("只读" if stage in ONLY_RO else "改码")
    if stage not in FLOWS[flow]:
        return ""
    i = FLOWS[flow].index(stage)
    since = _ts((task.get("stages") or [{}])[-1].get("at"))
    h = int(((now or time.time()) - since) // 3600) if since else 0
    cells = []
    for j, name in enumerate(FLOWS[flow]):
        cls = "d" if j < i else "" if j > i else ("w" if waiting else "c")
        stay = f'<b class="stay">{_stay(h)}</b>' if j == i and h >= 24 and stage != "关闭" else ""
        cells.append(f'<div class="st {cls}"><i></i>{html.escape(name)}{stay}</div>')
    return f'<div class="steps" title="{flow}线">{"".join(cells)}</div>'


DOC_DAYS = 60


def recent_doc(path, mt, now=None):
    """只筛 handoff 索引；不影响其它资料柜，也不限制文件直链。"""
    return ('/.local/handoff/' not in os.path.abspath(path)
            or mt >= (time.time() if now is None else now) - DOC_DAYS * 86400)


PAGE_MARK = re.compile(r"\ufeff?\s*<!--\s*讲解页\s*-->")
MD_H1 = re.compile(r"^#[ \t]+(.+?)[ \t#]*$", re.M)
_MARKS = {}


def is_page(path):
    """讲解页文件：.html/.htm，或第一行是 `<!-- 讲解页 -->` 的 .md（同目录交接书、任务书正文提到这串也不算）；按 (mtime, size) 缓存。"""
    low = str(path).lower()
    if low.endswith((".html", ".htm")):
        return True
    if not low.endswith(".md"):
        return False
    try:
        st = os.stat(path)
        key = st.st_mtime_ns, st.st_size
        hit = _MARKS.get(path)
        if not hit or hit[0] != key:
            if len(_MARKS) > 8192:
                _MARKS.clear()
            with open(path, encoding="utf-8", errors="replace") as f:
                hit = _MARKS[path] = (key, bool(PAGE_MARK.match(f.read(256))))
        return hit[1]
    except OSError:
        return False


def md_title(text):
    """md 首个 `# 标题`；没有返回空串。"""
    m = MD_H1.search(text)
    return m[1].strip() if m else ""

_LS = {}  # 目录 -> (目录 mtime_ns, 文件名)：新增/删除时刷新，文件自己的 mtime 每次现取
DOC_GRACE = 180  # 页面可能先于台账创建，留 3 分钟容差
_TASKS = None
_TITLES = {}


def _doc_names(directory):
    mt = os.stat(directory).st_mtime_ns
    hit = _LS.get(directory)
    if not hit or hit[0] != mt:
        hit = _LS[directory] = (mt, [n for n in os.listdir(directory) if n.endswith(".html") or n.endswith(".md") and is_page(os.path.join(directory, n))])
    return hit[1]


def _repo(task):
    return (task.get("repo") or "").split("/.claude/worktrees/")[0]


def _tokens(task):
    return _token_ids(str(task.get("id")), task.get("pane_name") or task.get("title") or "")


@lru_cache(maxsize=2048)
def _token_ids(task_id, name):
    m = re.match(r"#([A-Za-z0-9]+)\s", name)
    return frozenset((task_id, m[1])) if m else frozenset((task_id,))


def _identity(task):
    return str(task.get("id")), os.path.normpath(_repo(task)), task.get("created")


def _doc_tasks(task):
    """调用时取台账路径；按文件状态缓存，保留已关的同号任务供归属判断。"""
    global _TASKS
    root = str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0]
    path = Path(os.environ.get("TOWER_TASKS_FILE") or Path(root) / ".local/tasks.json")
    try:
        stat = path.stat()
        key = str(path), stat.st_mtime_ns, stat.st_size
        if not _TASKS or _TASKS[0] != key:
            rows = json.loads(path.read_text(encoding="utf-8")).get("tasks", [])
            groups = {}
            for t in rows if isinstance(rows, list) else []:
                if isinstance(t, dict) and (born := _ts(t.get("created"))) is not None:
                    groups.setdefault(_identity(t)[:2], []).append((t, born, _ts(t.get("updated"))))
            _TASKS = (key, groups)
        groups = _TASKS[1]
    except (OSError, ValueError, AttributeError):
        groups = {}
    identity = _identity(task)
    tokens = _tokens(task)
    if tokens == {str(task.get("id"))}:
        rows = groups.get(identity[:2], [])
    else:
        rows = [row for group in groups.values() for row in group
                if _repo(row[0]) == _repo(task)]
    peers = [row for row in rows if _identity(row[0]) != identity]
    born = _ts(task.get("created"))
    return ([(task, born, _ts(task.get("updated")))] if born is not None else []) + peers


DONE_RE = re.compile(r"<!--\s*(?:status\s*:\s*done|已完成)\s*-->", re.I)


def _head_meta(path, metadata):
    """读文件头一次，缓存 (标题, 是否打了完成标记)。标记格式：<!-- status: done -->"""
    key = metadata.get("mtime_ns", metadata["mt"]), metadata.get("size")
    hit = _TITLES.get(path)
    if not hit or hit[0] != key:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                head = f.read(16000)
            if str(path).lower().endswith(".md"):
                text = md_title(head)
            else:
                title = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
                text = html.unescape(re.sub(r"<[^>]+>", "", title[1])) if title else ""
            done = bool(DONE_RE.search(head))
        except OSError:
            text, done = "", False
        hit = _TITLES[path] = (key, text, done)
    return hit[1], hit[2]


def _page_title(path, metadata):
    if "page" in metadata:
        return metadata["page"]
    return re.sub(r"^#[A-Za-z0-9]+\s*", "", Path(path).stem) + " " + _head_meta(path, metadata)[0]


def page_done(path, metadata):
    """讲解页是否已打完成标记（<!-- status: done -->）。"""
    return _head_meta(path, metadata)[1]


@lru_cache(maxsize=2048)
def _title_score(title, page):
    """单号、标题首词（通常是客户/项目）优先，再比至少 3 字的标题片段。"""
    codes = lambda s: {x for x in re.findall(r"[a-z0-9]{6,}", s.casefold()) if any(c.isdigit() for c in x)}
    order = bool(codes(title) & codes(page))
    clean = lambda s: re.sub(r"[\W_]+", "", s.casefold())
    a, b = clean(title), clean(page)
    first = clean(title.split()[0]) if title.split() else ""
    leading = len(first) >= 2 and first in b
    size = SequenceMatcher(None, a, b, autojunk=False).find_longest_match().size
    if size < 3:
        size = 2 if any(re.fullmatch(r"[\u4e00-\u9fff]{2}", w) and w in page for w in title.split()) else 0
    return order, leading, size


def _doc_owner(path, metadata, task, peers):
    mt = metadata["mt"]
    token = re.match(r"#([A-Za-z0-9]+)\s", Path(path).name)
    if token and token[1] == str(task.get("id")):
        peers = [row for row in peers if token[1] in _tokens(row[0])]
    candidates = [(t, born) for t, born, end in peers if born <= mt
                  and (t.get("state") != "closed" or end is not None and mt <= end + DOC_GRACE)]
    if not candidates:
        # 台账登记可能晚于页面生成；仅无其他归属候选时保留开线前的容差。
        born = _ts(task.get("created"))
        return task if born - DOC_GRACE <= mt < born else None
    if len(candidates) == 1:
        return candidates[0][0]
    page = _page_title(path, metadata)
    return max(candidates, key=lambda pair: (_title_score(pair[0].get("title") or "", page), pair[1]))[0]


def doc_paths(task, paths=None, metadata=None):
    """同号页面按单号/标题和任务时间窗归属；可传入扫描快照，避免重复扫描或 stat。"""
    repo = _repo(task)
    if not repo or not task.get("id"):
        return []
    born = _ts(task.get("created"))
    peers = _doc_tasks(task) if born is not None else []
    if paths is None:
        # 步骤条也按 worktree 优先、主仓库回退；资料面板始终传入自己的 Catalog。
        for root in dict.fromkeys((task["repo"], repo)):
            directory = os.path.join(root, ".local", "handoff")
            try:
                candidates = [os.path.join(directory, n) for n in _doc_names(directory)
                              if any(n.startswith(f"#{token} ") for token in _tokens(task))]
            except OSError:
                continue
            found = doc_paths(task, candidates)
            if found:
                return found
        return []
    found = []
    for path in paths:
        try:
            if metadata is None:
                stat = os.stat(path)
                if not os.path.isfile(path):
                    continue
                data = dict(mt=stat.st_mtime, mtime_ns=stat.st_mtime_ns, size=stat.st_size)
            else:
                data = metadata.get(path)
                if not data:
                    continue
            if not recent_doc(path, data["mt"]):
                continue
            owner = _doc_owner(path, data, task, peers) if born is not None else task
            if owner is not None and _identity(owner) == _identity(task):
                found.append(path)
        except OSError:
            continue
    return found


def doc(task):
    """共享匹配规则下最新的讲解页；没有返回 None。"""
    hits = doc_paths(task)
    return str(Path(max(hits, key=os.path.getmtime))) if hits else None


CSS = """
.steps{display:flex;align-items:flex-start;margin-top:8px}
.st{flex:1;min-width:0;text-align:center;font-size:10px;line-height:1.3;color:var(--faint);position:relative;white-space:nowrap}
.st::before{content:"";position:absolute;top:4px;left:-50%;width:100%;height:2px;background:var(--line)}
.st:first-child::before{display:none}
.st i{display:block;width:10px;height:10px;border-radius:50%;margin:0 auto 2px;background:var(--card);
border:2px solid var(--line);position:relative;z-index:1}
.st.d i{background:var(--run);border-color:var(--run)}.st.d::before,.st.c::before,.st.w::before{background:var(--run)}
.st.c i{background:var(--acc);border-color:var(--acc)}.st.c{color:var(--acc);font-weight:600}
.st.w i{background:var(--wait);border-color:var(--wait)}.st.w{color:var(--wait);font-weight:600}
.stay{display:block;color:var(--old);font-weight:600}
"""
