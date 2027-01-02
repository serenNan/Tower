"""单测的临时文件都落进一个「本次运行」总目录，进程结束整个删掉；用例忘了清也不会堆进系统临时目录。

系统临时目录堆到几万项时，访达等程序每次有文件变动都重扫，整台电脑会卡。
进程被强杀来不及删的，下次跑测试时按目录名里的 pid 认出来清掉。"""
import atexit
import os
import re
import shutil
import tempfile

PREFIX = "tower-test-run-"


def _alive(pid):
    if os.name == "nt":  # Windows 上 os.kill(pid, 0) 是发 Ctrl+C，不能用来探活；宁可不清
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def sweep(base):
    """清掉已经退出的测试进程留下的总目录；只认自己的命名。"""
    for name in os.listdir(base):
        m = re.fullmatch(re.escape(PREFIX) + r"(\d+)-\w+", name)
        if m and not _alive(int(m[1])):
            shutil.rmtree(os.path.join(base, name), ignore_errors=True)


def _remove(root, owner):
    if os.getpid() == owner:  # fork 出的子进程退出时不许删父进程还在用的目录
        shutil.rmtree(root, ignore_errors=True)


def install():
    """-> 总目录；子进程经 TMPDIR 继承。tests 包里再起的测试进程沿用外层目录，不重复建。"""
    base = tempfile.gettempdir()
    if os.path.basename(base).startswith(PREFIX):
        return base
    sweep(base)
    root = tempfile.mkdtemp(prefix=f"{PREFIX}{os.getpid()}-", dir=base)
    atexit.register(_remove, root, os.getpid())  # 最先登记 = 最后执行，晚于各用例自己的清理
    os.environ["TMPDIR"] = tempfile.tempdir = root
    return root
