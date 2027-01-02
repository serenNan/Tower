"""飞书只读模块日志：只记运行号、步骤、命令名与退出码，严禁记录令牌、密钥、聊天正文或联系人名。"""
import os
import time
import uuid
from pathlib import Path

MAX_BYTES = 512 * 1024


def _log_path():
    raw = os.getenv('TOWER_FEISHU_LOG')
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parents[2] / '.local' / 'feishu-read.log'


def new_run_id():
    return uuid.uuid4().hex[:8]


def _rotate_if_needed(path):
    try:
        if path.exists() and path.stat().st_size > MAX_BYTES:
            prev = path.with_suffix('.log.1')
            prev.unlink(missing_ok=True)
            path.rename(prev)
    except OSError:
        pass


def record(run_id, step, code=0, detail=''):
    path = _log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _rotate_if_needed(path)
        ts = time.strftime('%Y-%m-%d %H:%M:%S')
        safe = ' '.join(str(detail).split())[:160]
        line = f'{ts} run={run_id} step={step} code={code}' + (f' {safe}' if safe else '') + '\n'
        with path.open('a', encoding='utf-8') as fh:
            fh.write(line)
    except OSError:
        pass
