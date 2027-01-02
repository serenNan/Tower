"""Windows 上谁在占内存：把几百个进程归成一个个软件，起个看得懂的名字，定哪些能从面板关。纯函数，不连 Windows。"""
import re

SHOW = 30 << 20  # 字节：占得比这少的不单列，合成一行
SYSTEM = 'Windows 系统'
# (显示名, 一句说明, 在「进程名|路径」里认的特征)；从上往下先中先得
KNOWN = tuple((name, note, re.compile(mark, re.I)) for name, note, mark in (
    ('压缩起来的内存', '别的程序暂时不用的，压小了放在这', r'^Memory Compression\|'),
    ('Windows 自带杀毒', '', r'^(MsMpEng|NisSrv|MpDefenderCoreService|SecurityHealth\w*|smartscreen)\b|\\Windows Defender'),
    ('桌面和文件夹窗口', '', r'^(explorer|dwm|ShellExperienceHost|StartMenuExperienceHost|SearchHost)\.exe\|'),
    ('企业微信', '', r'\\WXWork\\|^WXWork'),
    ('微信输入法', '', r'\\WeType\\|^wetype'),
    ('微信', '', r'^(WeChat|Weixin)(?!DevTools)\w*\.exe'),
    ('网易 UU 远程', '', r'\\GameViewer\\'),
    ('Clash 代理', '', r'clash|mihomo'),
    ('EasyTier 组网', '', r'easytier'),
    ('Syncthing 文件同步', '', r'syncthing'),
    ('罗技鼠标键盘', '', r'\\Logi(tech)?\w*\\|^logi'),
    ('NVIDIA 显卡驱动', '', r'NVIDIA|\\nv\w+\.inf_'),
    ('MATLAB 后台服务', '', r'^MathWorksServiceHost'),
    ('SQL Server 数据库', '', r'\\MSSQL\d|^sql(servr|ceip|writer|browser)'),
    ('雷蛇', '', r'\\Razer|^(Razer|Rz)\w'),
    ('Steam', '', r'\\Steam\\(?!steamapps)|^steam'),
    ('无畏契约登录器', '', r'\\ACLOS\\'),
    ('Edge 网页组件', '别的软件显示网页时用的', r'^msedgewebview2'),
    ('Edge 浏览器', '', r'^msedge\.exe\|'),
    ('Chrome 浏览器', '', r'\\Google\\Chrome\\'),
    ('Docker', '', r'\\Docker\\|^docker|^com\.docker'),
    ('OneDrive', '', r'\\Microsoft OneDrive\\|^OneDrive'),
))
# 关了会断线、没法打字或出毛病的，不给关；测试从「Windows 分担」那里关
KEEP = {SYSTEM, '压缩起来的内存', 'Windows 自带杀毒', '桌面和文件夹窗口', '微信输入法', '网易 UU 远程', 'Clash 代理', 'EasyTier 组网', 'NVIDIA 显卡驱动',
        'Edge 网页组件', '测试', '测试分担窗口', 'Linux 虚拟机'}
_LINKS = re.compile(r'^wsl\w*\.exe|MouseWithoutBorders|\\ink\\|\\WindowsApps\\Microsoft(Windows\.|\.Widgets|\.StartExperiences)|sangfor|todesk|sunlogin|anydesk|teamviewer|rustdesk|tailscale|zerotier|wireguard|openvpn|sshd|usbipd', re.I)  # 远程、组网、跑 Linux 测试的，还有不装在系统目录里的系统部件
_SHARED = re.compile(r'^(python\w*|python[\d.]+|pyw?|uvw?|node|bun|deno|javaw?|powershell|pwsh|cmd|conhost|openconsole|windowsterminal|bash|ssh|git|wscript|cscript|autohotkey\w*|nssm)\.exe$', re.I)  # 好几个脚本共用，分不清是谁的
WARN = {'语音助手': '正在念的会断，下次用要等半分钟重新装', '企业微信': '关了收不到消息，接单也会停', 'Docker': '里面跑着的服务会一起停',
        'SQL Server 数据库': '用着它的程序会连不上', 'Syncthing 文件同步': '文件先不同步了，要用得去那边再打开'}
ASKS = '先请它正常退出，有窗口没关会停下来告诉你'
_WINDOWS = re.compile(r'\|(C:\\Windows\\|$)', re.I)  # 系统目录里的；连路径都不给看的也是系统自己的


def _name(one, linux):
    """-> (显示名, 说明)。"""
    if one['kind'] == 'voice':
        return '语音助手', '念字和听写的模型，半小时没人用自己退'
    if one['kind'] == 'tests' or one['name'].startswith('vmmem') and linux == ['Ubuntu']:
        return '测试', '分担过去的测试，跑完过几分钟才全退'
    if one['kind'] == 'window':
        return '测试分担窗口', ''
    if one['name'].startswith('vmmem'):
        return 'Linux 虚拟机', '开着 ' + '、'.join(linux) if linux else ''
    key = f"{one['name']}|{one['path']}"
    for name, note, mark in KNOWN:
        if mark.search(key):
            return name, note
    product = re.sub(r'[®™]|\((R|TM)\)', '', one['product'] or '').strip()[:40]
    if _WINDOWS.search(key) and (not product or re.search('Microsoft|Windows', product)):  # 有些软件把自己的服务装进系统目录
        return SYSTEM, '系统自己的各种后台服务'
    return product or re.sub(r'\.exe$', '', one['name'], flags=re.I), ''


def _closable(one, name):
    if one['kind'] == 'voice':
        return True
    key = f"{one['name']}|{one['path']}"
    known = any(name == known for known, _, _ in KNOWN)
    return not (name in KEEP or _WINDOWS.search(key) or _LINKS.search(key) or _SHARED.search(one['name']) and not known)


def targets(programs, linux, name):
    """要关这个软件得关哪些进程：(['进程号:启动时刻', …], 一共占多少)；空的 = 没在跑或不让关。"""
    mine = [one for one in programs if _name(one, linux)[0] == name and _closable(one, name)]
    return [spot for one in mine for spot in one['ids'] if re.fullmatch(r'\d+:\d+', spot)], sum(one['size'] for one in mine)


def listing(programs, used, linux, kernel):
    """-> {rows: [{name, note, count, memory, close?}], small: {count, memory}}；加起来就是用掉的总数。close = 能关，写着关之前要提醒的话。

    kernel 是系统内核和驱动常驻的；算完还剩下的分不到某个软件头上，也占一行，按大小排在一起。
    """
    found = {'': {'name': '系统内核和驱动', 'note': '上网、显卡、硬盘这些底层要用的', 'count': 0, 'memory': kernel}} if kernel else {}
    for one in programs:
        name, note = _name(one, linux)
        row = found.setdefault(name, {'name': name, 'note': note, 'count': 0, 'memory': 0})
        row['count'] += one['count']
        row['memory'] += one['size']
        if _closable(one, name):
            row['close'] = WARN.get(name, ASKS)
    left = used - sum(row['memory'] for row in found.values())
    if left > 0:
        found[None] = {'name': '分不到某个软件的', 'note': '几个程序合用的、驱动另外占着的', 'count': 0, 'memory': left}
    rows = sorted(found.values(), key=lambda row: -row['memory'])
    small = [row for row in rows if row['memory'] < SHOW]
    return {'rows': [row for row in rows if row['memory'] >= SHOW],
            'small': {'count': len(small), 'memory': sum(row['memory'] for row in small)}}
