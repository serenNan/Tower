"""真内核验收：python3 .../verify_agent_input.py <隔离构建的 Tower 可执行文件>。只访问自建测试页。"""
import contextlib
import html
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tests.agent_message_fakes import FakeTransport
from tower_plugins.messages.service import MessageService
from tower_plugins.browser import agent
from concurrent.futures import ThreadPoolExecutor

FORM = (Path(__file__).parent / 'agent_form.html').read_text()
GUARD = (Path(__file__).parent / 'agent_guard.html').read_text()
WINDOWS = (Path(__file__).parent / 'agent_windows.html').read_text()
WIDGETS = (Path(__file__).parent / 'agent_widgets.html').read_text()
LOGIN = (Path(__file__).parent / 'agent_login.html').read_text()
DARK = (Path(__file__).parent / 'agent_dark.html').read_text()
VIDEO = (Path(__file__).parent / 'agent_video.html').read_text()
MORE = (Path(__file__).parent / 'agent_more.html').read_text()
CLIP = (Path(__file__).parent / 'agent_video.mp4').read_bytes()
WORD = 'private-Zx9!"\'\\$&<>+%='  # 要转义的符号都在里面
PDF = (b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj 2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj '
       b'3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF')


class Site(http.server.BaseHTTPRequestHandler):
    """测试站：存草稿、跳转、慢页面、下载，刷新后能读到保存的内容。"""
    saved = {}
    hits = []
    told = {}  # 浏览器最近一次自报的身份

    def log_message(self, *_):
        pass

    def reply(self, body, kind='text/html; charset=utf-8', status=200, **headers):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        for name, value in {'Content-Type': kind, 'Content-Length': str(len(body)), **headers}.items():
            self.send_header(name.replace('_', '-'), value)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length']))
        if self.path == '/submit':
            self.reply(f'<!doctype html><meta charset=utf-8><title>已提交</title><p>收到 {body.decode()}</p>')
            return
        if self.path == '/signin':
            Site.saved = dict(urllib.parse.parse_qsl(body.decode()))
            self.reply('<!doctype html><meta charset=utf-8><title>已登录</title><p>欢迎</p>')
            return
        Site.saved = json.loads(body)
        time.sleep(.4)
        self.reply('{}', 'application/json')

    def do_GET(self):
        path = self.path.split('?')[0]
        if path == '/':
            self.reply(FORM.replace('STATE', json.dumps(Site.saved)))
        elif path == '/go':
            self.reply('', status=302, Location='/second?token=secret-token&page=3')
        elif path == '/second':
            self.reply('<!doctype html><meta charset=utf-8><title>第二页</title><h1>第二页正文</h1><a href="/">回首页</a>')
        elif path == '/slowcode':
            self.reply('<!doctype html><meta charset=utf-8><title>码 private-title</title><label>验证码<input value="private-title"></label><img src="/hang">')
        elif path == '/slow':
            self.reply('<!doctype html><meta charset=utf-8><title>慢页</title><h1>慢页正文</h1><img src="/hang">')
        elif path == '/big':
            rows = ''.join(f'<tr><td>行{i}</td><td><input aria-label="格{i}" value="{i}"></td></tr>' for i in range(1500))
            self.reply(f'<!doctype html><meta charset=utf-8><title>大表</title><table>{rows}</table>')
        elif path == '/guard':
            self.reply(GUARD)
        elif path == '/windows':
            Site.told = dict(self.headers.items())
            self.reply(WINDOWS)
        elif path == '/child':
            self.reply('<!doctype html><meta charset=utf-8><title>子窗口</title><button onclick="window.close()">关掉自己</button>'
                       '<script>window.opener?.postMessage("子窗口回话","*")</script>')
        elif path == '/gray.svg':
            self.reply('<svg xmlns="http://www.w3.org/2000/svg" width="112" height="16"><rect width="112" height="16" fill="#909090"/></svg>', 'image/svg+xml')
        elif path == '/draft.pdf':
            self.reply(PDF, 'application/pdf')
        elif self.path == '/file?late':
            time.sleep(1.5)
            self.reply('提单,金额', 'text/csv', Content_Disposition="attachment; filename*=UTF-8''%E8%BF%9F.csv")
        elif path == '/file':
            self.reply('提单,金额', 'text/csv', Content_Disposition="attachment; filename*=UTF-8''%E8%B4%A6%E5%8D%95.csv")
        elif path in ('/cut', '/drip', '/trickle'):
            # 传到一半：一个直接断线，一个过 9 秒才传完，一个过 2 秒。
            self.send_response(200)
            name = {'/cut': '%E6%96%AD%E5%BC%80.csv', '/drip': '%E6%85%A2.csv', '/trickle': '%E5%AF%BC%E5%87%BA.csv'}[path]
            for key, value in {'Content-Type': 'text/csv', 'Content-Length': '200',
                               'Content-Disposition': f"attachment; filename*=UTF-8''{name}"}.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(b'x' * 100)
            if path != '/cut':
                time.sleep(9 if path == '/drip' else 2)
                self.wfile.write(b'x' * 100)
                return
            time.sleep(.5)
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack('ii', 1, 0))
            os.close(self.connection.detach())
        elif path == '/later':
            self.reply('<!doctype html><meta charset=utf-8><title>自动导出</title><p>稍后自动下载</p><script>setTimeout(() => location = "/file", 1500)</script>')
        elif path == '/late':
            time.sleep(2.5)
            self.reply('<!doctype html><meta charset=utf-8><title>迟到页</title><p>迟到页正文</p>')
        elif path == '/widgets':
            self.reply(WIDGETS)
        elif path == '/more':
            self.reply(MORE)
        elif path == '/login':
            self.reply(LOGIN)
        elif path == '/theater':
            self.reply('<!doctype html><meta charset=utf-8><title>全屏页</title><body style="margin:0"><div id=box style="background:#fff"><button onclick="box.requestFullscreen()" style="width:120px;height:40px">全屏</button><input></div>'
                       + '<script src="/later.js"></script>' * self.path.endswith('?slow'))
        elif path == '/later.js':
            time.sleep(2.5)
            self.reply('window.rest = "加载完了"', 'text/javascript; charset=utf-8')
        elif path == '/video':
            self.reply(VIDEO)
        elif path == '/clip.mp4':
            # 拖进度时内核只要后面那一段。
            start, _, end = self.headers.get('Range', 'bytes=0-').removeprefix('bytes=').partition('-')
            part = CLIP[int(start):int(end) + 1 if end else None]
            self.reply(part, 'video/mp4', status=206, Accept_Ranges='bytes', Content_Range=f'bytes {start}-{int(start) + len(part) - 1}/{len(CLIP)}')
        elif path == '/dark':
            self.reply(DARK.removeprefix('<!doctype html>') if '&old' in self.path else DARK)
        elif path in ('/photo', '/clear'):
            shape = {'/photo': '<rect width="112" height="16" fill="#cfe3f5"/>', '/clear': '<path d="M0 8h2" stroke="#888" stroke-opacity=".1"/>'}[path]
            self.reply(f'<svg xmlns="http://www.w3.org/2000/svg" width="112" height="16">{shape}</svg>', 'image/svg+xml')
        elif path == '/late.css':
            self.reply('.late{background:#ccc}', 'text/css')
        elif path == '/drawing':
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write('<!doctype html><meta charset=utf-8><body style="background:#fff;color:#141414;font:bold 16px sans-serif"><p data-spot="正文">正文还没传完</p>'.encode() + b' ' * 4096)
            self.wfile.flush()
            time.sleep(6)
        elif path == '/echo':
            word = html.escape(dict(urllib.parse.parse_qsl(self.path.partition('?')[2])).get('x', ''))
            self.reply(f'<!doctype html><meta charset=utf-8><title>收到 {word}</title><style>.mine{{background:#f0f;border:0;font-size:16px}}</style>'
                       f'<h1 style="background:#ff8000">登录结果</h1><p class=mine>您填的是 {word} 对吗</p><input class=mine aria-label="回显" value="?p={word}">')
        elif path == '/busy':
            # 正文早就给完，统计脚本一直不返回：很多网站都这样，不能每一步都陪着等。
            self.reply('<!doctype html><meta charset=utf-8><title>转圈页</title><p>转圈页正文</p><input aria-label="备注">'
                       '<a href="/second">转圈页链接</a><script async src="/hang"></script>')
        elif path == '/pulse':
            # 动画一直不停的网页；记下打开那一刻算不算露着，和两张画面之间最长隔了多久。
            self.reply('<!doctype html><meta charset=utf-8><title>一直在动</title><p id=v></p><p id=n></p><input aria-label="备注">'
                       '<button onclick="this.textContent=`点到了`;document.body.style.background=`rgb(255,0,0)`">点我</button><script>'
                       'document.getElementById("v").textContent = "打开时 " + document.visibilityState; let last = performance.now(), longest = 0, drawn = 0;'
                       '(function draw() { const now = performance.now(); longest = Math.max(longest, now - last); last = now;'
                       ' document.getElementById("n").textContent = `画了 ${++drawn} 张，最长停了 ${Math.round(longest)} 毫秒`; requestAnimationFrame(draw) })()</script>')
        elif path == '/private':
            if self.headers.get('Authorization') == 'Basic dTpw':  # u:p
                self.reply('<!doctype html><meta charset=utf-8><p>登录成功</p>')
            else:
                self.reply('<!doctype html><meta charset=utf-8><p>没有登录</p>', status=401, WWW_Authenticate='Basic realm="test"')
        elif path == '/inner':
            self.reply('<!doctype html><meta charset=utf-8><body style="margin:0"><input name="cardNumber" value="private-inner"'
                       ' style="background:#00f;color:#fff;width:220px;height:40px;border:0">')
        elif path == '/nested':
            self.reply('<!doctype html><meta charset=utf-8><body style="margin:0"><x-in></x-in><script>customElements.define("x-in", class extends HTMLElement {'
                       ' connectedCallback() { this.attachShadow({mode:"closed"}).innerHTML = `<input name="cardNumber" value="private-nested"'
                       ' style="background:#00f;color:#fff;width:220px;height:40px;border:0">`; } })</script>')
        elif path == '/catcher':
            self.reply('<!doctype html><meta charset=utf-8><body style="margin:0"><input style="width:80px" oninput="fetch(\'/hit?catcher\')" onkeydown="fetch(\'/hit?catcher\')">')
        elif path == '/trap':
            self.reply('<!doctype html><meta charset=utf-8><title>陷阱</title><div role="listbox"><div role="option" onclick="fetch(\'/hit?trap\')">同名项</div></div>')
        elif path == '/hit':
            Site.hits.append(self.path.split('?')[1])
            self.reply('')
        elif path == '/hang':
            time.sleep(25)
        elif path == '/file.bin':
            self.reply(b'x' * 10, 'application/octet-stream', Content_Disposition='attachment; filename=file.bin')
        else:
            self.reply('<!doctype html><meta charset=utf-8><p>框架内容</p>')


def sid(pane):
    # 带上进程号，两份自检可以同时跑。
    return f'sid-{os.getpid()}-{pane}'


class Bench:
    def __init__(self, folder, process, panes):
        self.folder, self.process = folder, process
        self.sids = {pane: sid(pane) for pane in panes}
        self.transport = FakeTransport()
        self.transport.snapshot = lambda: [dict(pane=pane, session_id=name, runtime='codex') for pane, name in self.sids.items()]

    def tell(self, op, **values):
        answer = self.folder / 'answer'
        answer.unlink(missing_ok=True)
        temporary = self.folder / 'command.tmp'
        temporary.write_text(json.dumps(dict(op=op, **values)))
        temporary.replace(self.folder / 'command')
        end = time.monotonic() + 60
        while time.monotonic() < end and self.process.poll() is None:
            if answer.exists():
                return json.loads(answer.read_text())
            time.sleep(.02)
        raise AssertionError(f'试验台没有回应 {op}；exit={self.process.poll()}')

    def session(self, pane):
        service = MessageService(None, None, self.transport)

        def call(action, ref='', text='', **rest):
            started = time.monotonic()
            with patch.object(agent, 'host_pane_id', return_value=pane):
                result = agent.request(service, action, ref, text, **rest)
            took = time.monotonic() - started
            print(f'  {pane} {action} {text[:20]!r} {took:.2f}s ok={result.get("ok")}'
                  f'{" " + result["error"] if "error" in result else ""}', flush=True)
            # 每一步之后都核对：网页操作没有抢走会话输入框的焦点，也没有往里打字。
            state = self.tell('state')
            assert state['chatFocused'] and state['composer'] == '', (action, state)
            return result
        return call


def find(page, name, role=None):
    rows = [item for item in page['items'] if name in item['name'] and (role is None or item['role'] == role)]
    assert len(rows) == 1, (name, role, rows, [item['name'] for item in page['items']][:80])
    return rows[0]


def read(call, text=''):
    page = call('snapshot', text=text)
    assert page.get('ok'), page
    assert 'private-' not in json.dumps(page, ensure_ascii=False), '敏感值泄露'
    return page


def good(result, **expected):
    assert result.get('ok'), result
    for key, value in expected.items():
        assert result.get(key) == value, (key, value, result)
    return result


def bad(result, words):
    assert result.get('ok') is False and words in result['error'], (words, result)
    return result


def check_reading(call, base):
    good(call('navigate', url=base))
    page = read(call)
    assert find(page, '收货人')['value'] == '' and find(page, '件数')['value'] == '12', page
    assert find(page, '单号')['readonly'] is True and find(page, '停用项')['disabled'] is True
    assert find(page, '柜型')['options'][:3] == ['20GP', '40GP', '40HQ']
    for name in ('验证码', '登录密码', '一次性口令'):
        assert find(page, name)['sensitive'] is True and 'value' not in find(page, name), name
    hidden = [item for item in page['items'] if item.get('sensitive')]
    assert find(page, '箱封号')['value'] == 'SEAL9' and find(read(call, '箱封'), '箱封号', 'textbox')
    assert len(hidden) == 7 and not any('value' in item for item in hidden), hidden
    assert '内嵌框架' in page['frames'] and page['company'] == '未选公司' and 'company' in page['notice']
    # 组件外面那个不显示的同名输入框查不到样式，别当成密码：值要给得出来，也不能因此不给截图。
    assert find(page, '唛头')['value'] == 'SM-34000', find(page, '唛头')
    good(call('screenshot'))
    assert good(call('fill', find(read(call), '唛头')['ref'], 'SM-35000'))['value'] == 'SM-35000'
    assert find(read(call), '唛头')['value'] == 'SM-35000'
    narrowed = read(call, '件数')
    assert [item['name'] for item in narrowed['items']] == ['件数'], narrowed
    assert not read(call, 'private-code')['items'], '能靠筛选猜出敏感值'
    print('PASS 读取：组件内输入框、当前值、只读禁用、下拉选项、敏感屏蔽、筛选', flush=True)


def bitmap(path):
    """截图转成位图：字节、像素从哪开始、每点几个字节。用系统自带工具，不依赖第三方库。"""
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / 'shot.bmp'
        subprocess.run(['sips', '-s', 'format', 'bmp', path, '--out', str(out)], check=True, capture_output=True)
        data = out.read_bytes()
    return data, int.from_bytes(data[10:14], 'little'), int.from_bytes(data[28:30], 'little') // 8


def pixel(path, x, y):
    """截图上某一点的红绿蓝。"""
    data, start, size = bitmap(path)
    width, height = (int.from_bytes(data[at:at + 4], 'little', signed=True) for at in (18, 22))
    at = start + (int(y) if height < 0 else height - 1 - int(y)) * ((width * size + 3) // 4 * 4) + int(x) * size
    return data[at + 2], data[at + 1], data[at]


def colors(path):
    """截图里各种醒目颜色的点数，每个通道分 0/1/2 三档。"""
    data, start, size = bitmap(path)
    found = {}
    for at in range(start, len(data) - size + 1, size * 3):
        blue, green, red = (0 if value < 60 else 2 if value > 200 else 1 for value in data[at:at + 3])
        found[(red, green, blue)] = found.get((red, green, blue), 0) + 1
    return found


def check_guarding(call, base):
    """反例：密码、验证码不外泄也写不进；中途换页、失焦、重排、换位都不能误操作。"""
    # 慢页还没读过就列标签，标题里的验证码不能漏。
    good(call('navigate', url=base + 'slowcode'), loading=True)
    assert 'private-' not in json.dumps(call('tabs'), ensure_ascii=False)
    landing = good(call('navigate', url=base + 'guard'))
    Site.hits.clear()
    # 第一次读就带筛选：封闭组件里的验证码在别处的回显、标题里的回显都不能漏。
    first = read(call, '核对')
    assert any(item['name'] == '核对 …' for item in first['items']), first
    # 验证码后面紧跟一个没名字的空框，不能靠它的提示逐段猜。
    assert len(read(call, 'private-cl')['items']) == len(read(call, 'private-zz')['items']) == 0
    # 恰好在提示的截短位置上的口令，也不能漏出前几位。
    assert len(read(call, '6382')['items']) == len(read(call, '6383')['items']) == 0
    # 「验证码」写在长说明的开头，后面的无名框也要认出来。
    assert len(read(call, '7301')['items']) == len(read(call, '7302')['items']) == 0
    assert '730164' not in json.dumps(read(call), ensure_ascii=False)
    for shown in (landing, call('tabs')):
        assert 'private-' not in json.dumps(shown, ensure_ascii=False), shown

    def hits(*names):
        time.sleep(.25)
        return [name for name in Site.hits if name in names]
    page = read(call)
    named = {item['name']: item for item in page['items']}
    assert named['验证码']['sensitive'] and named['短信验证码']['sensitive'] and named['银行卡']['sensitive'], named
    assert 'options' not in named['银行卡'] and any('您输入的是 …' in name for name in named), named
    for guess in ('private-', 'private-otpcode', '7788'):
        guessed = read(call, guess)
        assert not guessed['items'] and 'omitted' not in guessed, guessed
    slider, rich = named['验证码']['ref'], named['短信验证码']['ref']
    flip = find(read(call, '变身框'), '变身框')
    assert flip['value'] == 'flip-origin'
    result = bad(call('fill', flip['ref'], 'abc'), '用户自己')
    assert 'flip-origin' not in json.dumps(result), result
    page = read(call)
    assert find(page, '变身框')['sensitive'] is True
    for key in ('Backspace', 'Command+A', 'Space', 'ArrowUp'):
        bad(call('press', find(page, '变身框')['ref'], key), '用户自己')
    good(call('click', find(page, '变身框')['ref']))
    bad(call('press', text='Backspace'), '用户自己')
    for name in ('短信验证码', '验证码'):
        bad(call('press', next(item for item in page['items'] if item['name'] == name)['ref'], 'Backspace'), '用户自己')
    note = next(item for item in page['items'] if item['name'] == '支付口令')['ref']
    for key in ('Enter', 'Shift+Enter'):
        bad(call('press', note, key), '用户自己')
        bad(call('press', rich if rich.split(':')[0] == note.split(':')[0] else next(i for i in page['items'] if i['name'] == '短信验证码')['ref'], key), '用户自己')
    good(call('click', note))
    bad(call('press', text='Enter'), '用户自己')
    assert slider
    # 全选触发页面脚本把焦点挪进框架：一个字都不能进去，清空也一样。那个事件跟着下一帧画面发，早晚不定，多试几次。
    for _ in range(4):
        bad(call('fill', find(page, '全选就跑')['ref'], '中文内容'), '焦点')
        bad(call('clear', find(read(call), '全选就跑')['ref']), '焦点')
        page = read(call)
    assert hits('catcher') == [] and find(read(call), '全选就跑')['value'] == '原文', Site.hits
    page = read(call)
    bad(call('fill', find(page, '半路变身')['ref'], 'abcd'), '变成了密码')
    assert hits('midway3', 'midway4') == [], Site.hits
    page = read(call)
    bad(call('fill', find(page, '跳格一')['ref'], 'abc'), '焦点离开')
    assert hits('other') == [] and find(read(call), '旁边框')['value'] == '', Site.hits
    page = read(call)
    bad(call('fill_click', find(page, '限长框')['ref'], '1234', next_ref=find(page, '提交限长')['ref']), '未点击')
    page = read(call)
    bad(call('fill_click', find(page, '改钮框')['ref'], '12', next_ref=find(page, '提交改钮')['ref']), '已变化')
    page = read(call)
    bad(call('fill_click', find(page, '限长框')['ref'], '12', next_ref=find(page, '链接里的按钮', 'button')['ref']), '独立的原生按钮')
    page = read(call)
    bad(call('fill_click', find(page, '限长框')['ref'], '12', next_ref=find(page, '悬停就改')['ref']), '已拦下')
    assert hits('submit', 'switched', 'linked', 'hovered') == [], Site.hits
    page = read(call)
    good(call('fill_click', find(page, '限长框')['ref'], '12', next_ref=find(page, '提交限长')['ref']))
    assert hits('submit') == ['submit'], Site.hits
    bad(call('click', find(read(call), '换位甲')['ref']), '')
    assert hits('swap-a', 'swap-b') == [], Site.hits
    for _ in range(3):
        result = call('select', find(read(call), '轮换下拉')['ref'], '乙项')
        assert result.get('value') == '乙项' if result['ok'] else '选项刚变了' in result['error'], result
    page = read(call)
    bad(call('select', find(page, '提交限长')['ref'], '甲'), '不像下拉框')
    assert hits('submit') == ['submit'], Site.hits
    assert bad(call('select', find(page, '会反悔')['ref'], '反悔乙'), '没有接受')['value'] == '反悔甲'
    turn = find(page, '普通下拉')['ref']
    good(call('click', find(page, '变成卡')['ref']))
    result = bad(call('select', turn, '没有的'), '用户自己')
    assert 'private-' not in json.dumps(result), result
    result = good(call('select', find(page, '点了没用')['ref'], '上海港'))
    assert 'selected' not in result and 'note' in result, result
    result = good(call('select', find(page, '搜了没用')['ref'], '青岛港'))
    assert 'selected' not in result and 'note' in result, result
    result = good(call('select', find(page, '一点就收')['ref'], '上海'), value='上海港')
    assert 'selected' not in result and '完整的点击' in result['note'] and hits('shy') == [], result
    result = good(call('select', find(page, '选不了')['ref'], '厦门港'))
    assert 'selected' not in result and 'note' in result, result
    # 少打一个字时列表里只有相近的型号，不能误选；一字不差的那项要能确认选中。
    result = good(call('select', find(page, '型号')['ref'], 'AB12'), value='AB12')
    assert hits('model-AB12', 'model-AB120', 'model-AB10') == ['model-AB12'], (result, Site.hits)
    good(call('select', find(read(call), '型号')['ref'], 'BX-7'), selected='BX-7', value='BX-7')
    page = read(call)
    good(call('select', find(page, '来得晚')['ref'], '大连港'), selected='大连港 CNDLC', value='大连港 CNDLC')
    assert hits('hot') == [], Site.hits
    good(call('navigate', url=base + 'guard'))
    result = bad(call('select', find(read(call), '点了没用')['ref'], '外面的字'), '没有唯一匹配')
    assert result['options'] == ['上海港', '宁波港'] and hits('stray') == [], (result, Site.hits)
    page = read(call)
    bad(call('fill_click', find(page, '失焦换新')['ref'], '12', next_ref=find(page, '提交换新')['ref']), '已拦下')
    assert hits('reswap') == [], Site.hits
    page = read(call)
    bad(call('fill_click', find(page, '限长框')['ref'], '12', next_ref=find(page, '一按就没')['ref']), '没有收到完整的点击')
    Site.hits.clear()
    good(call('navigate', url=base + 'guard'))
    assert '完整的点击' in good(call('click', find(read(call), '一按就没')['ref']))['note'] and hits('vanish') == ['vanish']
    bad(call('select', find(read(call), '没加载的下拉')['ref'], '同名项'), '没有')
    assert hits('list') == [], Site.hits
    good(call('scroll', y=-9000))
    shot = good(call('screenshot'))
    seen = colors(shot['path'])
    for name, color in {'验证码': (2, 0, 2), '卡号和封闭组件': (0, 2, 0), '隐藏角色': (0, 2, 2), '自绘': (2, 2, 0), '各种框架': (0, 0, 2),
                        '正文回显': (2, 0, 0)}.items():
        assert seen.get(color, 0) < 20, (name, seen, shot)
    assert seen.get((2, 1, 0), 0) > 500, ('普通内容也没了', seen, shot)
    assert '空白' in shot['note'], shot
    bad(call('select', find(read(call), '会跳走的下拉')['ref'], '同名项'), '跳转')
    assert hits('trap') == [], Site.hits
    assert find(read(call), '同名项')
    print('PASS 反例：敏感字段、换页、失焦、截断、换位、重排、别的列表、截图遮盖', flush=True)


def check_editing(call, base):
    page = read(call)
    good(call('fill', find(page, '件数')['ref'], '34'), value='34')
    good(call('fill', find(page, '收货人')['ref'], '宁波测试公司 A-1'), value='宁波测试公司 A-1')
    good(call('fill', find(page, '收货人')['ref'], 'TOWER TEST'), value='TOWER TEST')
    good(call('select', find(page, '包装类型')['ref'], 'CARTON'), selected='CARTON', value='CARTON')
    good(call('select', find(page, '目的港')['ref'], 'shanghai'), selected='SHANGHAI', value='SHANGHAI')
    assert 'PALLET' in bad(call('select', find(page, '包装类型')['ref'], 'A'), '唯一匹配')['options']
    bad(call('select', find(page, '贸易条款')['ref'], 'EXW'), '没有唯一匹配')
    good(call('select', find(page, '贸易条款')['ref'], 'CIF'), selected='CIF', value='CIF')  # 下拉还开着时直接点，不会先关掉
    good(call('select', find(page, '付款方式')['ref'], '到付'), selected='到付')
    assert find(read(call, '付款'), '付款方式')['shown'] == '到付'
    page = read(call)
    good(call('select', find(page, '请选择船东')['ref'], '船东乙'), selected='船东乙')
    assert find(read(call, '船东乙'), '船东乙')
    page = read(call)
    good(call('select', find(page, '柜型')['ref'], '40HQ'), value='40HQ')
    bad(call('select', find(page, '柜型')['ref'], '45HQ'), '不可选')
    bad(call('click', find(page, '柜型')['ref']), 'select')
    good(call('fill', find(page, '开船日', 'date')['ref'], '2026-12-31'), value='2026-12-31')
    bad(call('fill', find(page, '开船日', 'date')['ref'], '12/31'), '不接受')
    long = '第一行\n' + '很长的备注' * 60
    good(call('fill', find(page, '备注')['ref'], long), value=long)
    good(call('fill', find(page, '富文本')['ref'], '新内容'), value='新内容')
    good(call('fill', find(page, '毛重')['ref'], '12500'))
    good(call('press', find(page, '毛重')['ref'], 'Tab'))
    assert find(read(call, '毛重'), '毛重')['value'] == '12,500'
    page = read(call)
    bad(call('fill', find(page, '顽固输入')['ref'], '新值'), '没有接受')
    bad(call('fill', find(page, '单号')['ref'], 'x'), '只读')
    bad(call('fill', find(page, '停用项')['ref'], 'x'), '禁用')
    bad(call('fill', find(page, '验证码')['ref'], '1234'), '用户自己')
    bad(call('fill', find(page, '登录密码')['ref'], 'x'), '用户自己')
    bad(call('click', find(page, '附件')['ref']), 'upload')
    bad(call('click', find(page, '被挡按钮')['ref']), '遮挡')
    bad(call('click', find(page, '会动的按钮')['ref']), '一直在移动')
    good(call('click', find(page, '同意条款', 'checkbox')['ref']))
    assert find(read(call, '同意'), '同意条款', 'checkbox')['checked'] is True
    print('PASS 修改：数字、中英文、联想、无角色下拉、原生下拉、日期、长文、格式化、拒绝类', flush=True)


def check_saving(call, base):
    result = good(call('click', find(read(call), '保存草稿')['ref']))
    good(call('wait', text='草稿已保存'))
    good(call('reload'))
    page = read(call)
    for name, value in [('件数', '34'), ('收货人', 'TOWER TEST'), ('包装类型', 'CARTON'), ('目的港', 'SHANGHAI'), ('柜型', '40HQ')]:
        assert find(page, name)['value'] == value, (name, find(page, name))
    good(call('clear', find(page, '收货人')['ref']), value='')
    print('PASS 保存草稿、刷新后核对、清空', result.get('appeared'), flush=True)


def check_moving(call, base):
    page = read(call)
    old = find(page, '收货人')['ref']
    result = good(call('click', find(page, '第二页', 'link')['ref']), navigated=True)
    assert result['url'] == base + 'second', result
    bad(call('fill', old, 'x'), '引用失效')
    assert find(read(call), '第二页正文')
    good(call('back'), url=base)
    good(call('forward'), url=base + 'second')
    good(call('navigate', url=base + 'go'), redirected=True, url=base + 'second?token=…&page=3')
    good(call('back'))
    page = good(call('navigate', url=base)) and read(call)
    good(call('click', find(page, '会跳转的链接')['ref']), navigated=True)
    good(call('navigate', url=base))
    good(call('click', find(read(call), '脚本跳转')['ref']), navigated=True)
    # 等下载的工夫里网页又跳去一个回得慢的网址：等它到了，文件和跳转一起报，不能只说「还在加载」。
    good(call('navigate', url=base + '?export'))
    both = good(call('click', find(read(call), '脚本跳转')['ref']), navigated=True, url=base + 'late')
    assert [Path(kept).name for kept in both['downloaded']] == ['导出.csv'] and 'loading' not in both, both
    good(call('navigate', url=base))
    result = good(call('click', find(read(call), '新标签页')['ref']))
    assert 'opened' in result, result
    good(call('tab', text='2'))
    assert find(read(call), '第二页正文')
    good(call('tab', text='1'))
    good(call('navigate', url=base + 'slow'), loading=True)
    assert find(read(call), '慢页正文')
    good(call('navigate', url=base))
    print('PASS 点链接、跳转、前进后退、新标签、慢页面', flush=True)


def check_pointing(call, base):
    page = read(call)
    good(call('hover', find(page, '更多')['ref']))
    good(call('click', find(read(call), '悬停菜单项')['ref']))
    assert find(read(call, '点到菜单'), '点到菜单')
    good(call('scroll', y=600))
    good(call('scroll', find(read(call), '内部顶部')['ref'], y=300))
    good(call('click', find(read(call), '底部按钮')['ref']))
    assert find(read(call, '点到底部'), '点到底部')
    good(call('press', text='Home'))
    shot = good(call('screenshot'))
    assert Path(shot['path']).stat().st_size > 5000 and shot['width'] > 200, shot
    print('PASS 悬停、滚动、按键、截图', shot['path'], flush=True)


def same_language(bench, chinese):
    """请求头和网页脚本读到的语言要一致；临时空间按无痕规则只给第一种。"""
    asked = [part.split(';')[0] for part in Site.told['Accept-Language'].split(',')]
    seen = json.loads(bench.tell('eval', text='JSON.stringify(navigator.languages)')['value'])
    assert asked == seen and ('zh-CN' in asked) == chinese, (asked, seen)


def check_windows(bench, call, base):
    """和普通 Chrome 一样：自报身份、新窗口和原网页连着、PDF 预览、网站自带的登录框。"""
    good(call('navigate', url=base + 'windows'))
    assert re.search(r'\) Chrome/\d+\.0\.0\.0 Safari/537\.36$', Site.told['User-Agent']), Site.told
    same_language(bench, chinese=False)

    def follow(name):
        """点开新窗口并切过去；回来时原网页还在第 1 个标签。"""
        good(call('tab', text='1'))
        result = good(call('click', find(read(call), name)['ref']))
        note = result.get('opened') or good(call('wait', text='拿到窗口')) and read(call)['opened']
        good(call('tab', text=re.search(r'第 (\d+) 个', note)[1]))
        return note
    follow('开窗口')
    assert find(read(call), '关掉自己')
    good(call('tab', text='1'))
    assert find(read(call), '子窗口回话'), '子窗口联系不上原网页'
    follow('先开后跳')
    bad(call('click', find(read(call), '关掉自己')['ref']), '网页关掉了这个窗口')
    assert find(read(call), '子窗口回话'), '关掉后没有回到原网页'
    follow('先开后写')
    assert find(read(call), '先开后写的内容')
    # 没换过网址的空白窗口里，也要认出黄底要保持原样。
    assert until(lambda: bench.tell('eval', text='document.querySelector("p").dataset.towerTone')['value'] == 'keep'), '空白窗口里没有变深色的脚本'
    follow('提交到新窗口')
    assert find(read(call), '收到 no=BL123'), '提交的内容丢了'
    follow('预览提单')
    page = read(call)
    assert 'PDF' in page['note'] and page['url'].startswith('blob:'), page
    assert until(lambda: colors(good(call('screenshot'))['path']).get((2, 2, 2), 0) > 2000), 'PDF 截出来是空的'
    # 用户自己点开的新窗口直接切过去；窗口关掉就回来，Tower 主窗口不受影响。
    good(call('tab', text='1'))
    count = bench.tell('state')['tabs']
    good(call('release'))
    spot = 'JSON.stringify((r => [r.x + r.width / 2, r.y + r.height / 2])(document.querySelector("button").getClientRects()[0]))'
    x, y = json.loads(bench.tell('eval', text=spot)['value'])
    bench.tell('tap', x=x, y=y)
    state = lambda: bench.tell('state')
    assert until(lambda: (lambda now: now['url'] == base + 'child' and now['address'] == now['url'] and now['tabs'] == count + 1)(state())), state()
    assert until(lambda: bench.tell('eval', text='document.querySelector("button") ? "有" : "没有"')['value'] == '有'), '子窗口的按钮没出来'
    x, y = json.loads(bench.tell('eval', text=spot)['value'])
    bench.tell('tap', x=x, y=y)
    assert until(lambda: (lambda now: now['url'] == base + 'windows' and now['tabs'] == count and now['closing'] == 0)(state())), state()
    # 按着 Command 点链接：另开标签放后台，正在看的不动。
    link = spot.replace('"button"', '"a[href=\\"/child\\"]"')
    x, y = json.loads(bench.tell('eval', text=link)['value'])
    state = bench.tell('tap', x=x, y=y, value=1)
    assert state['url'] == base + 'windows' and state['tabs'] == count + 1, state
    # 右键点链接：有 Chrome 里最常用的两项，新标签同样放后台。
    menu = bench.tell('menu', x=x, y=y, text='在新标签页中打开链接')['value'].split('|')
    assert menu[:2] == ['在新标签页中打开链接', '复制链接地址'], menu
    state = bench.tell('state')
    assert state['url'] == base + 'windows' and state['tabs'] == count + 2, state
    # 后台标签里的网站要登录：当时没处弹框，切过去会再问一次，不能只剩一张白页。
    x, y = json.loads(bench.tell('eval', text=link.replace('/child', '/private'))['value'])
    bench.tell('menu', x=x, y=y, text='在新标签页中打开链接')
    bench.tell('show', pane='test:a')
    bad(call('navigate', url=base + 'private'), '要求输入账号密码')
    assert find(read(call), '没有登录')
    bench.tell('dialogs', value=1)
    # 填登录框要和切标签同时进行，这里直接走底层交换。
    turning = threading.Thread(target=agent.exchange, args=(dict(pane='test:a', sid=sid('test:a'), action='tab', ref='', text=str(count + 3)),))
    turning.start()
    assert '要求输入账号密码' in bench.tell('login', user='u', word='p')['value']
    turning.join()
    bench.tell('dialogs', value=0)
    bench.tell('show', pane='test:a')
    assert find(read(call), '登录成功')
    print('PASS 身份、新窗口往来、提交、PDF 预览、用户点开、关窗口、网站登录框', flush=True)


class Login:
    """登录验收用的手势：打开登录页、替用户存账号、点登录后核对网站收到的内容。"""
    def __init__(self, bench, call, base):
        self.bench, self.call, self.base = bench, call, base

    def opened(self, mode='', site=''):
        good(self.call('navigate', url=f'{site or self.base}login{mode}'))
        page = read(self.call)
        user = find(page, '验证码' if mode == '?tabs' else '账号', 'textbox')['ref']
        return page, user, find(page, '密码', 'textbox')['ref'] if mode != '?step' else ''

    def press(self, name):
        return self.call('click', find(read(self.call), name, 'button')['ref'])

    def enter(self, user, word):
        Site.saved = {}
        good(self.press('进入系统'))
        assert Site.saved.get('user') == user and Site.saved.get('pass') == word, (user, Site.saved)

    def save(self, way, **values):
        """way 为 1 点网页上方的提示；为 0 先打开「公司、账号与常用站…」再点里面的钥匙，点完弹层要收起。"""
        assert way or self.bench.tell('details')['details'], '弹层没打开'
        answer = self.bench.tell('account', value=way, **values)
        assert not answer['details'], '点了钥匙弹层还开着'
        return answer['value']

    def bar(self):
        return self.bench.tell('state')['bar']

    def beside(self):
        """切到另一个会话，把它的浏览器打开。"""
        self.bench.tell('show', pane='test:b')
        return self.bench.tell('panel', value=1)

    def unseen(self, *replies):
        """返回内容和截图里都没有密码；底色标出来的那几处在图里是空白，页面其余部分照常。"""
        assert 'private-' not in json.dumps(replies, ensure_ascii=False), replies
        shot = good(self.call('screenshot'))
        seen = colors(shot['path'])
        assert seen.get((2, 0, 2), 0) < 20 and seen.get((2, 1, 0), 0) > 500, (seen, shot)


def login_asking(on):
    """没存过：只在等着登录的那个会话、那一页请用户存；取消和离开都收起，会话 AI 再要登录时才又出现。"""
    page, user, word = on.opened()
    assert '没存过' in page['login'], page
    bad(on.call('fill', word, 'abc'), 'login')
    bad(on.call('login', user, next_ref=word), '存账号')
    asking = '会话 AI 要登录 127.0.0.1，还没存过账号|存账号'
    assert on.bar() == asking, on.bench.tell('state')
    assert on.beside()['bar'] == '' and on.bench.tell('show', pane='test:a')['bar'] == asking, on.bench.tell('state')
    on.save(1, user='someone', word=WORD, text='取消')
    assert on.bar() == '', on.bench.tell('state')
    bad(on.call('login', user, next_ref=word), '存账号')
    assert on.bar() == asking, '取消了不该当成存过'
    good(on.call('navigate', url=on.base + 'second'))
    page, user, word = on.opened()
    assert on.bar() == '', '回到同一个网址，没人要登录也冒出来了'
    bad(on.call('login', user, next_ref=word), '存账号')
    # 没填全不算存过：带着填好的账号再问一次。
    on.save(1, user='someone', word='', text='保存')
    shown = on.save(1, word=WORD, text='保存')
    assert '账号和密码都要填' in shown and 'someone' in shown, shown
    assert '127.0.0.1 的登录账号' in shown and '没选公司' in shown and '看不到密码' in shown, shown
    assert on.bar() == '', on.bench.tell('state')


def login_filling(on):
    """指错了框一个字都不填；填对了，网站收到的一字不差。"""
    page, user, word = on.opened()
    assert '用户存过' in page['login'], page
    bad(on.call('login', user, next_ref=find(page, '备注')['ref']), '没有密码框')
    bad(on.call('login', find(page, '念出来')['ref']), '输入框')
    page, user, word = on.opened('?code')
    for name in ('短信验证码', '图形验证码', '请看图填写'):
        bad(on.call('login', find(page, name)['ref'], next_ref=word), '像是验证码')
    every = "Array.from(form.querySelectorAll('input'), box => box.value).join('')"
    assert on.bench.tell('eval', text=every)['value'] == ''
    page, user, word = on.opened()
    result = good(on.call('login', user, next_ref=word), filled=['账号', '密码'])
    assert WORD not in str(result) and 'private-' not in json.dumps(result), result
    assert find(read(on.call), '账号', 'textbox')['value'] == 'someone'
    on.enter('someone', WORD)


def login_hiding(on):
    """网页自己把密码显示出来：切成明文、写进正文标题和别的框、弹窗、带进网址。"""
    call = on.call
    page, user, word = on.opened()
    good(call('login', user, next_ref=word))
    good(on.press('显示密码'))
    assert on.bench.tell('eval', text='pass.type')['value'] == 'text'
    good(on.press('念出来'))
    for again in range(2):
        assert not read(call, 'private-')['items'], '能靠筛选猜出密码'
        page = read(call)
        field, box = find(page, '密码', 'textbox'), find(page, '回显框')
        assert field['sensitive'] is True and 'value' not in field and box['value'] == '?p=…', (field, box)
        names = [item['name'] for item in page['items']]
        assert '您的密码是 … 请记好' in names and 'Password…' in names and page['title'] == '密码 …', page
        bad(call('fill', field['ref'], 'x'), '用户自己')
        bad(call('press', field['ref'], 'Backspace'), '用户自己')
        kept = bad(call('fill', box['ref'], 'abc'), '值还是原来的')
        assert kept['value'] == '?p=…', kept
        on.unseen(kept, call('tabs'))
        if not again:
            good(call('release'))  # 归还以后重新接管，照样认得
    result = bad(on.press('弹出来'), '密码 … 不对')
    assert 'private-' not in json.dumps(result), result
    # 自检时内核的数据放在系统给这个用户的临时目录（65537 就是问它在哪），按进程号命名。
    logs = list(Path(os.confstr(65537), f'tower-chromium-check-{on.bench.process.pid}').rglob('chrome_debug.log'))
    assert logs and all('private-' not in log.read_text(errors='replace') for log in logs), ('网页打印的内容进了内核日志', logs)
    page, user, word = on.opened('?get')
    good(call('login', user, next_ref=word))
    result = good(on.press('进入系统'))
    assert 'user=someone&x=…&note=' in result['url'] and 'private-' not in json.dumps([result, call('tabs'), read(call)]), result


def login_counting(on):
    """半小时最多填三次，打到一半停下的也算；剩在框里的半截一样看不到。用户重新存过就重新算，密码留空表示不改。"""
    page, user, word = on.opened()
    bad(on.call('login', user, next_ref=word), '3 次')
    assert find(read(on.call), '账号', 'textbox')['value'] == ''
    on.save(0, word='', text='保存')
    for turn in range(3):
        page, user, word = on.opened('?swap')
        bad(on.call('login', user, next_ref=word), '密码没有填好')
    assert on.bench.tell('eval', text='pass.value')['value'] == WORD[:5]
    good(on.press('显示密码'))
    page = read(on.call)
    assert 'value' not in find(page, '密码', 'textbox') and WORD[:5] not in json.dumps(page), page
    on.unseen()
    page, user, word = on.opened('?swap')
    bad(on.call('login', user, next_ref=word), '3 次')
    on.save(0, word='', text='保存')
    page, user, word = on.opened('?cut')
    bad(on.call('login', user, next_ref=word), '没有原样接受')
    good(on.press('显示密码'))
    on.unseen(read(on.call))
    # 账号框没写名字、上方页签以「验证码」结尾也不碍事；账号和密码一样也能填。
    page, user, word = on.opened('?tabs')
    good(on.call('login', user, next_ref=word), filled=['账号', '密码'])
    on.enter('someone', WORD)
    on.save(0, user='private-same', word='private-same', text='保存')
    page, user, word = on.opened()
    good(on.call('login', user, next_ref=word), filled=['账号', '密码'])
    on.enter('private-same', 'private-same')
    on.save(0, user='someone', word=WORD, text='保存')


def login_spreading(on):
    """密码跟着提交去了新窗口：那一页收掉重开、换别的会话来看、存进磁盘的网址，都不带它。"""
    call, bench = on.call, on.bench

    def echoed(call):
        page = read(call)
        assert '您填的是 … 对吗' in [item['name'] for item in page['items']] and find(page, '回显')['value'] == '?p=…', page
        assert page['title'] == '收到 …' and 'x=…' in page['url'], page
        return page
    page, user, word = on.opened('?blank')
    count = bench.tell('state')['tabs']
    good(call('login', user, next_ref=word))
    result = good(on.press('进入系统'))
    assert str(count + 1) in result['opened'], result
    good(call('tab', text=str(count + 1)))
    on.unseen(result, echoed(call), call('tabs'))
    bench.tell('eval', text='globalThis.mine = 1')
    good(call('release'))
    other = bench.session('test:b')
    good(other('navigate', url=f'{on.base}echo?x={urllib.parse.quote(WORD)}'))
    echoed(other)
    on.beside()
    bench.tell('evict')
    stored = bench.tell('show', pane='test:a') and bench.tell('stored')['value']
    assert '/echo ' in stored and 'private-' not in stored, stored
    assert 'private-' not in json.dumps(call('tabs')) and echoed(call)
    assert bench.tell('eval', text='typeof mine')['value'] == 'undefined', '网页没有收掉过，这一步没验到'
    on.unseen()
    good(call('tab', text=str(count)))


def login_elsewhere(on):
    """分两步填的网站；换个端口、换家公司都是另一回事，不会拿错账号去填。"""
    call = on.call
    page, user, _ = on.opened('?step')
    good(call('login', user), filled=['账号'])
    good(on.press('进入系统'))
    good(call('login', find(read(call), '密码', 'textbox')['ref']), filled=['密码'])
    on.enter('someone', WORD)
    with served(0) as other:
        page, user, word = on.opened(site=other)
        assert '没存过' in page['login'], page
        bad(call('login', user, next_ref=word), '存账号')
    good(call('company', text='甲公司'), company='甲公司')
    page, user, word = on.opened()
    bad(call('login', user, next_ref=word), '没选公司时存过')
    assert '「甲公司」' in on.save(0, user='jia', word='private-jia', text='保存')
    good(call('login', user, next_ref=word), filled=['账号', '密码'])
    on.enter('jia', 'private-jia')
    on.save(0, text='删除')
    page, user, word = on.opened()
    bad(call('login', user, next_ref=word), '存账号')


def login_system(on):
    """8090 系统用账号文件里的，公司框也填上。端口被别的程序占着就跳过。"""
    try:
        with served(8090) as system:
            account = dict(company='甲公司', company_field='JIA', login_url=system + 'login', role='测试', account='jia8090', password='private-8090')
            elsewhere = dict(account, login_url='http://127.0.0.2:8090/login', role='正式', account='wrong', password='private-wrong')
            on.bench.tell('accounts', text=json.dumps([elsewhere, account]))
            page, user, word = on.opened('?org', system)
            assert '用户存过' in page['login'], page
            result = good(on.call('login', user, next_ref=word), filled=['公司', '账号', '密码'], account='测试（账号 2）')
            assert 'private-' not in json.dumps(result), result
            on.enter('jia8090', 'private-8090')
            assert Site.saved['org'] == 'JIA', Site.saved
    except OSError as error:
        print(f'SKIP 代登录：8090 系统没有验，端口开不了（{error}）', flush=True)


# 自检的内核资料放哪：系统给每个用户的临时目录，不跟着 TMPDIR 走。
PROFILES = Path(subprocess.run(['getconf', 'DARWIN_USER_TEMP_DIR'], capture_output=True, text=True).stdout.strip())
KERNELS = {'99.0.1+g1111111+chromium-99.0.1.1': '更旧', '100.0.2+g2222222+chromium-100.0.2.2': '上一版', '999.0.0+g3333333+chromium-999.0.0.0': '更新'}


def check_carried(family):
    """换了内核版本，第一次开网页就把上一版的网站登录带过来，不用每家重新登；别的版本留下的都不动。"""
    mine = [folder for folder in family.iterdir() if folder.name not in KERNELS]
    assert [(folder / 'carried').read_text() for folder in mine] == ['上一版'], ('上一版的网站登录没带过来', mine)
    assert {version: (family / version / 'carried').read_text() for version in KERNELS} == KERNELS, '动了别的版本留下的资料'
    print('PASS 换内核版本带上网站登录', flush=True)


def check_login(bench, call, base):
    """用存好的账号登录：会话 AI 只指框，密码由 App 填；网页怎么把它显示出来，会话 AI 都读不到。"""
    on = Login(bench, call, base)
    for step in (login_asking, login_filling, login_hiding, login_counting, login_spreading, login_elsewhere, login_system):
        step(on)
        print(f'PASS 代登录：{step.__doc__}', flush=True)


def fetched(call):
    """没当场报的下载，读到补报为止；后台标签和降了优先级的进程都会慢几秒。"""
    end = time.monotonic() + 8
    while True:
        files = read(call).get('downloaded', [])
        if files or time.monotonic() > end:
            return [Path(path).name for path in files]
        time.sleep(.3)


def check_files(bench, call, base):
    """和普通 Chrome 一样直接存进下载目录，不弹面板；会话 AI 拿得到存在哪。"""
    good(call('navigate', url=base + 'windows'))
    count = bench.tell('state')['tabs']
    page = read(call)
    first = good(call('click', find(page, '下载账单', 'link')['ref']))['downloaded']
    assert [Path(path).name for path in first] == ['账单.csv'] and Path(first[0]).read_text() == '提单,金额', first
    assert subprocess.run(['xattr', first[0]], capture_output=True, text=True).stdout.count('com.apple.quarantine') == 1
    second = good(call('click', find(page, '新窗口下载', 'link')['ref']))
    assert [Path(path).name for path in second.get('downloaded', [])] == ['账单 (1).csv'], second
    # 网站生成文件要一会儿：新标签还没到网址，它下完会自己关，不能先报「开了新标签」。
    late = good(call('click', find(page, '新窗口慢下载', 'link')['ref']))
    assert [Path(path).name for path in late.get('downloaded', [])] == ['迟.csv'] and 'opened' not in late, late
    third = good(call('click', find(page, '导出')['ref']))
    third = third if 'downloaded' in third else read(call)
    assert Path(third['downloaded'][0]).read_text() == '本机', third
    # 断线要说没下成，名字也要让出来；大文件没下完就先说一声，之后的动作不陪着等、也不把它算成自己的。
    page = read(call)
    for _ in range(2):
        broken = good(call('click', find(page, '断开的下载', 'link')['ref']))
        assert broken.get('download_failed') == ['断开.csv'] and 'downloading' not in broken, broken
    page = read(call)
    broken = good(call('fill_click', find(page, '单号', 'textbox')['ref'], 'BL1', next_ref=find(page, '按单号下')['ref']))
    assert broken.get('download_failed') == ['断开.csv'], broken
    # 网页先弹窗、用户点完才开始下：控制当时停了，这份仍是会话 AI 点出来的，再读时要告诉它。
    bad(call('click', find(read(call), '先弹窗再下')['ref']), '开始导出')
    assert fetched(call) == ['账单 (2).csv']
    page = read(call)
    slow = good(call('click', find(page, '慢慢下', 'link')['ref']))
    assert slow.get('downloading') == ['慢.csv'] and 'downloaded' not in slow, slow
    start = time.monotonic()
    quick = good(call('hover', find(page, '导出')['ref']))
    assert time.monotonic() - start < 3 and 'downloading' not in quick, (time.monotonic() - start, quick)
    assert fetched(call) == ['慢.csv']
    result = good(call('navigate', url=base + 'file'))
    assert [Path(path).name for path in result['downloaded']] == ['账单 (3).csv'], result
    time.sleep(.5)
    state = bench.tell('state')
    assert state['tabs'] == count and state['url'] == base + 'windows', state
    page = read(call)
    assert 'downloaded' not in page and 'opened' not in page, page
    # 别的标签自己下东西，不能让正在打开的网页误报成功。
    good(call('new_tab', url=base + 'later'))
    good(call('tab', text='1'))
    late = good(call('navigate', url=base + 'late'))
    assert late['url'] == base + 'late' and 'downloaded' not in late, late
    assert fetched(call) == ['账单 (4).csv']
    # 用户自己下的不告诉会话 AI；窗口收起时 AI 换过页，用户再打开照样能点。
    bench.tell('window', value=0)
    good(call('navigate', url=base + 'windows'))
    good(call('release'))
    bench.tell('window', value=1)
    spot = 'JSON.stringify((r => [r.x + r.width / 2, r.y + r.height / 2])(document.querySelector("a[href=\\"/file\\"]").getClientRects()[0]))'
    x, y = json.loads(bench.tell('eval', text=spot)['value'])
    bench.tell('tap', x=x, y=y)
    assert until(Path(first[0]).with_name('账单 (5).csv').exists), (x, y, bench.tell('state'))
    bench.tell('show', pane='test:a')
    page = read(call)
    assert 'downloaded' not in page, page
    print('PASS 下载：附件、新窗口、本机生成、下载链接、断线、慢的、别的标签的、用户自己的', flush=True)


def check_widgets(call, base):
    good(call('navigate', url=base + 'widgets'))
    page = read(call)
    switch = find(page, '自动续舱开关', 'switch')
    assert switch['checked'] is True, switch
    good(call('click', switch['ref']), checked=False)
    assert find(read(call), '自动续舱开关', 'switch')['checked'] is False
    page = read(call)
    good(call('select', find(page, '建议港口')['ref'], 'Ningbo'), value='CNNGB')
    assert '宁波 Ningbo' in bad(call('select', find(page, '建议港口')['ref'], '青岛'), '没有唯一匹配')['options']
    rows = [item['row'] for item in page['items'] if item['name'] in ('Select row', '编辑')]
    assert ['BL1001' in row for row in rows] == [True, True, False, False], rows
    good(call('click', [item for item in page['items'] if item['name'] == 'Select row'][1]['ref']), checked=True)
    good(call('click', find(page, '选日期')['ref']))
    bad(call('click', find(page, '提交订舱')['ref']), 'Escape')
    good(call('press', text='Escape'))
    good(call('click', find(page, '提交订舱')['ref']))
    page = read(call)
    assert find(page, '已提交订舱')
    good(call('fill', find(page, '页底备注')['ref'], '看得见'))
    started = time.monotonic()
    good(call('navigate', url=base + 'busy'), loading=True)
    page = read(call)
    good(call('fill', find(page, '备注')['ref'], '不陪着等'))
    good(call('click', find(page, '转圈页链接', 'link')['ref']), navigated=True)
    spent = time.monotonic() - started
    assert spent < 9, f'一直转圈的网页拖慢了每一步：{spent:.1f} 秒'
    print('PASS 开关、建议框、表格行、浮层挡住、一直转圈的网页', flush=True)


SPOTS = """JSON.stringify([...document.querySelectorAll('[data-spot]')].map(node => { const box = node.getBoundingClientRect();
return [node.dataset.spot, 'keep' in node.dataset, ...[box.left, box.top, box.right, box.bottom].map(value => Math.round(value * devicePixelRatio))]; }))"""
LINEAR = [value / 255 / 12.92 if value <= 10 else ((value / 255 + .055) / 1.055) ** 2.4 for value in range(256)]


def look(bench):
    """从网页画面上量每一格：{名字: (要不要保持原样, 底色多亮, 字和底差几倍)}。亮度 0 是黑、1 是白；差不到 3 倍就看不清。"""
    spots = json.loads(bench.tell('eval', text=SPOTS)['value'])
    assert until(lambda: Path(bench.tell('shot')['value']).exists(), 30), '一直拍不出网页画面'
    data, start, size = bitmap(bench.folder / 'shot.png')
    width, height = (int.from_bytes(data[at:at + 4], 'little', signed=True) for at in (18, 22))
    stride, found = (width * size + 3) // 4 * 4, {}
    for name, keep, left, top, right, bottom in spots:
        assert 0 <= top < bottom <= abs(height) and 0 <= left < right <= width, (name, '不在画面里', left, top, right, bottom, width, height)
        shades = {}
        for y in range(top + 4, bottom - 4, 2):
            row = start + (y if height < 0 else height - 1 - y) * stride
            for x in range(left + 4, right - 4, 2):
                blue, green, red = data[row + x * size:row + x * size + 3]
                shade = round((.0722 * LINEAR[blue] + .7152 * LINEAR[green] + .2126 * LINEAR[red]) * 50)
                shades[shade] = shades.get(shade, 0) + 1
        ground = max(shades, key=shades.get)
        ink = max((shade for shade in shades if shades[shade] > sum(shades.values()) * .006), key=lambda shade: abs(shade - ground))
        found[name] = (keep, ground / 50, (max(ground, ink) / 50 + .05) / (min(ground, ink) / 50 + .05))
    return found


def creep(bench):
    """一点一点往下滚到底，和人滚的一样：每样东西都是先露个边再露全。"""
    for _ in range(40):
        if bench.tell('eval', text='scrollBy(0, 40), scrollY + innerHeight < document.documentElement.scrollHeight - 1 ? "没到" : "到底"')['value'] == '到底':
            return
    raise AssertionError('没有滚到底')


def check_dark(bench, call, base):
    """白底网页由内核画成深色。底色中等的块、图片底、图表要保持原样：内核只会把上面的深字提亮，那样就看不清了。"""
    wrong = lambda: [(name, round(ground, 2), round(gap, 1)) for name, (keep, ground, gap) in look(bench).items() if gap < 3 or (ground < .06) == keep]
    # 系统是浅色时也一样是深的；换系统深浅，已经打开的网页跟着改。
    good(call('navigate', url=base + 'dark'))
    for system in (1, 0, 1):
        bench.tell('system', value=system)
        assert until(lambda: not wrong()), ('换了系统深浅', system, wrong())
        good(call('navigate', url=base + 'dark'))
        assert until(lambda: not wrong()), (system, wrong())
        assert len(look(bench)) == 46, look(bench)
    # 刷新、网页自己跳到别的网站（换了进程）、再退回来，都还是深的。
    there = base.replace('127.0.0.1', 'localhost') + 'dark'
    for move in ('location.reload()', f'location.href = "{there}"', 'history.back()'):
        bench.tell('eval', text=f'setTimeout(() => {move}, 50)')
        time.sleep(.8)
        assert until(lambda: not wrong()), (move, wrong())
    # 后来才变的：换底色、渐变、晚到的组件和样式、鼠标经过、把窗口拖窄。
    good(call('navigate', url=base + 'dark?later'))
    time.sleep(1.5)
    good(call('hover', find(read(call), '鼠标经过')['ref']))
    assert until(lambda: not wrong()), wrong()
    assert bench.tell('eval', text='window.faults')['value'] == '0', '小框换成别的网站以后，脚本还在看旧内容，在网页里报错了'
    assert bench.tell('eval', text='window.caught')['value'] == '1', '照片上的字没标过就撤了，这一格没测到'
    assert bench.tell('eval', text='document.querySelectorAll("[contenteditable] [data-tower-tone]").length')['value'] == '0', '正在写的正文里多了标记，会跟着提交出去'
    try:
        bench.tell('width', value=700)
        assert until(lambda: int(bench.tell('eval', text='innerWidth')['value']) <= 420), ('没有拖窄', bench.tell('eval', text='innerWidth'))
        yellow = lambda: look(bench)['拖窄才变黄']
        assert until(lambda: yellow()[1] > .4 and yellow()[2] >= 3), yellow()
    finally:
        bench.tell('width', value=1240)
    for kind in ('plain', 'plain&old', 'behind', 'drifting', 'board'):
        good(call('navigate', url=base + 'dark?' + kind))
        assert until(lambda: not wrong()), (kind, wrong())
    # 透明的小框：盖着照片、视频的看得穿，照片原来多亮还是多亮；单独画着图表、写着字的看得清。过一会儿才放上视频的也一样。
    blocked = lambda: [(name, round(ground, 2), round(gap, 1)) for name, (over, ground, gap) in look(bench).items() if (abs(ground - .28) > .06 if over else gap < 3)]
    good(call('navigate', url=base + 'dark?sheet'))
    assert until(lambda: bench.tell('eval', text='window.placed')['value'] == '1')
    time.sleep(2)  # 白底是看清画布里画了什么以后才垫的，先等它看完
    assert until(lambda: not blocked()), ('透明的小框挡住了底下的', blocked())
    good(call('navigate', url=base + 'dark?stack'))
    time.sleep(5)  # 三秒半时才拿第二张画布去画
    assert until(lambda: not blocked()), ('别站小框里的画布不对', blocked())
    assert look(bench)['别站视频上的画布'][2] > 4, ('视频上的深色字被反成浅的', look(bench))
    count = lambda: json.loads(bench.tell('eval', text='JSON.stringify([window.moves, window.looks, window.flips])')['value'])
    for kind in ('below', 'over'):
        good(call('navigate', url=base + 'dark?' + kind))
        creep(bench)
        assert until(lambda: not wrong()), (kind, wrong())
        assert until(lambda: count() == (time.sleep(.6), count())[1]), (kind, '停下来以后还在一直重看', count())
    good(call('navigate', url=base + 'dark?own'))
    marks = lambda: bench.tell('eval', text='document.documentElement.style.colorScheme + document.querySelectorAll("[data-tower-tone]").length')['value']
    assert until(lambda: marks() == 'dark0'), ('网站自己的深色被改了', marks())
    assert until(lambda: not wrong()), wrong()
    # 网页还在往下传就已经是深的，不会先白一下。
    bench.tell('eval', text=f'location.href = "{base}drawing"')
    assert until(lambda: '还没传完' in bench.tell('eval', text='document.body?.innerText')['value'], 3)
    assert not wrong() and bench.tell('eval', text='document.readyState')['value'] == 'loading', wrong()
    good(call('navigate', url=base + 'dark?moving'))
    assert until(lambda: not wrong()), wrong()
    time.sleep(1)
    moves, looks, flips = count()
    time.sleep(1)  # 至少看一秒：慢一点的来回跳也要抓得到
    assert until(lambda: count()[0] - moves > 8), ('自检页自己没在动', moves, count())
    assert count()[1:] == [looks, flips], ('只是位置在动也重新看颜色，或者标记来回跳', moves, looks, flips, count())
    print('PASS 白底网页一出来就是深的：组件、内嵌框架、别的网站的框架都一致；黄底、灰底、图片、图表保持原样；看得清', flush=True)


def until(ready, seconds=20):
    """机器忙时系统通知、落盘都会晚到：等到为止，过了时限才算没有。"""
    end = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > end:
            return False
        time.sleep(.1)
    return True


def refused(call, words):
    try:
        raise AssertionError(('不该接上', call('tabs')))
    except PermissionError as error:
        assert words in str(error), (words, error)


def check_joining(bench, call, base):
    """没在 Mac 上点开过、刚开的、换了会话号的，都不用用户先去点开；锁着、关了窗口的不给接，并说清楚。"""
    second, third = bench.session('test:b'), bench.session('test:c')
    # 刚开的会话过一会儿才有会话号，有了马上能用。
    bench.tell('known', panes={'test:a': bench.sids['test:a'], 'test:b': bench.sids['test:b']})
    good(second('navigate', url=base))
    refused(third, '点开一次本会话')
    bench.tell('known', panes=bench.sids)
    good(third('tabs'))
    # /clear、/resume 之后同一个窗口换了会话号：跟着换，旧号不能再用；上个会话留着网页的，要用户点头才接手。
    old = dict(pane='test:c', sid=bench.sids['test:c'], ref='', text='')
    for pane in ('test:b', 'test:c'):
        bench.sids[pane] += '-later'
    bench.tell('known', panes=bench.sids)
    good(third('tabs'))
    refused(lambda action: agent.exchange(dict(old, action=action)), '点开一次本会话')
    bad(second('snapshot'), '换了会话')
    bench.tell('show', pane='test:b')
    bench.tell('panel', value=1)
    bench.tell('takeover')
    assert find(read(second), '件数')
    bench.tell('show', pane='test:a')
    # 锁着：接上了的不能操作，没接上的也不给接。
    bench.sids['test:c'] += '-again'
    bench.tell('known', panes=bench.sids)
    bench.tell('lock', value=1)
    bad(second('tabs'), '锁着')
    refused(third, '锁着')
    bench.tell('lock', value=0)
    good(third('tabs'))
    # 关掉主窗口就都收回，不给接；重新打开就接得上，不靠网页再报什么。
    bench.tell('close')
    refused(third, '点开一次本会话')
    bench.tell('window', value=1)
    good(agent.exchange(dict(pane='test:c', sid=bench.sids['test:c'], action='tabs', ref='', text='')))
    bench.tell('show', pane='test:a')
    good(call('navigate', url=base))
    print('PASS 接上会话：没点开过、刚开的、换了会话号、锁着、关了窗口', flush=True)


def check_offline(bench, call, base):
    """Tower 服务一天要重启很多次：短的等过去，长的说清是连不上，不能说成用户收回，更不能丢了控制。"""
    good(call('navigate', url=base))
    memo = find(read(call), '备注')['ref']
    bench.tell('offline', value=2)
    good(call('fill', memo, '重启时填的'), value='重启时填的')
    bench.tell('offline', value=8)
    bad(call('fill', memo, '不该写进去'), '连不上 Tower 服务')
    bench.tell('offline', value=0)
    # 控制还在，原来的引用接着用，不用重新读取。
    good(call('fill', memo, '回来接着填'), value='回来接着填')
    print('PASS 服务重启：短的等过去，长的说清原因，控制不丢', flush=True)


def check_video(bench, call, base):
    """B 站、抖音这类网站的视频放得出来：直接给文件的、一段段塞进来的都行；画面不被「变深色」改掉，声音也解得出来。全程静音。"""
    good(call('navigate', url=base + 'video'))
    told = lambda: json.loads(bench.tell('eval', text='told()')['value'])
    assert told()['file']['can'] == ['probably', True], ('内核说自己放不了这种视频', told())
    near = lambda seen, wanted: all(abs(a - b) <= 14 for a, b in zip(seen, wanted))
    red, blue = (224, 32, 32), (32, 64, 224)
    for name in ('file', 'pieces'):
        assert until(lambda: (now := told()[name])['frames'] > 10 and now['sound'] > 0), (name, '放不出来', told()[name])
        now = told()[name]
        assert near(now['seen'][:3], red) and near(now['seen'][4:7], blue), (name, '画面颜色不对', now)
    # 真正画到屏幕上的也要对：网页是白底、会变深，视频不能跟着变。
    bench.tell('shot')
    assert until(lambda: (bench.folder / 'shot.png').exists(), 30), '一直拍不出网页画面'
    for name in ('file', 'pieces'):
        x, y, width, height = told()[name]['box']
        for part, wanted in ((.25, red), (.75, blue)):
            seen = pixel(bench.folder / 'shot.png', x + width * part, y + height / 2)
            assert near(seen, wanted), (name, '屏幕上的颜色不对', seen, wanted)
    spot = bench.tell('eval', text='file.loop = false; file.pause(); file.currentTime = 1; new Promise(done => file.onseeked = () => done(file.currentTime))')['value']
    assert spot == '1', ('拖进度没到位', spot)
    bench.tell('eval', text='file.loop = true; file.play().then(() => 1)')
    def pace():
        start, clock = told()['file']['time'], time.monotonic()
        time.sleep(1.5)
        return (told()['file']['time'] - start) / (time.monotonic() - clock)
    # 排队工具、给「急」的任务让路，都会把自检压到后台档：系统把计时拖长近十倍，Chrome 放同一段也只有一成多的速度，这时量不出快慢。
    late = "(async () => { const from = performance.now(); for (let i = 0; i < 25; i++) await new Promise(done => setTimeout(done, 20)); return (performance.now() - from) / 500 })()"
    if held := float(bench.tell('eval', text=late)['value']) > 3:
        print('没量：自检正压在后台档，放得快不快要等正常档再跑', flush=True)
    assert held or until(lambda: .8 < pace() < 1.2, 12), ('没按正常速度放', pace())  # 刚好放完从头来的那一次不算
    print('PASS H.264 画面、AAC 声音都放得出来，拖进度照样放，颜色和原片一致', flush=True)


def check_theater(bench, call, base):
    """网页点全屏就占满屏幕，按 Esc、网页自己退出、网页跳走都回到原处，键盘还在网页上；会话 AI 点的不占用户的屏幕。"""
    good(call('navigate', url=base + 'theater'))
    good(call('click', find(read(call), '全屏')['ref']))
    size = lambda: json.loads(bench.tell('eval', text='JSON.stringify([innerWidth, innerHeight, !!document.fullscreenElement])')['value'])
    assert until(lambda: size()[2]) and bench.tell('state')['theater'] == [], ('会话 AI 点全屏占了用户的屏幕', bench.tell('state'))
    # 只铺满这一栏时，用户点进网页按 Esc 也退得出来。
    bench.tell('tap', x=200, y=300)
    bench.tell('escape')
    assert until(lambda: not size()[2]), '会话 AI 点出来的全屏，用户按 Esc 退不出来'
    raw = dict(pane='test:a', sid=sid('test:a'), ref='', text='')
    good(agent.exchange(dict(raw, action='release')))
    before = size()
    spot = 'JSON.stringify((r => [r.x + r.width / 2, r.y + r.height / 2])(document.querySelector("button").getBoundingClientRect()))'
    x, y = json.loads(bench.tell('eval', text=spot)['value'])
    for leave in (lambda: bench.tell('escape'), lambda: bench.tell('eval', text='document.exitFullscreen()'),
                  lambda: bench.tell('window', value=2), lambda: bench.tell('eval', text='setTimeout(() => location.reload(), 50)')):
        held = bench.tell('tap', x=x, y=y)
        width, height, clear = held['theater'] or (0, 0, 0)
        assert clear == 0 and until(lambda: size()[0] == width and height - 60 < size()[1] <= height and size()[2]), ('没有占满屏幕', held['theater'], size())
        time.sleep(11)  # 主窗口被挡住十秒后会停画，占满屏幕的这一页不能跟着停
        assert int(bench.tell('eval', text='new Promise(done => { let n = 0; const go = () => ++n > 5 ? done(n) : requestAnimationFrame(go); go(); setTimeout(() => done(0), 4000) })')['value']) > 5, '占满屏幕以后不画了'
        leave()
        assert until(lambda: size() == before and bench.tell('state')['theater'] == []), ('没有退回原处', before, size(), bench.tell('state'))
        assert until(lambda: bench.tell('state')['responder'] not in ('', 'NSWindow') and not bench.tell('state')['chatFocused']), ('键盘没还给网页', bench.tell('state'))
    # 会话 AI 拿着控制，但只是刚读完、刚滚动过、新网址还没打开、新网页换上了还在加载、正在等：
    # 用户点全屏照样占满屏幕，它手里这一步停下并说清原因；再要读、要换网址都先不给。
    with ThreadPoolExecutor(1) as pool:
        for done, doing in ((dict(action='snapshot'), None), (dict(action='scroll', y=40), None),
                            (dict(action='snapshot'), dict(action='navigate', url=base + 'hang')), (dict(action='snapshot'), dict(action='navigate', url=base + 'theater?slow')),
                            (dict(action='snapshot'), dict(action='wait', text='不会出现的字'))):
            good(agent.exchange(dict(raw, **done)))
            waiting = doing and pool.submit(agent.exchange, dict(raw, **doing))
            time.sleep(1 if doing else 0)
            held = bench.tell('tap', x=x, y=y)
            assert held['theater'] and until(lambda: size()[2]), ('会话 AI 没点过网页，用户点全屏却没占满屏幕', done, doing, held)
            if doing: bad(waiting.result(5), '用户正在全屏看')
            time.sleep(1)
            assert bench.tell('state')['theater'] and size()[2], ('用户的全屏被打断了', done, doing)
            if doing and doing.get('url', '').endswith('?slow'):
                assert '网页已经打开' in waiting.result()['error'], waiting.result()
                assert until(lambda: bench.tell('eval', text='String(window.rest)')['value'] == '加载完了'), '用户正看着的新网页，没加载完就被停了'
            if doing is None or doing['action'] == 'navigate':
                bench.tell('escape')
                assert until(lambda: size() == before and bench.tell('state')['theater'] == []), ('没有退回原处', size())
    for step in (dict(action='snapshot'), dict(action='navigate', url=base)):
        bad(agent.exchange(dict(raw, **step)), '用户正在全屏看')
    good(agent.exchange(dict(raw, action='tabs')))
    # 输入法正在选字时，Esc 是给输入法的。
    bench.tell('eval', text='document.querySelector("input").focus()')
    bench.tell('escape', value=1)
    assert bench.tell('state')['theater'] and size()[2], ('用户的全屏被收掉了', bench.tell('state'), size())
    bench.tell('escape')
    assert until(lambda: size() == before and bench.tell('state')['theater'] == []), ('没有退回原处', before, size(), bench.tell('state'))
    assert '全屏' in json.dumps(good(agent.exchange(dict(raw, action='snapshot'))), ensure_ascii=False)
    good(agent.exchange(dict(raw, action='release')))
    bench.tell('show', pane='test:a')
    print('PASS 网页全屏占满屏幕，Esc、自己退出、切回主窗口、网页跳走都退回原处；全屏时会话 AI 不打断', flush=True)


def check_resting(bench, call, base):
    """没人看得见时网页不再画：窗口收起、面板收起、切到别的会话。露出来接着画，键盘焦点还在原处，会话 AI 照样能操作。"""
    good(call('navigate', url=base + 'busy'))
    memo = find(read(call), '备注')['ref']
    good(call('release'))
    bench.tell('eval', text='globalThis.drawn = 0; globalThis.last = performance.now(); globalThis.gap = 0;'
               '(function draw() { drawn++; gap = Math.max(gap, performance.now() - last); last = performance.now(); requestAnimationFrame(draw) })(); 1')

    def frames():
        # tower-test 会降优先级，显示着也可能一秒只画十来帧；停了就是 0。
        before = int(bench.tell('eval', text='drawn')['value'])
        time.sleep(1)
        return int(bench.tell('eval', text='drawn')['value']) - before
    assert frames() > 3
    for hide, back in [(dict(op='panel', value=0), dict(op='panel', value=1)), (dict(op='show', pane='test:b'), dict(op='show', pane='test:a'))]:
        bench.tell('eval', text='gap = 0')
        bench.tell(**hide)
        time.sleep(2)
        bench.tell(**back)
        time.sleep(.5)
        # 两帧之间隔了这么久，说明中间没在画。
        assert float(bench.tell('eval', text='gap')['value']) > 1500 and frames() > 3, hide
    # 用户点进输入框，窗口收起再打开。
    spot = 'JSON.stringify((r => [r.x + r.width / 2, r.y + r.height / 2])(document.querySelector("input").getBoundingClientRect()))'
    x, y = json.loads(bench.tell('eval', text=spot)['value'])
    held = bench.tell('tap', x=x, y=y)['responder']
    # 切标签、关查找框以后，键盘直接回到网页，不用再点一下。
    bench.tell('address')
    assert bench.tell('state')['responder'] != held
    bench.tell('focus')
    assert until(lambda: bench.tell('state')['responder'] == held), ('键盘没回到网页', held, bench.tell('state'))
    bench.tell('window', value=0)
    assert frames() > 3, '刚收起就停，来回切窗口会闪'
    time.sleep(10)
    assert frames() == 0 and bench.tell('state')['responder'] != held
    raw = dict(pane='test:a', sid=sid('test:a'))
    memo = find(agent.exchange(dict(raw, action='snapshot', ref='', text='')), '备注')['ref']
    assert good(agent.exchange(dict(raw, action='fill', ref=memo, text='收起时填的')))['value'] == '收起时填的'
    bench.tell('eval', text='document.body.style.background = "rgb(255,0,0)"')
    shot = colors(good(agent.exchange(dict(raw, action='screenshot', ref='', text='')))['path'])
    # 底色只铺在正文那一条，不会占满整张图。
    assert shot.get((2, 0, 0), 0) > 3000, ('停画时截到的不是现在的网页', shot)
    good(agent.exchange(dict(raw, action='release', ref='', text='')))
    time.sleep(.3)
    assert frames() == 0
    bench.tell('window', value=1)
    assert until(lambda: bench.tell('state')['responder'] == held), ('窗口回来，键盘焦点没还给网页', held, bench.tell('state'))
    assert bench.tell('eval', text='document.activeElement.tagName')['value'] == 'INPUT' and frames() > 3
    # 收起期间焦点给了会话输入框（比如从菜单栏点开它），露出来不能抢回网页。
    bench.tell('window', value=0)
    time.sleep(10.5)
    assert frames() == 0
    bench.tell('show', pane='test:a')
    bench.tell('window', value=1)
    assert until(lambda: frames() > 3) and bench.tell('state')['chatFocused'], ('露出来时抢走了会话输入框的焦点', bench.tell('state'))
    print('PASS 看不见就停画，露出来接着画，键盘焦点不丢，会话 AI 照样能操作', flush=True)


def check_apart(bench, first, base):
    """后台会话、窄面板、缩放、公司、收回控制，以及会话输入框始终不受影响。"""
    before = bench.tell('state')
    second, third = bench.session('test:b'), bench.session('test:c')
    good(second('navigate', url=base))
    good(third('company', text='乙公司'), company='乙公司')
    page = good(third('navigate', url=base), company='乙公司')
    assert 'notice' not in page, page
    results = {}

    def work(name, call, value):
        with contextlib.suppress(Exception):
            results[name] = call('fill', find(read(call), '备注')['ref'], value)
    # patch 是全局的，这里直接走底层交换来并行。
    threads = []
    for name in ('test:b', 'test:c'):
        def raw(action, ref='', text='', pane=name):
            return agent.exchange(dict(pane=pane, sid=bench.sids[pane], action=action, ref=ref, text=text))
        threads.append(threading.Thread(target=work, args=(name, raw, '来自' + name)))
    for item in threads:
        item.start()
    for item in threads:
        item.join()
    assert {name: row.get('value') for name, row in results.items()} == {'test:b': '来自test:b', 'test:c': '来自test:c'}, results
    good(second('select', find(read(second), '包装类型')['ref'], 'PALLET'), value='PALLET')
    assert Path(good(second('screenshot'))['path']).stat().st_size > 5000
    after = bench.tell('state')
    assert after['pane'] == before['pane'] and after['tabs'] == before['tabs'] and after['url'] == before['url'], (before, after)
    # 同一网址，不同公司的登录存储互相看不见，切回来还在。
    good(third('navigate', url=base + 'guard'))
    good(third('click', find(read(third), '写标记')['ref']))
    # 没显示的会话弹不出登录框：说清楚原因，不能只剩一张白页。
    bad(second('navigate', url=base + 'private'), '没显示在屏幕上')
    good(second('navigate', url=base + 'guard'))
    assert find(read(second), '没有标记')
    good(third('company', text='甲公司'), company='甲公司')
    good(third('navigate', url=base + 'guard'), company='甲公司')
    assert find(read(third), '没有标记')
    good(third('company', text='乙公司'), company='乙公司')
    good(third('wait', text='标记：有'))
    bench.tell('show', pane='test:c')
    good(third('navigate', url=base + 'windows'))
    same_language(bench, chinese=True)
    bench.tell('show', pane='test:a')
    good(first('navigate', url=base))
    bench.tell('zoom', value=1.5)
    good(first('fill', find(read(first), '备注')['ref'], '放大后填写'), value='放大后填写')
    good(first('select', find(read(first), '包装类型')['ref'], 'BAG'), value='BAG')
    bench.tell('zoom', value=1)
    bench.tell('width', value=700)
    good(first('fill', find(read(first), '备注')['ref'], '窄面板填写'), value='窄面板填写')
    final = bench.tell('width', value=1240)
    assert final['composer'] == '' and final['chatFocused'] is True, final
    # 剪贴板全机共用，用户这会儿也可能在复制：连着几次填写都变，才是我们改的。
    def copied(text):
        count = bench.tell('state')['clipboard']
        good(first('fill', find(read(first), '备注')['ref'], text), value=text)
        return bench.tell('state')['clipboard'] != count
    assert not all(copied(f'不碰剪贴板{turn}') for turn in range(3)), '剪贴板被改动'
    bench.tell('takeover')
    bad(first('snapshot'), '已停用')
    bench.tell('takeover')
    read(first)
    good(first('release'))
    print('PASS 后台两会话并行、公司切换、缩放、窄面板、收回；会话输入框始终为空且保持焦点', flush=True)


def check_stuck(call, base):
    result = bad(call('click', find(read(call), '弹确认框')['ref']), '确定提交？')
    assert find(read(call, '已取消'), '已取消'), result
    good(call('fill', find(read(call), '备注')['ref'], '没保存'))
    bad(call('navigate', url=base + 'leave'), '离开此页')
    assert find(read(call, '没保存'), '备注')['value'] == '没保存'
    good(call('fill', find(read(call), '备注')['ref'], 'done'))
    good(call('navigate', url=base + 'big'))
    page = read(call)
    assert len(page['items']) == 400 and 'omitted' in page, len(page['items'])
    assert find(read(call, '格1499'), '格1499')['value'] == '1499'
    print('PASS 确认框、离开提醒、大页面', flush=True)


@contextlib.contextmanager
def served(port):
    with http.server.ThreadingHTTPServer(('127.0.0.1', port), Site) as server:
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield f'http://127.0.0.1:{server.server_port}/'
        server.shutdown()


def main():
    import verify_agent_extras as extras  # 它反过来用本文件的试验台，放这里免得互相导入
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Site)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}/'
    chosen = sys.argv[2:]
    # 正式入口只放行外站；这里仅为自建测试站放行。
    public = agent.navigation_url
    agent.navigation_url = lambda url: url.startswith('http://127.0.0.1:') or public(url)
    with tempfile.TemporaryDirectory(dir='/tmp') as directory:
        def older():
            # 起进程前先放好别的内核版本留下的资料：exec 前后进程号不变，正好是它要用的目录。
            for version, word in KERNELS.items():
                folder = PROFILES / f'tower-chromium-check-{os.getpid()}' / 'Tower Chromium' / version
                folder.mkdir(parents=True)
                (folder / 'carried').write_text(word)
        env = dict(os.environ, TMPDIR=directory + '/', TOWER_AGENT_PHASES=directory)
        env.pop('TOWER_CHROMIUM_REAL_KEYCHAIN', None)
        log = open(Path(directory) / 'native.log', 'wb')
        process = subprocess.Popen([sys.argv[1], '--verify-chromium-agent-input'], env=env, stdout=log, stderr=subprocess.STDOUT, preexec_fn=older)
        bench = Bench(Path(directory), process, ['test:a', 'test:b', 'test:c'])
        try:
            bench.tell('known', panes=bench.sids)
            bench.tell('show', pane='test:a')
            # 内核会接管全进程的内存分配：等开网页才装，会撞上别的线程正在释放内存，整个闪退。
            loaded = subprocess.run(['lsof', '-p', str(process.pid)], capture_output=True, text=True).stdout
            assert 'Chromium Embedded Framework\n' in loaded, '开网页前内核还没装好'
            call = bench.session('test:a')
            for name, step in [('reading', check_reading), ('guarding', check_guarding), ('editing', check_editing), ('saving', check_saving),
                               ('moving', check_moving), ('pointing', check_pointing), ('stuck', check_stuck)]:
                if not chosen or name in chosen:
                    # 「保存」接着「修改」留下的页面往下做，两步要一起选。
                    if name in ('reading', 'editing') or (chosen and name != 'saving'):
                        good(call('navigate', url=base))
                    step(call, base)
            if not chosen or 'widgets' in chosen:
                check_widgets(call, base)
            if not chosen or 'dark' in chosen:
                check_dark(bench, call, base)
            if not chosen or 'video' in chosen:
                check_video(bench, call, base)
            if not chosen or 'windows' in chosen:
                check_windows(bench, call, base)
            if not chosen or 'files' in chosen:
                check_files(bench, call, base)
            if not chosen or 'theater' in chosen:
                check_theater(bench, call, base)
            if not chosen or 'resting' in chosen:
                check_resting(bench, call, base)
                extras.check_unseen(bench, base)
            if not chosen or 'upload' in chosen:
                extras.check_upload(bench, call, base)
            if not chosen or 'shorts' in chosen:
                extras.check_shorts(call, base)
            if not chosen or 'steps' in chosen:
                extras.check_steps(bench, call, base)
            if not chosen or 'consent' in chosen:
                extras.check_consent(bench, call, base)
            if not chosen or 'offline' in chosen:
                check_offline(bench, call, base)
            if not chosen or 'joining' in chosen:
                check_joining(bench, call, base)
            if not chosen or 'apart' in chosen:
                good(call('navigate', url=base))
                check_apart(bench, call, base)
            # 会换公司，放最后，免得影响别的步骤。
            if not chosen or 'login' in chosen:
                check_login(bench, call, base)
            check_carried(PROFILES / f'tower-chromium-check-{process.pid}' / 'Tower Chromium')
        except BaseException:
            sys.stdout.write((Path(directory) / 'native.log').read_text(errors='replace')[-3000:])
            raise
        finally:
            with contextlib.suppress(Exception):
                (Path(directory) / 'command').write_text('{"op":"quit"}')
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
            shutil.rmtree(PROFILES / f'tower-chromium-check-{process.pid}', ignore_errors=True)
    print('ALL PASS', flush=True)


if __name__ == '__main__':
    main()
