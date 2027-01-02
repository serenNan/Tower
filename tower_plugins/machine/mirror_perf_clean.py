"""仅在采集线程尝试终止超限 chronod；每次尝试先落盘，重启仍限频。"""
import json
import math
import os
import signal
import subprocess
import time
from pathlib import Path

from tower_app.features.web.core import safe_save
import tower_app.features.web.core.mirror_docs as docs

THRESHOLD = 3 * 1024 ** 3
COOLDOWN = 30 * 60


def _store_path():
    return Path(os.environ.get('TOWER_MIRROR_PERF_CLEAN') or
                docs.main_repo() / '.local' / 'mirror-perf-clean.json')


class Cleaner:
    def __init__(self):
        self.last_clean = None
        self.error = None
        self._loaded = False

    def load(self, now=None):
        if not self._loaded:
            self._loaded = True
            self._read()
        ts = time.time() if now is None else now
        if self.last_clean is not None and self.last_clean['at'] > ts:
            self.last_clean = None
        return self.last_clean

    def _read(self):
        try:
            record = json.loads(_store_path().read_text())
            if (not isinstance(record, dict) or
                    set(record) != {'at', 'pid', 'freed_bytes', 'ok', 'error'} or
                    not isinstance(record['at'], (int, float)) or not math.isfinite(record['at']) or
                    not isinstance(record['pid'], int) or record['pid'] <= 1 or
                    not isinstance(record['freed_bytes'], int) or record['freed_bytes'] < 0 or
                    not isinstance(record['ok'], bool) or
                    (record['error'] is not None and not isinstance(record['error'], str))):
                raise ValueError('invalid chronod clean record')
            self.last_clean = record
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError) as exc:
            self.error = 'chronod clean state: ' + str(exc)

    def _save(self):
        safe_save.write(_store_path(), json.dumps(self.last_clean))

    @staticmethod
    def _query(pid, field):
        return subprocess.run(['ps', '-p', str(pid), '-o', field], capture_output=True,
                              text=True, timeout=3, check=True).stdout.strip()

    @classmethod
    def _verify(cls, pid):
        if Path(cls._query(pid, 'comm=')).name != 'chronod':
            raise ValueError('pid no longer belongs to chronod')
        if int(cls._query(pid, 'uid=')) != os.getuid():
            raise PermissionError('chronod belongs to another user')

    def _candidate(self, processes):
        for proc in processes:
            if proc['name'] != 'chronod' or proc['pid'] <= 1 or proc['rss'] <= THRESHOLD:
                continue
            try:
                if int(self._query(proc['pid'], 'uid=')) == os.getuid():
                    return proc
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.error = 'chronod: ' + str(exc)
        return None

    def perform(self, processes, now=None):
        """返回是否尝试过；失败也占用冷却窗口，调用者随后快刷新一次。"""
        ts = time.time() if now is None else now
        self.load(ts)
        if (os.environ.get('TOWER_PERF_AUTOCLEAN') == '0' or
                (self.last_clean is not None and ts - self.last_clean['at'] < COOLDOWN)):
            return False
        proc = self._candidate(processes)
        if proc is None:
            return False
        self.last_clean = {'at': ts, 'pid': proc['pid'], 'freed_bytes': proc['rss'],
                           'ok': False, 'error': None}
        try:
            self._save()  # 无法持久化冷却窗口时不发送信号。
            self._verify(proc['pid'])
            os.kill(proc['pid'], signal.SIGTERM)
            self.last_clean = {**self.last_clean, 'ok': True}
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.last_clean = {**self.last_clean, 'error': 'chronod: ' + str(exc)}
        try:
            self._save()
        except OSError as exc:
            self.last_clean = {**self.last_clean, 'error': 'chronod clean state: ' + str(exc)}
        self.error = '; '.join(error for error in (self.error, self.last_clean['error']) if error) or None
        return True
