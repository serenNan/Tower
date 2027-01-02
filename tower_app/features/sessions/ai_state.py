"""这台电脑上有哪些 AI 工具能用：装没装、登没登、herdr 里正开着几条会话。设置「AI 工具」和新建会话都来这里问。
判断写在各家接入口（PROGRAM、GUIDE、LOGIN、login()，见 docs/plugins.md「AI 接入」）；只取「登没登」，不读也不外传账号和令牌。"""
import glob
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

import tower_app.features.sessions.ai as ai
from tower_app.features.sessions import herdr_cli
from tower_app.features.web.core import fail_log

TTL = 30  # 打开设置才问，半分钟内重复打开不再起命令
_EXTRA = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", "~/.opencode/bin", "~/.bun/bin", "~/.npm-global/bin", "~/.volta/bin",
          "~/Library/pnpm", "~/.local/share/pnpm", "~/.nvm/versions/node/*/bin")  # 后台服务的 PATH 可能很短，补上各家常见的安装位置
_lock, _asking, _seen, _shell = Lock(), Lock(), {}, {}


def _near():
    return [os.environ.get("PATH", ""), *(one for want in _EXTRA for one in sorted(glob.glob(os.path.expanduser(want)), reverse=True))]


def _ask_shell():
    """起一次登录终端读 PATH。输出进临时文件：启动脚本里留在后台的程序占着输出也不耽误；到点连它带起的一起结束。"""
    with tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace") as out:
        shell = subprocess.Popen([os.environ.get("SHELL") or "/bin/sh", "-lic", 'printf "\\n@@%s@@\\n" "$PATH"'],
                                 stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, start_new_session=True)
        try:
            shell.wait(5)
        except subprocess.TimeoutExpired:
            fail_log.note("问终端的 PATH")
            os.killpg(shell.pid, signal.SIGKILL)
            shell.wait()
        out.seek(0)
        return out.read().rpartition("\n@@")[2].partition("@@")[0]


def _shell_path():
    """用户终端里的 PATH；常见位置都找不到时才问一次，5 分钟内不再问。"""
    with _asking:
        if not _shell or time.monotonic() - _shell["at"] > 300:
            try:
                found = _ask_shell()
            except OSError:
                fail_log.note("问终端的 PATH")
                found = ""
            _shell.update(at=time.monotonic(), path=found)
        return _shell["path"]


def program(name):
    """命令的完整路径，没装给 None。"""
    return (shutil.which(name, path=os.pathsep.join(_near())) or shutil.which(name, path=_shell_path() or "/nonexistent")) if name else None


def installed(key):
    """没写 PROGRAM 的（别人的接入插件）不拦。"""
    name = ai.fact(key, "PROGRAM")
    return not name or bool(program(name))


def run(name, *args):
    """接入口的 login() 用：跑一条只读命令，返回 (退出码, 输出)，没有正常输出时给报错的那段；没装、超时给 (None, "")。"""
    try:
        path = program(name) or name
        near = os.pathsep.join(filter(None, [os.path.dirname(path), *_near(), _shell.get("path")]))  # 用 node 写的工具还要找得到 node
        done = subprocess.run([path, *args], capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL, env={**os.environ, "PATH": near})
        return done.returncode, done.stdout or done.stderr
    except (OSError, subprocess.SubprocessError):
        fail_log.note("查 AI 工具登录")
        return None, ""


def has_json(path, *keys):
    """这个 JSON 文件里（可再往下取几层）有没有内容；只看有没有，不往外给。"""
    try:
        data = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        for key in keys:
            data = data.get(key)
        return bool(data)
    except (OSError, ValueError, AttributeError):
        return False


def _login(key):
    """True 登了，False 没登，None 看不出来。"""
    try:
        got = ai.call(key, "login")
    except Exception:  # noqa: BLE001 一家查不出不连累别家；原因已由 ai.call 记下
        return None
    return got if isinstance(got, bool) else None


def _one(key, counts):
    here = installed(key)
    plugin = ai.plugin(key)
    return {"key": key, "name": plugin.name, "installed": here, "login": _login(key) if here else None, "count": counts.get(key, 0),
            "guide": ai.fact(key, "GUIDE", ""), "how": ai.fact(key, "LOGIN", ""), "trouble": ai.plugins._trouble.get(plugin.id, "")}


def _herdr():
    """-> (状态, {工具: 会话数})；状态 on 在跑、off 没跑、missing 没装。"""
    if not program("herdr"):
        return "missing", {}
    agents = herdr_cli._list("agent", "list").get("agents")
    if not isinstance(agents, list):
        return "off", {}
    counts = {}
    for one in agents:
        counts[one.get("agent")] = counts.get(one.get("agent"), 0) + 1
    return "on", counts


def state(fresh=False):
    with _lock:
        if not fresh and _seen and time.monotonic() - _seen["at"] < TTL:
            return _seen["data"]
        if fresh:  # 点了「重新检查」：旧的出错记录清掉，还坏着的会重新记上
            for one in ai.plugins.ALL:
                if one.builtin:
                    ai.plugins._trouble.pop(one.id, None)
        herdr, counts = _herdr()
        keys = sorted(ai.keys(), key=lambda key: ai.fact(key, "ORDER", 50))
        with ThreadPoolExecutor(max_workers=5) as pool:
            rows = list(pool.map(lambda key: _one(key, counts), keys))
        _seen.update(at=time.monotonic(), data={"herdr": herdr, "tools": sorted(rows, key=lambda row: not row["installed"])})
        return _seen["data"]
