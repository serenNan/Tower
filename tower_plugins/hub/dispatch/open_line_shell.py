"""一键开线的外部命令封装：herdr / tasks.py 的调用都走 run()，测试 mock 这里。"""
import os
import shutil
import subprocess
import time
from pathlib import Path


class StepError(RuntimeError):
    """某一步失败；step 是「第几步 + 名字」，供回滚报告用。"""

    def __init__(self, step, message):
        super().__init__(message)
        self.step = step


def herdr_bin():
    return shutil.which('herdr') or os.path.expanduser('~/.local/bin/herdr')


def main_repo():
    """台账只认主仓库：TOWER_REPO → 本文件所在仓库（worktree 里跑也落到主仓库）。"""
    return os.environ.get('TOWER_REPO') or str(Path(__file__).resolve().parents[3]).split('/.claude/worktrees/')[0]


def run(argv, timeout=60):
    """-> (returncode, stdout, stderr)。argv[0]=='herdr' 换成真路径；起不来/超时给 127/124，不抛。"""
    argv = [herdr_bin()] + list(argv[1:]) if argv and argv[0] == 'herdr' else list(argv)
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, '', f'超时 {timeout}s'
    except OSError as e:
        return 127, '', str(e)
    return p.returncode, p.stdout, p.stderr


def sleep(seconds):
    time.sleep(seconds)
