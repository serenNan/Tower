"""mirror_tools_html.py — 执行过程一行摘要 / 工具明细 / 小 diff 的服务端渲染。
数据来自 mirror_tools（文字已过 mask，这里只做 html 转义）。展开状态由前端按 data-k 存 sessionStorage。"""
import hashlib, html, json, re

import tower_app.features.web.chat.mirror_img as mirror_img
import tower_app.features.web.chat.mirror_hl as hl
import tower_app.features.web.chat.mirror_tree as mirror_tree
from tower_app.features.web.core.mirror_mask import display
from tower_app.features.web.chat.mirror_tools import ARG
from tower_app.features.web.chat.mirror_content import public_tool

E = html.escape
MINI_ROWS = 6
PRIVATE_CMD = re.compile(r"password|passwd|pwd|secret|token|credential|account\.(?:txt|json)|\.env\b|账密|账号", re.I)
NOISE = re.compile(r"(?:\d{4}-\d{2}-\d{2}[T ])?\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?|\[exited with code \d+\]")
TODO_BOX = '<div class="todo" id="todo" hidden></div>'
SHEETS = '<div class="rail" id="rail" hidden></div><div class="sht files" id="shf"></div><div class="sht diff" id="shd"></div>'
ICON = {"read": '<path d="M4 4h10l4 4v12H4z M14 4v4h4"/>', "grep": '<circle cx="10" cy="10" r="6"/><path d="M15 15l5 5"/>',
        "glob": '<path d="M3 7h7l2 2h9v10H3z"/>', "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/>', "write": '<path d="M5 3h9l5 5v13H5z M12 11v6 M9 14h6"/>',
        "bash": '<path d="M4 6l6 6-6 6 M12 18h8"/>', "todo": '<path d="M4 6h3 M4 12h3 M4 18h3 M10 6h10 M10 12h10 M10 18h10"/>',
        "tree": '<path d="M6 3v12 M6 15a3 3 0 1 0 6 0V9a3 3 0 1 1 6 0"/>',
        "stack": '<path d="M4 8l8-4 8 4-8 4z M4 12l8 4 8-4 M4 16l8 4 8-4"/>', "web": '<circle cx="12" cy="12" r="8"/><path d="M4 12h16 M12 4c3 3 3 13 0 16 M12 4c-3 3-3 13 0 16"/>',
        "codemode": '<path d="M8 6l-4 6 4 6 M16 6l4 6-4 6"/>',
        "other": '<path d="M12 4v16 M4 12h16"/>'}
VERB = {"read": "读取", "grep": "搜索", "glob": "查找", "edit": "编辑", "write": "新建", "bash": "运行", "todo": "更新任务清单", "web": "联网", "tree": "worktree",
        "codemode": "调工具", "other": "调用"}
CHEV = '<span class="chev"></span>'
META = {"run": "进行中", "wait": "待确认", "err": "失败"}


def ic(k):
    return f'<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{ICON[k]}</svg>'


def num(a, d):
    return f'<span class="num"><span class="a">+{a}</span>' + (f'<span class="d">−{d}</span>' if d else "") + "</span>"


def rows(hunks):
    """hunks -> [(符号, 文字, 行号, 词级区间)]；加行和上下文用新行号，删行用旧行号；没有行号（os/ns 都是 0）留空。"""
    out = []
    for h in hunks:
        o, n, has = h["os"], h["ns"], bool(h["os"] or h["ns"])
        for c, s, *r in h["lines"]:
            out.append((c, s, ((o if c == "-" else n) if has else ""), r[0] if r else []))
            o += c != "+"
            n += c != "-"
    return out


def dedent(rs):
    k = min((len(s) - len(s.lstrip()) for _, s, _, _ in rs if s.strip()), default=0)
    return [(c, s[k:], n, r, k) for c, s, n, r in rs]


def mini(t):
    d = t["diff"]
    rs, lim, lang = rows(d["hunks"]), MINI_ROWS, hl.lang_of(d["file"])
    body = "".join(f'<div class="r {"p" if c == "+" else "m" if c == "-" else ""}"><i>{n}</i><s>{"" if c == " " else c}</s><span>{hl.render(s, r, k, lang)}</span></div>'
                   for c, s, n, r, k in dedent(rs[:lim]))
    more = f'<button type="button" class="dmore" data-f="{E(d["file"])}">还有 {len(rs) - lim} 行 · 看完整 diff</button>' if len(rs) > lim else ""
    return f'<div class="md">{body}{more}</div>'


def detail(t, full=False):
    o = t.get("out")
    if not o or (t["kind"] == "read" and t["status"] != "err"):
        return ""
    gap = o["total"] - len(o["head"]) - len(o["tail"])
    sample = o["head"] + ([f"…（中间省略 {gap} 行）"] if gap > 0 else []) + o["tail"]
    tail = t["status"] == "err"  # 失败看结尾（结论在最后），其余看开头
    short = (o["head"] + o["tail"])[-4:] if tail else o["head"][:4]
    cmd = f'<div class="cmd">$ <b>{E(t["arg"])}</b></div>' if t["kind"] == "bash" else ""
    ft = (f'<div class="ft"><span>共 {o["total"]} 行，显示{"末" if tail else "前"} {len(short)} 行</span><button type="button" data-all>显示全部</button></div>'
          if len(sample) > len(short) else "")
    if full:
        ft = ft.replace("显示全部", "显示采样") + '<div class="ft">输出摘要 · 可查看完整输出</div>'
    return f'<div class="det">{cmd}<pre class="s">{E(chr(10).join(short))}</pre><pre class="f">{E(chr(10).join(sample))}</pre>{ft}</div>'


def verb(t):
    return "写入" if t["kind"] == "write" and t.get("diff") and not t["diff"]["isNew"] else VERB[t["kind"]]


def obj(t):
    k = t["kind"]
    return (t.get("desc") or t["arg"]) if k == "bash" else "" if k == "todo" else t["arg"].replace("\\", "/").rsplit("/", 1)[-1] if k in ("read", "edit", "write") else t["arg"]


def meta(t, st):
    d, o = t.get("diff"), t.get("out")
    if st in META:
        return META[st]
    if d:
        return num(d["add"], d["del"])
    if t["kind"] == "read" and o:
        return f'{o["total"]} 行'
    if t["kind"] in ("grep", "glob") and o:
        return f'{o["total"]} 处'
    return E(t["arg"]) if t["kind"] == "todo" else ""


def tool(t, wait=False, full=False):
    st = "wait" if wait and t["status"] == "run" else t["status"]
    full = full and public_tool(t.get("name"))
    body = mini(t) if t.get("diff") else detail(t, full)
    open_ = st == "err" or bool(t.get("diff"))
    m, chev = meta(t, st), (CHEV if body else "")
    content = ' data-content-input="1" data-content-output="1"' if full and public_tool(t.get("name")) else ""
    return (f'<div class="t{" err" if st == "err" else ""}{" open" if open_ else ""}" data-k="{E(t["id"])}"{content}>'
            f'<button type="button" class="tl"{" data-tog" if body else ""}>{ic(t["kind"])}<span class="v">{verb(t)}</span>'
            f'<span class="o">{E(obj(t))}</span><span class="m {st}">{m}</span>{chev}</button>{body}</div>')


def summary(tools):
    """工具组的一行摘要（HTML）：跑了 N 条命令 · 读了 N 个文件 · 改了 a.py +12 −3 · N 条失败。"""
    by = {}
    for t in tools:
        by.setdefault({"grep": "search", "glob": "search", "edit": "edit", "write": "edit"}.get(t["kind"], t["kind"]), []).append(t)
    parts = []
    for k, ts in by.items():
        n = len(ts)
        if k == "bash":
            parts.append(f"跑了 {n} 条命令")
        elif k == "read":
            parts.append(f"读了 {n} 个文件")
        elif k == "search":
            parts.append(f"搜了 {n} 次")
        elif k == "edit":
            names = list(dict.fromkeys(obj(t) for t in ts))
            ds = [t["diff"] for t in ts if t.get("diff")]
            nums = " " + num(sum(d["add"] for d in ds), sum(d["del"] for d in ds)) if ds else ""
            who = E("、".join(names)) if len(names) <= 2 else f"{len(names)} 个文件"
            parts.append(f"改了 {who}{nums}")
        elif k == "tree":
            parts.append("、".join(dict.fromkeys(mirror_tree.describe(t)[0] + " worktree" for t in ts)))
        elif k == "todo":
            parts.append("更新任务清单")
        else:
            parts.append(f"{VERB.get(k, '调用')} {n} 次")
    bad = sum(t["status"] == "err" for t in tools)
    return " · ".join(parts) + (f' · <span class="bad">{bad} 条失败</span>' if bad else "")


def edit_block(t):
    """终端式改动块：「改了 文件」+「加了 N 行，删了 M 行」+ 小 diff。
    本页所有消费者都走原文展示，hidden 分支保留仅为兼容旧数据（不再可达说明文案）。"""
    d = t["diff"]
    verb_ = "新建" if d["isNew"] else "改了"
    cnt = f"新建 {d['add']} 行" if d["isNew"] else "，".join(x for x in (f"加了 {d['add']} 行" if d["add"] else "", f"删了 {d['del']} 行" if d["del"] else "") if x)
    sub = f'<div class="es">{cnt}</div>' if cnt else ""
    return f'<div class="eb"><div class="eh"><b>{verb_}</b> {E(obj(t))}</div>{sub}{mini(t)}</div>'


def tree_block(t):
    """进入 / 退出 worktree：「● 进入 worktree 名」+「⎿ 分支 · 目录」，样式和改动块一样。"""
    verb_, what, sub = mirror_tree.describe(t)
    note = f'<div class="es">{E(sub)}</div>' if sub else ""
    return f'<div class="eb"><div class="eh"><b>{verb_}</b> {E(what)}</div>{note}</div>'


MARK = {"completed": "☒", "in_progress": "◼", "pending": "☐"}


def todo_block(t):
    """任务清单：「● 更新任务清单 已完成/总数」+ 每项一行 ☒ 完成 / ◼ 进行中 / ☐ 待办（和终端一样）。"""
    its = t["todos"]
    rows = "".join(f'<div class="td {i["s"]}"><i>{MARK[i["s"]]}</i><span>{E(i["c"])}</span></div>' for i in its)
    done = sum(i["s"] == "completed" for i in its)
    return f'<div class="eb"><div class="eh"><b>更新任务清单</b> {done}/{len(its)}</div><div class="tdl">{rows}</div></div>'


def preview(tools):
    """最多两条 Bash 输出短预览；沿用遮码，敏感或可能截断的命令与 Read 工具不预览。"""
    lines = []
    for t in tools:
        arg = t.get("arg") or ""
        if t["kind"] != "bash" or len(arg) >= ARG or PRIVATE_CMD.search(arg):
            continue
        out = t.get("out") or {}
        text = next((s.strip() for s in out.get("head", []) + out.get("tail", [])
                     if s.strip() and not NOISE.fullmatch(s.strip())), "")
        if not text:
            continue
        text = " ".join(display(text).split())
        lines.append(f'<div class="es output-preview">{E(text[:119] + "…" if len(text) > 120 else text)}</div>')
        if len(lines) == 2:
            break
    return "".join(lines)


def failure_reason(entry):
    fallback = {'bash': '命令执行失败', 'read': '读取文件失败', 'edit': '编辑文件失败',
                'write': '写入文件失败', 'web': '网络请求失败'}.get(entry['kind'], '工具调用失败')
    if PRIVATE_CMD.search(entry.get('arg') or ''):
        return fallback
    output = entry.get('out') or {}
    sample = '\n'.join(output.get('head', []) + output.get('tail', [])).lower()
    if match := re.search(r'(?:eaddrinuse|address already in use)[^\n]*?(?::|port\s+)(\d{1,5})\b', sample):
        if 0 < int(match[1]) <= 65535:
            return f'启动失败：端口 {match[1]} 已被占用'
    for pattern, reason in ((r'eaddrinuse|address already in use', '启动失败：端口已被占用'),
                            (r'permission denied|eacces|权限不足', '操作失败：权限不足'),
                            (r'command not found|命令未找到', '执行失败：找不到命令'),
                            (r'no such file or directory|enoent', '操作失败：文件或目录不存在'),
                            (r'timed out|etimedout|超时', '操作超时'),
                            (r'connection refused|econnrefused', '连接失败：服务拒绝连接'),
                            (r'no space left on device|enospc', '写入失败：磁盘空间不足')):
        if re.search(pattern, sample):
            return reason
    return fallback


def group(tools, key, last, wait, full=False):
    """所有工具段共用摘要；只有待确认默认展开（失败只标红），last 留作调用兼容。"""
    err = any(t["status"] == "err" for t in tools)
    chips = summary(tools)
    target = f'<span class="to"> {E(obj(tools[0]))}</span>' if len(tools) == 1 and tools[0]["kind"] not in ("edit", "write") else ""
    st = "err" if err else "wait" if wait else "run" if any(t["status"] == "run" for t in tools) else ""
    phase = f'<span class="phase">{META[st]}</span>' if st in ("run", "wait") else ""  # 失败已写在摘要里（N 条失败）
    lastodo = next((t for t in reversed(tools) if t["kind"] == "todo" and t.get("todos")), None)  # 同一组里清单只露最后一次，前面的是旧快照
    shown = [t for t in tools if t.get("diff") or t["kind"] == "tree" or t is lastodo]
    body = "".join(tool(t, wait and i == len(tools) - 1, full) for i, t in enumerate(tools) if t not in shown)
    edits = "".join(edit_block(t) if t.get("diff") else tree_block(t) if t["kind"] == "tree" else todo_block(t) for t in shown)  # 改文件的小 diff 默认露出，不收进折叠体
    outcomes = [(entry.get('operation', ''), failure_reason(entry) if entry['status'] == 'err' else '')
                for entry in tools if entry['status'] == 'err' or (entry['status'] == 'ok' and entry.get('operation'))]
    brief = f' data-outcomes="{E(json.dumps(outcomes, ensure_ascii=False))}"' if outcomes else ''
    return (f'<div class="tc grp{" err" if err else ""}{" open" if wait else ""}" data-k="g:{key}"{brief}>'
            f'<button type="button" class="tsum" data-tog>{CHEV}<span class="sumi">{chips}{target}</span>{phase}</button>'
            f'{preview(tools)}{edits}<div class="body">{body}</div></div>')


def item(m, last=False, wait=False, full=False):
    """role 'tools' 条目（who=[tool]）-> (id, html)；data-v 是内容指纹，变了前端整块替换（工具从「进行中」变成功等）。"""
    tools, bid = m[1], mirror_img.bid(m[0], m[2], m[3])
    inner = group(tools, bid, last, wait, full)
    return bid, f'<div class="b tg" data-id="{bid}" data-v="{hashlib.sha1(inner.encode()).hexdigest()[:8]}">{inner}</div>'
