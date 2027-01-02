"""机器状态的应用归类与 Chrome 调查：纯函数，不跑命令、不读盘（进程树、台账标签由慢档传入）。"""
import json
import os
import re
from pathlib import Path

import tower_app.features.web.core.mirror_docs as docs

# (显示名, 命令行里的路径特征)；按应用汇总，免得 Chrome/飞书被 Helper 名拆散。
APPS = (('Chrome', ('Google Chrome', 'Chromium', 'chrome-headless-shell')), ('飞书', ('/Lark.app/', '/Feishu.app/')),
        ('WebKit 网页进程', ('com.apple.WebKit.',)), ('微信', ('/WeChat.app/',)))
TEST_MARKS = ('Google Chrome for Testing', 'ms-playwright', '.playwright/', 'chrome-headless-shell', 'Chromium')
TMP_DIRS = ('/private/tmp/', '/tmp/', '/var/folders/', '/private/var/folders/')
# 只认命令行开头就是浏览器本体（排除 Helper、crashpad、参数里恰好带浏览器路径的别的进程）
_ROOT_RE = re.compile(r'^/(?:(?! /).)*?/Contents/MacOS/(?:Google Chrome(?: Beta| for Testing)?|Chromium)(?=$| (?!(?:Beta )?Helper))|^/(?:(?! /).)*?/chrome-headless-shell(?=$| )')
_PS_RE = re.compile(r'^\s*(\d+)\s+(\d+)\s+((?:\d+-)?[\d:]+)\s+(\S+)\s+(.*)$', re.M)
_TEST_RUN_RE = re.compile(r'(?:(?:\S*/)?[Pp]ython[\d.]*\s+(?:-[XW]\s+\S+\s+|-(?![mcXW]\b)\S+\s+)*(?:-m\s+)?)?(?:\S*/)?(pytest|unittest)(?=\s|$)')
INTERPRETER_RE = re.compile(r'/Python\d*\.framework/|\.app/Contents/Developer/')  # 套在 .app 里的脚本解释器和开发工具，不是应用
_UUID_RE = re.compile(r'/claude-\d+/[^/\s]+/([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/')
LABELS = {'main': '你的 Chrome', 'profile': '独立资料夹 Chrome', 'agent': '自动化 Chrome', 'test': '测试浏览器'}
DETAILS = {'main': '日常浏览器', 'profile': '独立资料夹打开的浏览器', 'agent': '自动化浏览器', 'test': '测试浏览器'}


def app_name(cmd):
    for name, marks in APPS:
        if any(mark in cmd for mark in marks):
            return name
    return None


BROWSER_BUNDLES = frozenset({'Google Chrome.app', 'Google Chrome Beta.app', 'Google Chrome for Testing.app', 'Chromium.app'})


def is_browser_root(cmd):
    """浏览器主进程：Chrome/Chromium 可执行文件本身，不是 --type= 子进程或 crashpad。"""
    return ('Chrom' in cmd or 'chrome-' in cmd) and '--type=' not in cmd and bool(_ROOT_RE.search(cmd))


def chrome_kind(cmd):
    """main=你自己开的；profile=带独立 --user-data-dir 资料夹的；agent=带调试通道或临时目录资料夹；test=Playwright/测试版浏览器。"""
    if any(mark in cmd for mark in TEST_MARKS):
        return 'test'
    data_dir = re.search(r'--user-data-dir=(\S+)', cmd)
    if '--remote-debugging-p' in cmd or (data_dir and data_dir[1].startswith(TMP_DIRS)):
        return 'agent'
    if data_dir:
        return 'profile'
    return 'main'


def children(tree):
    kids = {}
    for pid, (ppid, _) in tree.items():
        kids.setdefault(ppid, []).append(pid)
    return kids


def family(kids, root):
    """root 及其全部子孙。"""
    out, stack = {root}, [root]
    while stack:
        for child in kids.get(stack.pop(), ()):
            if child not in out:
                out.add(child)
                stack.append(child)
    return out


def _owner(pid, tree, args):
    """沿父进程链找 agent 临时目录里的会话 uuid。"""
    seen = set()
    while pid in tree and pid not in seen and pid > 1:
        seen.add(pid)
        match = _UUID_RE.search(args.get(pid, ''))
        if match:
            return match[1]
        pid = tree[pid][0]
    return None


def test_runner(cmd):
    """真的在执行测试时返回 pytest 或 unittest；参数、路径里提到它的脚本、会话和外层 shell 都不算。"""
    m = 'test' in cmd and _TEST_RUN_RE.match(cmd)
    return m.group(1) if m else ''


def is_pytest(cmd):
    return test_runner(cmd) == 'pytest'


def pytest_roots(args):
    return [pid for pid, cmd in args.items() if is_pytest(cmd)]


def pytest_totals(tree, args, memory):
    kids = children(tree)
    return {pid: sum(memory.get(p, 0) for p in family(kids, pid)) for pid in pytest_roots(args)}


def chrome_rows(tree, args, memory, labels):
    """tree: {pid: (ppid, 启动时刻)}；返回 [{pid, kind, label, owner, count, memory, started}]，按内存降序。"""
    kids, rows = children(tree), []
    for pid, cmd in args.items():
        if pid not in tree or not is_browser_root(cmd):
            continue
        kind, members = chrome_kind(cmd), family(kids, pid)
        uuid = _owner(pid, tree, args) if kind != 'main' else None
        rows.append({'pid': pid, 'kind': kind, 'label': LABELS[kind],
                     'owner': labels.get(uuid) or (uuid[:8] if uuid else ''),
                     'count': len(members), 'memory': sum(memory.get(p, 0) for p in members),
                     'started': tree[pid][1]})
    return sorted(rows, key=lambda row: row['memory'], reverse=True)


def etime_seconds(value):
    days, _, rest = value.rpartition('-')
    parts = [int(n) for n in rest.split(':')]
    return (int(days) * 86400 if days else 0) + sum(n * 60 ** i for i, n in enumerate(reversed(parts)))


def parse_args(text, now):
    """`ps -axo pid=,ppid=,etime=,stat=,args=` -> ({pid: 命令行}, {pid: (ppid, 启动时刻)}, 卡在系统等待里的 pid)。"""
    args, tree, waiting = {}, {}, set()
    for pid, ppid, etime, stat, cmd in _PS_RE.findall(text):
        args[int(pid)], tree[int(pid)] = cmd, (int(ppid), now - etime_seconds(etime))
        if stat.startswith('U'):  # 不可中断等待：收不到停止信号
            waiting.add(int(pid))
    return args, tree, waiting


def task_labels():
    """台账 session -> 「#id 标题」；读不到返回空，不抛。"""
    path = Path(os.environ.get('TOWER_TASKS_FILE') or docs.main_repo() / '.local' / 'tasks.json')
    try:
        tasks = json.loads(path.read_text(encoding='utf-8')).get('tasks') or []
    except (OSError, ValueError, AttributeError):
        return {}
    return {t['session']: f"#{t.get('id', '')} {t.get('title', '')}".strip() for t in tasks
            if isinstance(t, dict) and t.get('session')}
