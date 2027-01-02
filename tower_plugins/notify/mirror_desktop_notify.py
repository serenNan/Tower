"""通过已安装的 Tower 辅助模式异步发送会话通知。"""
import json
import logging
from logging.handlers import RotatingFileHandler
import subprocess
import threading

from tower_plugins.notify import mirror_native_notify as native
from tower_app.features.web.core import mirror_docs as docs

_LOG_LOCK = threading.Lock()


def _log(pane, code):
    try:
        path = docs.main_repo() / '.local/desktop-notify.log'
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOG_LOCK:
            handler = RotatingFileHandler(path, maxBytes=512_000, backupCount=1, encoding='utf-8')
            try:
                handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
                handler.handle(logging.LogRecord(__name__, logging.INFO, __file__, 0,
                                                 'pane=%s result=%s', (pane, code), None))
            finally:
                handler.close()
    except OSError:
        return


def send(pane, title, body):
    try:
        binary = native._executable('TowerSessionNotifyVersion')
        if binary is None:
            _log(pane, 'unsupported')
            return False
        payload = json.dumps(dict(pane=pane, title=title[:256], body=body[:2000]), ensure_ascii=False)
        result = subprocess.run([str(binary), '--session-notify', payload], capture_output=True,
                                text=True, timeout=10, check=False)
        code = result.returncode
        if not code and f'tower-session-posted:{pane}' not in result.stdout.splitlines():
            code = 'missing-receipt'
    except Exception as error:
        code = type(error).__name__
    _log(pane, code)
    return code == 0


def notify(pane, title, body):
    try:
        threading.Thread(target=send, args=(pane, title, body), name='desktop-notify', daemon=True).start()
    except RuntimeError as error:
        _log(pane, type(error).__name__)
