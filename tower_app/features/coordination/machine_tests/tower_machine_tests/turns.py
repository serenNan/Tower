"""排队号牌：没拿到启动位的在 queue/ 下放一张，写明归属、开始排队的时刻、会话和在等什么。

主人用文件锁占着号牌，退出或被强杀即作废。读写都在 admission.lock 里进行。"""
import json
import os
import time
import uuid

from .budget import try_lock

STALE = 30  # 这么久没刷新的（进程被挂起）不再挡人


class Ticket:
    """包装入口起的 pytest 沿用入口那张（给 path），锁仍由入口进程占着。"""

    def __init__(self, directory=None, path=None):
        self.path, self.fd = path, None
        if path is None:
            folder = directory / 'queue'
            folder.mkdir(exist_ok=True)
            self.path = folder / f'{uuid.uuid4().hex}.json'
            self.fd = try_lock(self.path)

    def write(self, **state):
        self.path.write_text(json.dumps(state), encoding='utf-8')

    def drop(self):
        self.path.unlink(missing_ok=True)
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def waiting(directory, mine=None):
    """别人还有效的号牌内容；顺手清掉主人已经不在的。"""
    found = []
    for path in (directory / 'queue').glob('*.json'):
        if mine and path == mine.path:
            continue
        fd = try_lock(path)
        if fd is not None:
            path.unlink(missing_ok=True)
            os.close(fd)
            continue
        try:
            if time.time() - path.stat().st_mtime <= STALE:
                found.append(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, ValueError):  # 刚好被主人撤掉
            continue
    return found
