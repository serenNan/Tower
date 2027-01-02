"""机器状态面板的内容：建议处理，和按应用、会话、系统、Tower 归好类的程序清单（纯函数，前端只照着画）。

建议线都在这里调。会话和会话起的进程只计合计，不进建议；拿不准有没有人在用的只列出，不建议。
"""
from tower_plugins.machine.mirror_perf_alerts import CHROME_WARN, LARK_WARN
from tower_plugins.machine.mirror_perf_apps import test_runner

M, G, DAY = 1024 ** 2, 1024 ** 3, 86400
BIG, OLD = int(1.5 * G), 3 * DAY      # 普通应用：占得多又开得久
OWN_LINE = {'飞书': LARK_WARN, '你的 Chrome': CHROME_WARN}  # 平时就大的，用自己的线，不看开了多久
INPUT_METHOD_LINE = 500 * M           # 输入法正常只有几十 M
LEFTOVER_MIN, LEFTOVER_AGE = 50 * M, DAY
CHRONOD_LINE = G
LIST_MIN, CPU_MIN = 100 * M, 10.0     # 到其中一条就进程序清单
REBOOT_DAYS, REBOOT_LINE = 30, 3 * G
SEARCH_TOOLS = frozenset({'grep', 'egrep', 'ugrep', 'rg', 'ag', 'find', 'fd', 'du'})
NEVER_SUGGEST = frozenset({'OrbStack'})  # 也不给按钮：界面退了，占内存的虚拟机还在
TOWER_NAMES = {'Tower': 'Tower 窗口', 'cloudflared': 'Tower 外网通道'} | dict.fromkeys(('Python', 'python', 'python3'), 'Tower 后台')  # 受保护的脚本只有 Tower 自己的常驻服务

NAMES = {
    'Visual Studio Code': 'VS Code', 'DoubaoIme': '豆包输入法', 'WeType': '微信输入法', 'System Settings': '系统设置',
    'QQMusic': 'QQ 音乐', 'Music': '音乐', 'Calculator': '计算器', 'Shortcuts': '快捷指令', 'Ghostty': '终端', 'Terminal': '终端', 'iTerm': '终端', 'Finder': '访达', 'claude': 'Claude 会话', 'codex': 'Codex 会话',
    'WindowServer': '屏幕显示', 'kernel_task': '系统内核', 'authd': '授权服务', 'smd': '登录项服务', 'chronod': '小组件服务',
    'loginwindow': '登录窗口', 'mds': '聚焦搜索', 'mds_stores': '聚焦搜索', 'linkd': '快捷指令服务', 'coreaudiod': '声音',
    'fseventsd': '文件监视服务', 'ControlCenter': '控制中心', 'NotificationCenter': '通知中心', 'trustd': '证书校验',
    'com.apple.WebKit.WebContent': '网页内容（含 Tower 窗口）', 'com.apple.WebKit.GPU': '网页图形',
    'com.apple.appkit.xpc.openAndSavePanelService': '打开/保存窗口', 'cua-driver': '桌面操控',
}
CHAT = '重启会断开一下，可能要手机确认登录'
NOTES = {
    '微信': CHAT, '企业微信': CHAT, 'QQ': CHAT, '飞书': '重启会断开一下，开会时别点', 'VS Code': '先确认文件都保存了',
    'OrbStack': '占用都在里面的数据库，重启它的界面省不下来', '你的 Chrome': '重新打开后可以恢复标签页',
    '独立资料夹 Chrome': '关掉后需要由启动它的程序重新打开', '自动化 Chrome': '可能有会话正在用',
}


EMPTY = {'fix': [], 'programs': [], 'note': ''}


def headline(pressure, load, fix, stale):
    """面板第一句：现在怎么样、要不要动手。"""
    if stale:
        return '采集停了，下面是旧数据'
    state = {4: '内存吃紧', 2: '内存偏紧'}.get(pressure) or ('内存正常，电脑正忙' if load > 20 else '内存正常')
    if fix:
        return f'{state} · 建议先处理下面 {len(fix)} 项'
    return state + (' · 没有该处理的，可以挑不用的退出' if pressure in (2, 4) else ' · 没有要处理的')


def label(name):
    return NAMES.get(name, name)


def _row(row_id, name, memory, started=None, note='', buttons=()):
    return {'id': row_id, 'name': name, 'memory': memory, 'started': started, 'note': note, 'buttons': list(buttons)}


def _button(text, **action):
    return {'label': text, 'action': action}


SIMULATORS_OFF = _button('关掉', action='simulators_shutdown')


def _is_input_method(entry):
    return '/Input Methods/' in entry['id']


def _entry_row(entry):
    name, buttons = label(entry['name']), []
    if entry['action'] and name not in NEVER_SUGGEST:
        buttons.append({'label': entry['action_label'], 'action': entry['action']})
    if entry.get('secondary_action') and not _is_input_method(entry) and name not in NEVER_SUGGEST:
        buttons.append({'label': entry['secondary_label'], 'action': entry['secondary_action']})
    note = NOTES.get(name, '')
    if entry['kind'] == 'protected' and entry['name'] in TOWER_NAMES:
        name = TOWER_NAMES[entry['name']]
    elif _is_input_method(entry):
        note = '打字会断一两秒，自动恢复'
    elif entry['kind'] == 'script' and entry['detail']:
        name = '临时命令' if entry['detail'].startswith('内联命令') else entry['detail']
    if entry['owner']:
        note = '，'.join(filter(None, [note, f"归属 {entry['owner']}"]))
    return _row(entry['id'], name, entry['memory'], entry['started'], note, buttons)


def _too_new(entry):
    """还不知道是谁启动的（下一轮慢档才有）；可能是会话刚起的，先不列。"""
    return entry['kind'] != 'protected' and entry['started'] is None


def _app_due(entry, now):
    name, memory, started = label(entry['name']), entry['memory'], entry['started']
    if name in NEVER_SUGGEST:
        return False
    if name in OWN_LINE:
        return memory >= OWN_LINE[name]
    if entry['kind'] != 'app':
        return False
    if _is_input_method(entry):
        return memory >= INPUT_METHOD_LINE
    return memory >= BIG and now - started >= OLD


def _leftover_name(entry, tree, args, now):
    """启动它的程序早退了、又明显没人等结果的命令；其余一律返回空。"""
    pid = entry['pid']
    if entry['kind'] != 'script' and entry.get('browser') != 'test':
        return ''
    if tree.get(pid, (0, 0))[0] != 1 or now - tree[pid][1] < LEFTOVER_AGE or entry['memory'] < LEFTOVER_MIN:
        return ''
    if entry.get('browser') == 'test':
        return '残留测试浏览器'
    if entry['name'] in SEARCH_TOOLS:
        return '残留搜索命令'
    return '残留测试' if test_runner(args.get(pid, '')) else ''


def app_totals(entries):
    """告警用的应用占用，跟建议看同一个数：按单个应用算，会话自己起的不算。"""
    return {name: max((e['memory'] for e in entries if label(e['name']) == name and not e['session'] and not _too_new(e)), default=0)
            for name in OWN_LINE}


def _alert_rows(alerts):
    for alert in alerts:
        kind, memory = alert['kind'], alert['memory']
        if kind == 'ios_cert':
            yield _row(kind, '手机 App 证书', 0, note=alert['text'].replace('手机 App 证书', '').split(' · ')[0],
                       buttons=[_button('续签', action='ios_reinstall')])
        elif kind == 'finder':
            yield _row(kind, '访达', memory, note='打开的访达窗口会关掉', buttons=[_button('重启', action='finder')])
        elif kind == 'fseventsd':
            ready = alert.get('authorized')
            yield _row(kind, '文件监视服务', memory, note='重启后自动恢复' if ready else '第一次要在电脑上输密码，以后直接点',
                       buttons=[_button('重启', action='fseventsd') | ({} if ready else {'wait': '去电脑上输一次密码，一分钟内有效…'})])
        elif kind == 'ms_update':
            yield _row(kind, '微软自动更新', memory, note='可以在微软更新的设置里关掉自动更新')


def _group(entry):
    if entry['kind'] != 'protected':
        return 'apps'
    return 'tower' if entry['name'] in TOWER_NAMES else 'system'


def _split(entry):
    """一类进程拆成 (哪一类, 内存, CPU)：会话起的归会话，其余按它自己的类。"""
    inside, inside_cpu = entry['memory'] - entry['outside'], entry['cpu'] - entry['outside_cpu']
    if entry['session']:
        yield 'sessions', inside, inside_cpu
    if entry['outside'] or not entry['session']:
        yield _group(entry), entry['outside'], entry['outside_cpu']


def _programs(entries, sims, special):
    """程序清单。没有按钮的按名字和归属合并；有按钮的各是各的，按钮要对准具体目标。special 是另有说法的行（残留命令等）。"""
    rows, merged = [], {}
    for entry in entries:
        if entry['kind'] == 'simulators' or _too_new(entry):
            continue
        base = special.get(entry['id']) or _entry_row(entry)
        for group, memory, cpu in _split(entry):
            row = base | {'group': group, 'memory': memory, 'cpu': cpu}
            if entry['session']:
                row.update(id=f"{group}:{entry['id']}", buttons=[], note=base['note'] if group == 'sessions' else '会话也在用，不能在这里关')
            if row['buttons'] or group == 'apps':
                rows.append(row)
                continue
            old = merged.setdefault((group, row['name'], entry['owner']), row | {'id': f"{group}:{row['name']}:{entry['owner']}", 'memory': 0, 'cpu': 0.0, 'count': 0})
            old.update(memory=old['memory'] + memory, cpu=old['cpu'] + cpu, count=old['count'] + entry['count'])
    for group, memory, cpu in (('apps', sims['outside'], sims['outside_cpu']), ('sessions', sims['memory'] - sims['outside'], sims['cpu'] - sims['outside_cpu'])):
        rows.append(_row(f'{group}:simulators', '手机模拟器', memory, buttons=[SIMULATORS_OFF] if group == 'apps' and sims['count'] else []) | {'group': group, 'cpu': cpu})
    for row in merged.values():
        count = row.pop('count')
        if count > 1 or row['group'] != 'sessions':  # 几个合在一起、或跟着开机就在的，说「已开多久」没意义
            row['started'] = None
        if count > 1 and row['group'] == 'sessions':
            row['note'] = ' · '.join(filter(None, [row['note'], f'{count} 个']))
        rows.append(row)
    for row in rows:
        row['cpu'] = round(row['cpu'], 1)
    return sorted((row for row in rows if row['memory'] >= LIST_MIN or row['cpu'] >= CPU_MIN or row['id'] in special), key=lambda row: -row['memory'])


def _reboot_note(system, tree, now):
    days = int((now - tree[1][1]) // DAY) if 1 in tree else 0
    return f'电脑已经开了 {days} 天，系统占用只有重启电脑能清掉一部分' if days >= REBOOT_DAYS and system >= REBOOT_LINE else ''


def _by_app(entries, sims):
    """会话之外各应用占多少，只给历史记录用；会话用没用它都照记，不然会话一退出就像它突然涨了几个 G。"""
    out = {'手机模拟器': sims['outside']}
    for entry in entries:
        if entry['kind'] not in ('protected', 'simulators'):
            name = _entry_row(entry)['name']
            out[name] = out.get(name, 0) + entry['outside']
    return out


def plan(found, alerts, tree, args, now, stuck=()):
    """found 是 mirror_perf_procs.analyze 的结果；stuck 是卡在系统等待里、收不到停止信号的 pid。"""
    entries, sims = found['entries'], found['simulators']
    fix, special = [], {}
    for entry in entries:
        if entry['kind'] == 'simulators':
            continue
        if entry['name'] == 'chronod' and entry['memory'] > CHRONOD_LINE:
            fix.append(_row(entry['id'], label('chronod'), entry['memory'], note='清理后系统会自动重开，桌面小组件闪一下',
                            buttons=[_button('清理', action='chronod')]))
        if entry['session'] or entry['kind'] == 'protected' or _too_new(entry):
            continue
        row, leftover = _entry_row(entry), _leftover_name(entry, tree, args, now)
        if leftover:
            row.update(name=leftover, note='启动它的程序早就退了，没人在等结果')
            if entry['pid'] in stuck and not entry['cpu']:
                row.update(note='卡在系统里停不掉，重启电脑后会消失', buttons=[])
            else:
                fix.append(row)
            special[row['id']] = row
        elif _app_due(entry, now):
            fix.append(row | {'buttons': row['buttons'][:1]})
    if sims['count']:
        fix.append(_row('simulators', f"手机模拟器 {sims['count']} 台", sims['memory'], note='没在测手机界面就可以关',
                        buttons=[SIMULATORS_OFF]))
    own = [entry for entry in entries if entry['kind'] == 'protected' and not entry['session']]
    tower = sum(entry['memory'] for entry in own if entry['name'] in TOWER_NAMES)
    system = sum(entry['memory'] for entry in own) - tower
    by_app = _by_app(entries, sims)
    fix.sort(key=lambda row: -row['memory'])
    return {'fix': list(_alert_rows(alerts)) + fix, 'programs': _programs(entries, sims, special), 'note': _reboot_note(system, tree, now),
            'totals': {'system': system, 'sessions': found['sessions']['memory'], 'tower': tower, 'apps': sum(by_app.values())},
            'unplaced': found['unplaced'], 'by_app': {name: memory for name, memory in by_app.items() if memory >= LIST_MIN}}
