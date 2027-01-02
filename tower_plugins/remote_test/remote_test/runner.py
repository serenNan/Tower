"""串行运行 pytest，实时读取 Windows 额度并流式回传输出。"""
import hashlib
import os
import tempfile
import time
from pathlib import Path

from . import policy, snapshot
from .winjob import WinJob

TEST_PYTHON = Path("D:/Tools/AI-Tools/venvs/msk-test/Scripts/python.exe")
BROWSER_ROOT = Path("D:/Tools/AI-Tools/playwright-browsers")
OFFICE_PROGRAM = Path("D:/Tools/AI-Tools/LibreOffice/program")


class SingleRun:
    def __init__(self, root):
        self.root, self.file = Path(root), None

    def __enter__(self):
        import msvcrt
        self.file = (self.root / "worker.lock").open("a+b")
        self.file.seek(0, 2)
        if not self.file.tell():
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        for attempt in range(3):
            try:
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as exc:
                if attempt == 2:
                    self.file.close()
                    raise ValueError("Windows 正在运行另一个测试，请稍后再试") from exc
                time.sleep(0.01)
        return self

    def __exit__(self, *_):
        import msvcrt
        try:
            self.file.seek(0)
            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            self.file.close()


def environment(home):
    env = os.environ.copy()
    for key in ("PYTEST_ADDOPTS","PYTEST_PLUGINS"):
        env.pop(key,None)
    home.mkdir(parents=True)
    for key in ["HOME", "USERPROFILE", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA"]:
        env[key] = str(home)
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH="", PYTHONNOUSERSITE="1",
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", AUDIT_DISABLED="1",
               PLAYWRIGHT_BROWSERS_PATH=str(BROWSER_ROOT),
               SOFFICE_BIN=str(OFFICE_PROGRAM / "soffice.com"),
               PATH=str(OFFICE_PROGRAM) + os.pathsep + os.environ.get("PATH", ""))
    return env


def pytest_target(test):
    if test.endswith(".py") or "::" in test:
        return test
    return test.replace(".", "/") + ".py"


def monitor(job, root, initial, timeout, log, emit):
    start, position, cpu = time.monotonic(), 0, initial["cpu_percent"]
    reason, code = "", None
    while True:
        if log.exists():
            with log.open("rb") as f:
                f.seek(position)
                data = f.read(1024 * 1024)
                position += len(data)
                if data:
                    emit(data)
        code = job.poll()
        if code is not None:
            break
        latest = policy.read(root)
        if latest["stop_generation"] != initial["stop_generation"]:
            reason = "用户立即停止"
        elif time.monotonic() - start >= timeout:
            reason = "测试超时"
        elif position >= 10 * 1024 * 1024:
            reason = "测试日志超过 10 MiB"
        if reason:
            job.stop()
            code = 125
            break
        if latest["cpu_percent"] != cpu:
            cpu = latest["cpu_percent"]
            job.set_cpu(cpu)
        time.sleep(0.25)
    if log.exists():
        with log.open("rb") as f:
            f.seek(position)
            emit(f.read(10 * 1024 * 1024))
    return {"exit_code": code, "reason": reason, "elapsed_s": round(time.monotonic() - start, 3),
            "cpu_percent": cpu}


def run(test, source, root=policy.TOOL_ROOT, *, timeout=300, emit=lambda data: None):
    snapshot.test_name(test)
    if not 1 <= timeout <= 1800:
        raise ValueError("测试超时必须是 1–1800 秒")
    root, source = Path(root), Path(source).resolve()
    initial = policy.read(root)
    if not initial["enabled"]:
        raise ValueError("Windows 分担开关已关闭，未启动测试")
    root.mkdir(parents=True, exist_ok=True)
    with SingleRun(root):
        # 获取串行锁后再核策略，避免排队期间的关机/立即停止被忽略。
        initial = policy.read(root)
        if not initial["enabled"]:
            raise ValueError("Windows 分担开关已关闭")
        with tempfile.TemporaryDirectory(prefix="run-", dir=root) as temp:
            temp = Path(temp)
            env = environment(temp / "home")
            policy.write_json(root / "active.json", {"test": test, "pid": os.getpid(),
                                                     "started_at": time.time()})
            try:
                with WinJob(initial["cpu_percent"], initial["memory_mb"]) as job:
                    target = pytest_target(test)
                    args = [str(TEST_PYTHON), "-s", "-m", "pytest", "-p", "no:cacheprovider",
                            "-q", target, "--durations=15"]
                    job.spawn(args, source, env, temp / "output.log")
                    return monitor(job, root, initial, timeout, temp / "output.log", emit)
            finally:
                (root / "active.json").unlink(missing_ok=True)


def receive(archive, digest, source_root=policy.SOURCE_ROOT):
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("无效快照标识")
    archive = Path(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError("源码快照校验失败")
    dest = Path(source_root) / digest
    if not dest.exists():
        # 单独临时目录完成后才发布，断线不会留下半份可执行快照。
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="unpack-", dir=dest.parent) as temp:
            content = Path(temp) / "source"
            snapshot.unpack(archive, content)
            try:
                content.rename(dest)
            except OSError:
                if not dest.is_dir():
                    raise
    archive.unlink()
    return dest
