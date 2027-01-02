"""rewind_screen.py — 读 pi（1.5.2）的 /tree 全屏面板屏幕，纯文本解析 + 发键/读屏。

样本 /tmp/rewind-probe/samples/pi-*.txt（实测），面板形状：
  Session Tree
  ↑/↓ move · ←/→ page · ... · Type to search:
  ────────
  • [system]
  • user: ...
› • user: ...            <- 光标行前缀 `› `（纯文本可见，不依赖 ANSI）
  • assistant: ...
  (4/7)                  <- 光标第几条/共几条
确认框（第二步）：
  Summarize branch?
  → No summary
    Summarize
    Summarize with custom prompt
"""
import re
import subprocess
import time

from tower_app.features.web.core.mirror_approve import read_screen
from tower_plugins.ai_pi.rewind_history import match

TREE = "Session Tree"
SUMMARY = "Summarize branch?"
NO_SUMMARY = "No summary"
NAVIGATED = "Navigated to selected point"
SEARCH = "Type to search:"
OPTS = (NO_SUMMARY, "Summarize", "Summarize with custom prompt")
DECOR = "│├└⊞⊟─ "
COUNT = re.compile(r"\(\s*(\d+)\s*/\s*(\d+)\s*\)\s*$")
RULE = re.compile(r"^\s*─{8,}\s*$")


def read(pid):
    return read_screen(pid)


def keys(pid, *ks):
    try:
        return subprocess.run(["herdr", "pane", "send-keys", pid, *ks], capture_output=True, text=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def type_text(pid, text):
    try:
        return subprocess.run(["herdr", "pane", "send-text", pid, text], capture_output=True, text=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def region(screen):
    """树面板中「Session Tree 之后、`(n/m)` 之前」的行；不在树面板返回 None。"""
    ls = (screen or "").splitlines()
    try:
        start = next(i for i, ln in enumerate(ls) if ln.strip() == TREE)
    except StopIteration:
        return None
    rest = ls[start + 1:]
    end = next((i for i, ln in enumerate(rest) if COUNT.search(ln)), len(rest))
    return rest[:end]


def rows(screen):
    """-> [{"sel","text"}] 面板里可见的节点行（屏幕顺序）；不在树面板返回 None。"""
    body = region(screen)
    if body is None:
        return None
    out = []
    for ln in body:
        if not ln.strip() or "move ·" in ln or ln.strip().startswith(SEARCH):
            continue
        sel = ln.lstrip().startswith("›")
        t = (ln.lstrip()[1:] if sel else ln).strip().lstrip(DECOR).strip()
        if t.startswith("• "):
            t = t[2:].strip()
        if t:
            out.append({"sel": sel, "text": t})
    return out or None


def browsing(screen):
    return bool(rows(screen))


def search_box(screen):
    """树面板底部有没有 `Type to search:` 这一行（有就能用原生筛选定位屏外条目）。"""
    return any(ln.strip().startswith(SEARCH) for ln in (screen or "").splitlines())


def search_query(screen):
    """搜索框里已输入的词；没在树面板或没这一行返回 None（区别于「输入框是空的」的 ""）。"""
    if not search_box(screen):
        return None
    for ln in (screen or "").splitlines():
        t = ln.strip()
        if t.startswith(SEARCH):
            return t[len(SEARCH):].strip()
    return None



def total(screen):
    for ln in reversed((screen or "").splitlines()):
        m = COUNT.search(ln)
        if m:
            return int(m.group(2))
    return 0


def summary_box(screen):
    """-> {"opts":[{"t","sel"}]}；`Summarize branch?` 框不在屏上返回 None。"""
    ls = [ln.strip() for ln in (screen or "").splitlines()]
    if SUMMARY not in ls:
        return None
    opts = []
    for ln in ls[ls.index(SUMMARY) + 1:]:
        if not ln:
            continue
        sel = ln.startswith("→")
        t = ln.lstrip("→").strip()
        if t in OPTS:
            opts.append({"t": t, "sel": sel})
        elif opts:
            break
    return {"opts": opts} if len(opts) >= 2 else None


def composer(screen):
    """空闲时底部输入框内容（最后两条横线之间）；面板/确认框开着、或认不出边框返回 None。"""
    if TREE in (screen or "") or SUMMARY in (screen or ""):
        return None
    ls = (screen or "").splitlines()
    idx = [i for i, ln in enumerate(ls) if RULE.match(ln)]
    if len(idx) < 2:
        return None
    return "\n".join(ln.strip() for ln in ls[idx[-2] + 1:idx[-1]]).strip()


def slug_seen(screen):
    """/tree 的 slash 补全列表里出现菜单项（还没进面板）。"""
    return any("Navigate session tree" in ln for ln in (screen or "").splitlines())


def map_rows(rows_, chain):
    """屏上每行 -> 当前分支里唯一匹配的条目；认不出或歧义给 None。"""
    return [match(r["text"], chain) for r in rows_]


def cursor(rows_):
    return next((i for i, r in enumerate(rows_ or []) if r["sel"]), None)


# ── 树面板上的屏幕操作：移光标 / 原生筛选 / 清筛选 ────────────────────────────────
# 这些都是「按键 + 逐次读屏复核」，不含业务判定（该回退哪条、要不要回退）。
MAX_MOVES = 64


def wait_on(pid, pred, tries=6, gap=0.35):
    """轮询读屏直到 pred(screen) 成立；返回命中的那张屏，超时 None。"""
    for _ in range(tries):
        screen = read(pid)
        if pred(screen):
            return screen
        time.sleep(gap)
    return None


def on_row(pid, shown):
    """Enter 之前再读一次屏：光标必须确实停在 shown 那一行。返回 None 表示在，否则中文原因。"""
    rs = rows(read(pid))
    if not rs:
        return "会话退出了 Session Tree，没有确认"
    i = cursor(rs)
    if i is None:
        return "树里看不到光标，没有继续"
    if rs[i]["text"] != shown:
        return "光标没停在选中的那条消息上，已取消，请到终端核对"
    return None


def move_to(pid, shown, max_moves=MAX_MOVES):
    """按**目标身份**（行文本）逐格移动，每步读屏核对；到位返回 None，否则中文原因。

    不按可见行索引走：面板只渲染可见行，方向键一滚，同一索引就指向别条记录。
    索引只用来决定按 up 还是 down，「到位」一律判光标行文本 == 目标身份。
    目标本来就不在这一屏 -> 直接返回原因，翻页语义没有真样本复核，不猜。
    """
    for _ in range(max_moves):
        rs = rows(read(pid))
        if not rs:
            return "会话退出了 Session Tree，没有确认"
        sel = cursor(rs)
        if sel is None:
            return "树里看不到光标，没有继续"
        if rs[sel]["text"] == shown:
            return None
        want = next((i for i, r in enumerate(rs) if r["text"] == shown), None)
        if want is None:
            return "树里看不到这条消息（可能已滚出这一屏），没有确认，请到终端用 /tree 处理"
        if not keys(pid, "up" if want < sel else "down"):
            return "发送失败"
        time.sleep(0.2)
    return "移动次数过多，没有到位"


def search_shown(qv, q):
    """屏上读到的搜索词 qv 是否就是我们要的 q。

    pi 用 `truncateToWidth` 渲染这一行，词太长会被截成**前缀 + ASCII 三个点**（不是单个 …）。
    所以只认三种情况：完全相等；合法截断（`...` 结尾、前缀 ≥8 字且是 q 的前缀）；其余一律不认。
    短前缀（<8）不认，避免把别的词当成自己的。
    两类入参都可能不是字符串：`search_query` 在「不在树面板/没这一行」时给 None，
    `ph.query` 认不出可搜文本时也给 None —— 一律 False，不抛异常。
    """
    if not isinstance(qv, str) or not isinstance(q, str) or not q.strip():
        return False
    if qv == q:
        return True
    head = qv[:-3].strip() if qv.endswith("...") else ""
    return bool(head) and len(head) >= 8 and q.startswith(head)


def type_search(pid, q):
    """把搜索词打进 pi 的 `Type to search:`，并等到屏上真的出现这个词。返回 None 表示已生效。"""
    if not type_text(pid, q):
        return "发送搜索词失败，没有定位"
    if wait_on(pid, lambda s: search_shown(search_query(s), q), 4):
        return None
    # 词可能已经进到 pi 里、只是没刷到屏上：照样按「已打过词」清一遍，别留过滤态
    drop_search(pid, forced=True)
    return "pi 没有接受搜索词（Type to search 里没看到），没有定位"


def drop_search(pid, forced=False):
    """清掉 pi 的搜索态：有 query 时第一下 esc 只清 query（tree-selector.js::cancel）。

    forced=True 表示**本次确实打过搜索词**：这时「屏上读不到词」不能当成没有搜索态
    （读屏可能落后），仍然发一次 esc。
    但 forced **只允许在可信的 Session Tree 帧里生效**：每轮先读屏，认不出是树面板
    （`search_query` 给 None）就一个键都不发 —— q=None 也可能是用户已经退出 Tree、
    或当前是别的菜单，这时盲发 esc 等于跨菜单乱按键。确认框的退出由 `leave` 自己判定。
    """
    sent_any = False
    for _ in range(2):
        screen = read(pid)
        q = search_query(screen)
        if q is None:  # 不是可信的树面板帧：不发键
            return sent_any
        if not forced and q == "":
            return True
        if not keys(pid, "esc"):
            return False
        sent_any = True
        time.sleep(0.2)
        forced = False
        if search_query(read(pid)) in (None, ""):
            return True
    return sent_any and search_query(read(pid)) in (None, "")


def leave(pid, tries=2):
    """退出树面板/确认框：**每次 Esc 前都读屏确认还在**，已经退出就停手，不盲追加键。

    先清搜索词（有 query 时那一下 esc 只清词、人还留在 Session Tree），再核一遍屏确认，
    还在才发第二次 esc。认不出是什么菜单（既不是树也不是确认框）时什么都不发。
    返回 None = 该发的都发了（或本来就不开着），"发送失败" = 发键本身失败。
    """
    drop_search(pid)
    for _ in range(tries):
        screen = read(pid)
        if not (browsing(screen) or summary_box(screen)):
            return None
        if not keys(pid, "esc"):
            return "发送失败"
        time.sleep(0.2)
    return None
