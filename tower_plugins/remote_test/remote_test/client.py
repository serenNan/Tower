"""Mac transport。主 SSH stdin 属于编排器，工具调用不持有 lease。"""
import json
import base64
import queue
import subprocess
import threading
from pathlib import Path, PureWindowsPath

WIN_PYTHON = 'C:\\Python312\\python.exe'
TOOLS = 'D:\\Tools\\AI-Tools'


def psquote(value):
    return "'" + str(value).replace("'", "''") + "'"


def script(args):
    return (f"Set-Location -LiteralPath {psquote(TOOLS)}; "
            "$env:PYTHONUTF8='1'; $env:PYTHONDONTWRITEBYTECODE='1'; "
            f"& {psquote(WIN_PYTHON)} -I -P -X utf8 {psquote(TOOLS + '/remote_test/launch.py')} " +
            ' '.join(psquote(a) for a in args) + '; exit $LASTEXITCODE')


def remote(args, *, capture=True, timeout=5):
    helper = Path.home() / 'Projects/mywin/scripts/winps'
    return subprocess.run([str(helper)], input=script(args), capture_output=capture,
                          timeout=timeout, text=True, encoding='utf-8', errors='replace')


def checked(result):
    if result.returncode:
        raise OSError((result.stderr or result.stdout or '远程命令失败').strip())
    return result.stdout


def query(request_id):
    from .protocol import validate
    completed = remote(['result', '--request-id', request_id])
    value = json.loads(completed.stdout)
    return validate(value, expected={'request_id': request_id})


def status():
    from .protocol import ProtocolError
    value = json.loads(checked(remote(['status'])))
    if value.get('schema_version') != 2 or value.get('protocol') != 2:
        raise ProtocolError('unsupported_environment', 'Windows控制器协议不兼容，须独立批准更新')
    version = value.get('tool_version')
    if (not isinstance(version, str) or not version or version in {'.', '..', 'development-uninstalled'}
            or any(char not in '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_.-' for char in version)):
        raise ProtocolError('unsupported_environment', 'Windows控制器不是已封存独立版本')
    expected = PureWindowsPath(TOOLS) / 'remote_test' / 'versions' / version / 'remote_test/service.py'
    if (not isinstance(value.get('controller_file'), str)
            or PureWindowsPath(value['controller_file']) != expected):
        raise ProtocolError('unsupported_environment', 'Windows实际控制器文件与封存版本不符')
    return {**value, 'controller_verified': True}


def local_identity():
    path = Path(__file__).resolve()
    version = path.parents[2]
    return {'server_alias': 'tower-remote-test-v2', 'client_controller_file': str(path),
            'client_tool_version': version.name if version.parent.name == 'versions'
            else 'development-uninstalled'}


def room():
    """Windows 内存放得下一次测试就返回空，放不下或没查到就返回原因。"""
    from . import memory
    helper = Path.home() / 'Projects/mywin/scripts/winps'
    answer = None
    try:
        answer = subprocess.run([str(helper)], input=memory.ASK, capture_output=True, timeout=10, text=True,
                                encoding='utf-8', errors='replace')
        return memory.short(*memory.parse(answer.stdout))
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        said = f'退出码 {answer.returncode}：{(answer.stdout or answer.stderr or "").strip()[-200:]}' if answer else type(error).__name__
        return f'读不到 Windows 还剩多少内存（{said}）'


def stop(reason=''):
    return json.loads(checked(remote(['stop', '--reason', reason])))


def remote_enable(host, age, sha):
    """授权置位：只发一次短连，参数全部白名单（宿主名、数值年龄、64 位十六进制）。"""
    from .protocol import ProtocolError
    if (host not in ('claude', 'codex', 'board') or isinstance(age, bool) or not isinstance(age, (int, float))
            or not isinstance(sha, str) or len(sha) != 64 or any(c not in '0123456789abcdef' for c in sha)):
        raise ValueError('授权参数无效')
    completed = remote(['enable', '--grant-host', host, '--grant-age', str(age), '--grant-sha', sha])
    try:
        value = json.loads(completed.stdout)
    except ValueError:
        value = None
    if not isinstance(value, dict):
        checked(completed)
        raise ProtocolError('report_invalid', '置位返回不是合法 JSON')
    if not value.get('ok'):
        raise ProtocolError(value.get('code', 'enable_failed'), value.get('reason', '远程置位被拒绝'))
    return value


def actions(limit=10):
    return json.loads(checked(remote(['actions', '--limit', str(max(1, min(int(limit), 50)))])))


def attachment(request_id, name, page):
    completed = remote(['attachment', '--request-id', request_id,
                        '--name', name, '--page', str(page)])
    value = json.loads(completed.stdout)
    if (not isinstance(value, dict) or value.get('name') != name or value.get('page') != page
            or not isinstance(value.get('data'), str)):
        raise ValueError('附件查询未返回合法分页')
    return value


def copy(archive, remote_path, timeout=60):
    subprocess.run(['scp', '-q', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                    str(archive), 'mywin:' + remote_path.replace('\\', '/')],
                   check=True, timeout=max(.001, timeout))


def gate(current, full=''):
    """full 是内存放不下的原因；和有别人在用一样算忙。"""
    code = 'disabled' if not current.get('enabled') else (
        'busy' if current.get('active') or current.get('reservation') or full else 'ready')
    return {'ok': code == 'ready', 'code': code, 'ran': False,
            'reason': full if code == 'busy' and full else code, 'hint': '可以派。' if code == 'ready' else '不代开接单；这次没派出去，改在 Mac 用 tower-test 跑。'}


def ready():
    """现在能不能派：(Windows 状态, 判断)。开关、有没有人在用都过了才去看内存。"""
    current = status()
    state = gate(current)
    return current, gate(current, room()) if state['ok'] else state


class Channel:
    def __init__(self):
        encoded = base64.b64encode(script(['channel']).encode('utf-16le')).decode('ascii')
        command = 'powershell.exe -NoProfile -NonInteractive -EncodedCommand ' + encoded
        self.process = subprocess.Popen(['ssh', '-T', '-o', 'BatchMode=yes', '-o',
                                         'ConnectTimeout=5', 'mywin', command],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True, encoding='utf-8', bufsize=1)
        self.messages = queue.Queue()
        self.lock = threading.Lock()
        self.closed = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            from .protocol import MAX_ENVELOPE
            while True:
                line = self.process.stdout.readline(MAX_ENVELOPE + 2)
                if not line:
                    break
                if not line.endswith('\n') or len(line.encode('utf-8')) > MAX_ENVELOPE + 1:
                    self.messages.put({'code': 'report_invalid', 'ran': None, 'ok': False})
                    return
                try:
                    self.messages.put(json.loads(line))
                except ValueError:
                    self.messages.put({'code': 'report_invalid', 'ran': None, 'ok': False})
        finally:
            self.messages.put(None)

    def send(self, value):
        with self.lock:
            from .wire_frames import encode
            self.process.stdin.write(encode(value))
            self.process.stdin.flush()

    def receive(self, timeout):
        value = self.messages.get(timeout=timeout)
        if value is None:
            raise OSError('主 SSH 通道关闭')
        return value

    def lease(self, request_id, token):
        def renew():
            seq = 0
            while not self.closed.wait(2):
                seq += 1
                try:
                    self.send({'action': 'heartbeat', 'request_id': request_id,
                               'token': token, 'seq': seq})
                except (OSError, ValueError):
                    return
        threading.Thread(target=renew, daemon=True).start()

    def close(self):
        with self.lock:
            if self.closed.is_set():
                return
            self.closed.set()
            if self.process.stdin:
                self.process.stdin.close()
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.terminate()
