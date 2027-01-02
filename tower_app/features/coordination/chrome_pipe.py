"""用管道控制一个独立数据目录的 Chrome：不开调试端口，本机其他程序连不上；窗口在后台开，不抢前台。"""
import fcntl
import json
import os
import select
import subprocess
import time

# 用 Chrome Beta，不用日常 Chrome：同一个程序时，点日常 Chrome 的图标会跳到这边来
APP = '/Applications/Google Chrome Beta.app'
CHROME = f'{APP}/Contents/MacOS/Google Chrome Beta'
MISSING = '这台 Mac 没装 Chrome Beta，装好再试'


class ChromeError(Exception):
    """Chrome 没起来、断开、没按时回应，或页面脚本报错。"""


def installed():
    return os.access(CHROME, os.X_OK)


class Chrome:
    def __init__(self, profile, binary=CHROME):
        child_read, self._write = os.pipe()
        self._read, child_write = os.pipe()

        def hand_over():  # Chrome 约定从 3 号读、往 4 号写；先挪到高位，免得互相覆盖
            source, sink = (fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 20) for fd in (child_read, child_write))
            os.dup2(source, 3)
            os.dup2(sink, 4)

        # 小红书走系统代理打不开，这个 Chrome 只用来发小红书，直接连。
        args = [binary, f'--user-data-dir={profile}', '--remote-debugging-pipe', '--no-startup-window', '--no-first-run',
                '--no-default-browser-check', '--no-proxy-server']
        try:
            self._process = subprocess.Popen(args, preexec_fn=hand_over, close_fds=False, stdin=subprocess.DEVNULL,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as error:
            os.close(self._write)
            os.close(self._read)
            raise ChromeError(f'Chrome 启动失败：{error}') from error
        finally:
            os.close(child_read)
            os.close(child_write)
        self._number, self._buffer, self._session = 0, b'', None
        self._watch, self._asked, self._heard = '', set(), None

    def _message(self, deadline):
        while b'\0' not in self._buffer:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self._read], [], [], left)[0]:
                raise ChromeError('Chrome 没按时回应')
            chunk = os.read(self._read, 1 << 20)
            if not chunk:
                raise ChromeError('Chrome 断开了，可能已有一个同样的窗口开着')
            self._buffer += chunk
        raw, self._buffer = self._buffer.split(b'\0', 1)
        message = json.loads(raw)
        self._notice(message.get('method'), message.get('params', {}))
        return message

    def _notice(self, event, detail):
        """网页自己发的请求里，地址带 watch 的收全了就记下编号，后收到的顶掉先收到的。"""
        if event == 'Network.responseReceived' and self._watch and self._watch in detail['response']['url'] and detail.get('type') != 'Preflight':
            self._asked.add(detail['requestId'])
        elif event == 'Network.loadingFinished' and detail['requestId'] in self._asked:
            self._heard = detail['requestId']

    def call(self, method, params=None, timeout=20):
        self._number += 1
        body = {'id': self._number, 'method': method, 'params': params or {}}
        if self._session:
            body['sessionId'] = self._session
        try:
            os.write(self._write, json.dumps(body).encode() + b'\0')
        except BrokenPipeError as error:
            raise ChromeError('Chrome 断开了') from error
        deadline = time.monotonic() + timeout
        while (message := self._message(deadline)).get('id') != self._number:
            pass
        if 'error' in message:
            raise ChromeError(f'{method}：{message["error"].get("message")}')
        return message['result']

    def open(self, url, first='', watch=''):
        """开一个后台窗口；first 是每次载入页面时抢在网页脚本之前跑的代码；watch 见 go()。"""
        target = self.call('Target.createTarget', {'url': 'about:blank', 'background': True, 'newWindow': True,
                                                   'width': 1280, 'height': 900})['targetId']
        self._session = self.call('Target.attachToTarget', {'targetId': target, 'flatten': True})['sessionId']
        if first:
            self.call('Page.enable')
            self.call('Page.addScriptToEvaluateOnNewDocument', {'source': first})
        self.go(url, watch)

    def go(self, url, watch=''):
        """在开着的窗口里打开网址；watch 是要留意的接口地址片段，内容用 heard() 取，之前听到的不算。"""
        self._watch, self._asked, self._heard = watch, set(), None
        if watch:
            self.call('Network.enable')
        self.call('Page.navigate', {'url': url}, timeout=40)

    def heard(self):
        """网页从 watch 那个接口读到的原文，还没读到是 None。只旁听，不另发请求。"""
        return self.call('Network.getResponseBody', {'requestId': self._heard})['body'] if self._heard else None

    def js(self, function, *args):
        """在页面里跑一个函数，参数按 JSON 传入，不拼字符串。"""
        source = f'({function})(...{json.dumps(args)})'
        result = self.call('Runtime.evaluate', {'expression': source, 'returnByValue': True, 'awaitPromise': True})
        if 'exceptionDetails' in result:
            detail = result['exceptionDetails']
            raise ChromeError('页面脚本出错：' + str(detail.get('exception', {}).get('description') or detail.get('text'))[:200])
        return result['result'].get('value')

    def inside(self, start, function, *args):
        """在网页里嵌着的别家网页（地址以 start 开头）里跑一个函数；没有那个框，或它正好在换页，是 None。"""
        frame = next((one for one in self.call('Target.getTargets')['targetInfos'] if one['type'] == 'iframe' and one['url'].startswith(start)), None)
        if frame is None:
            return None
        page = self._session
        try:
            inner = self.call('Target.attachToTarget', {'targetId': frame['targetId'], 'flatten': True})['sessionId']
            self._session = inner
            result = self.js(function, *args)
            self._session = page
            self.call('Target.detachFromTarget', {'sessionId': inner})
            return result
        except ChromeError as error:
            if '断开' in str(error):
                raise
            return None
        finally:
            self._session = page

    def wait(self, function, *args, seconds=20):
        """等函数返回真值并给出它；到时间还没有返回 None。"""
        deadline = time.monotonic() + seconds
        while True:
            try:
                if value := self.js(function, *args):
                    return value
            except ChromeError as error:  # 正好赶上页面跳转，旧页面没了，等新页面
                if 'context' not in str(error):
                    raise
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.5)

    def close(self):
        try:
            self._session = None
            self.call('Browser.close', timeout=5)
            self._process.wait(10)
        except (ChromeError, subprocess.TimeoutExpired):
            self._process.terminate()
            try:
                self._process.wait(5)
            except subprocess.TimeoutExpired:  # 关不掉就强关，免得占着数据目录，下次打不开
                self._process.kill()
                self._process.wait(5)
        finally:
            os.close(self._write)
            os.close(self._read)
