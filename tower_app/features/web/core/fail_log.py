"""fail_log.py — 失败统一落一行到 .local/failures.log，事后能查到「哪个服务、哪一步、为什么」。
三个入口：watch() 盯本进程的外部命令；http() 记网页请求被拒或出错的原因；note() 放进会吞掉异常的 except 里。
原文一概不落盘（命令参数、报错、异常说明都可能夹带消息正文、令牌，清洗总有漏的），只写认得的东西：
代码位置、固定词表里的命令名和报错短语、错误号、异常类型，以及我们源码里原样写着的提示语。"""
import fcntl
import functools
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import unquote

ROOT = str(Path(__file__).resolve().parents[4]) + os.sep
MAX = 5 * 1024 * 1024  # 超了整份换成 .1，只留一份
GAP, KEYS = 300, 512  # 同一处同一种失败 5 分钟只记一行，期间又发生几次写进下一行
COMMANDS = {  # 程序 -> 认得的子命令；不在表里的写 _
    "git": set("add am apply archive branch cat-file check-ignore check-ref-format cherry cherry-pick clean clone commit config diff "
               "fetch for-each-ref grep init log ls-files ls-remote ls-tree merge merge-base merge-tree mv pull push read-tree rebase "
               "reflog remote reset restore rev-list rev-parse revert rm show status symbolic-ref tag update-index update-ref worktree".split()),
    "launchctl": set("bootout bootstrap disable enable kickstart kill list load print unload".split()),
    "herdr": set("agent pane tab workspace notify server status".split()),
}
HERDR_VERBS = set("close create focus get list process-info prompt read rename send-keys send-text split start wait zoom".split())
GIT_VALUED = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env", "--attr-source"}  # 后面单独跟一个值
PHRASES = re.compile(  # 报错里认得的说法；匹配到哪句记哪句，别的不记
    r"not a git repository|index\.lock|cannot change to|unknown revision|ambiguous argument|bad revision|bad object|invalid reference"
    r"|did not match any|non-fast-forward|merge conflict|already exists|already checked out|is not a working tree|unrelated histories|no upstream configured"
    r"|could not resolve host|connection (?:refused|reset|timed out|closed)|operation timed out|network is unreachable|host key verification failed"
    r"|authentication failed|permission denied|operation not permitted|not authorized|no such file or directory|command not found"
    r"|could not find service|service is disabled|no space left|read-only file system|resource temporarily unavailable|too many open files"
    r"|unexpected argument|unrecognized (?:option|subcommand|arguments)|invalid value|database is locked|out of memory", re.I)
NO_UPSTREAM = re.compile(r"fatal: no upstream configured for branch '[^'\n]*'")
RAISED = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]{0,60}(?:Error|Exception|Expired|Interrupt|Exit))(?::|$)", re.M)
DYNAMIC = re.compile(r"[：:'\"`「“『\[{]")  # 提示语里从这些符号起往后是拼进去的内容
_lock, _seen, _src = threading.Lock(), {}, {}
_real_run = subprocess.run
_service = ""


def _safe(fn):
    """留痕是顺手活：它自己出什么错都不许抛给业务（调用方多半正在 except 里）。"""
    @functools.wraps(fn)
    def inner(*args, **kw):
        try:
            return fn(*args, **kw)
        except Exception:  # noqa: BLE001
            return None
    return inner


def path():
    from tower_app.features.web.core.log_rotate import log_dir
    return log_dir() / "failures.log"


def _size(p):
    try:
        return p.stat().st_size
    except FileNotFoundError:  # 还没有，或刚被别的进程换走
        return 0


def _rotate(p):
    """多个进程写同一份：谁拿到锁谁换，拿不到就先接着写，绝不等。"""
    if _size(p) <= MAX:
        return
    with p.with_name(p.name + ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if _size(p) > MAX:  # 等锁前后可能已被别的进程换过，再换会冲掉刚存的旧档
            p.replace(p.with_name(p.name + ".1"))


def _write(where, what, every=False):
    """every=True 不合并（用户点的操作每次都要能查到）。"""
    if os.environ.get("TOWER_PREVIEW") == "1":
        return
    now, key = time.monotonic(), (where, re.sub(r"\d{4,}", "", what))  # 长数字是进程号、时间；退出码要区分
    with _lock:
        last = _seen.get(key)
        if last and not every and now - last[0] < GAP:
            last[1] += 1
            return
        more = f"（之前还有 {last[1]} 次）" if last and last[1] else ""
        p = path()
        _rotate(p)
        name = _service or Path(sys.argv[0] or "python").stem
        with p.open("ab", buffering=0) as f:  # 一次写完整行，多进程追加不会互相插进半行
            f.write(f"{time.strftime('%m-%d %H:%M:%S')} {name}[{os.getpid()}] {where} {what}{more}\n".encode("utf-8", "replace"))
        _seen.pop(key, None)
        _seen[key] = [now, 0]  # 真写进去了才算记过；没写成的下次还要再写
        while len(_seen) > KEYS:
            _seen.pop(next(iter(_seen)))


def _at(filename, line, func):
    return f"{filename.removeprefix(ROOT) if filename.startswith(ROOT) else os.path.basename(filename)}:{line} {func}"


def _caller():
    frame = sys._getframe(1)
    while frame.f_back and frame.f_code.co_filename in (__file__, subprocess.__file__):
        frame = frame.f_back
    return _at(frame.f_code.co_filename, frame.f_lineno, frame.f_code.co_name)


def _reason(exc):
    """异常只取结构化字段：错误号、缺的名字。说明文字一律不要。"""
    if isinstance(exc, OSError):
        code = getattr(exc, "code", None)  # HTTPError
        return f"HTTP {code:d}" if isinstance(code, int) else os.strerror(exc.errno) if isinstance(exc.errno, int) else ""
    if isinstance(exc, json.JSONDecodeError):
        return f"第 {exc.lineno} 行第 {exc.colno} 列"
    if isinstance(exc, sqlite3.Error):
        code = getattr(exc, "sqlite_errorcode", None)
        return f"SQLite {code:d}" if isinstance(code, int) else ""
    return ""


@_safe
def note(step=""):
    """放在 except 里第一行：记下被接住的异常、接住的位置和真正出错的位置。"""
    exc = sys.exc_info()[1]
    if exc is None or getattr(exc, "_fail_logged", False):  # 外部命令那边已经记过同一次失败
        return
    tb = exc.__traceback__
    while tb and tb.tb_next:
        tb = tb.tb_next
    here, why = _caller(), _reason(exc)
    src = _at(tb.tb_frame.f_code.co_filename, tb.tb_lineno, tb.tb_frame.f_code.co_name) if tb else here
    _write(here, " ".join(x for x in (step, type(exc).__name__ + (f": {why}" if why else ""), f"← {src}" if src != here else "") if x))


def _program(argv):
    """命令 -> 能认出在干什么的说明：程序名、认得的子命令、脚本名。参数值一个都不带。"""
    if isinstance(argv, (str, bytes, os.PathLike)):
        return "shell 命令" if re.search(r"[^\w./-]", os.fsdecode(argv)) else os.path.basename(os.fsdecode(argv))
    argv = [os.fsdecode(a) for a in argv]
    name, rest = os.path.basename(argv[0]), argv[1:]
    if name.startswith(("python", "node", "sh", "bash", "zsh")):
        script = rest[0] if rest else ""
        if script == "-m" and len(rest) > 1 and rest[1].startswith("tower_app."):
            script = rest[1].replace(".", "/") + ".py"
        real = os.path.realpath(os.path.join(ROOT, script))
        ours = real.startswith(ROOT) and not real.removeprefix(ROOT).startswith(".") and os.path.isfile(real)  # 只写仓库里真有的脚本
        return f"{name} {os.path.basename(real)}" if ours and real.endswith((".py", ".sh", ".mjs", ".js")) else name
    while name == "git" and rest and rest[0].startswith("-"):
        rest = rest[2 if rest[0] in GIT_VALUED else 1:]
    if name not in COMMANDS or not rest:
        return name
    words = [rest[0] if rest[0] in COMMANDS[name] else "_"]
    if name == "herdr" and len(rest) > 1 and words[0] in ("agent", "pane", "tab", "workspace"):
        words.append(rest[1] if rest[1] in HERDR_VERBS else "_")
    return " ".join([name, *words])


def _stderr(err):
    """报错 -> 认得的短语、异常类型或 herdr 错误码；都认不出就只说有多长。"""
    text = err.decode("utf-8", "replace") if isinstance(err, bytes) else str(err or "")
    text = re.sub(r"\x1b\[[0-9;]*m", "", text).strip()
    if not text:
        return ""
    if "Traceback (most recent call last)" in text and (m := RAISED.search(text)):
        return m.group(1)
    try:
        code = json.loads(text)["error"]["code"]
        if re.fullmatch(r"(?:agent|pane|tab|workspace|server|request|invalid|not)_[a-z_]{1,30}", code):
            return code
    except (ValueError, KeyError, TypeError):
        pass
    m = PHRASES.search(NO_UPSTREAM.sub("", text)) or PHRASES.search(text)  # 夹着别的错时，先认别的
    return m.group(0).lower() if m else f"有报错 {len(text)} 字，内容不记"


@_safe
def _command(argv, code=None, err=None, why=""):
    if code == 1 and not err:
        return  # 「没有匹配 / 不是 / 有差异」的正常回答（git diff --quiet、pgrep 等），不算失败
    shown, detail = _program(argv), _stderr(err)
    if code == 128 and shown in ("git rev-list", "git rev-parse") and NO_UPSTREAM.fullmatch(os.fsdecode(err or "").strip()):
        return  # 问「比远端多几个提交」，分支没推送过，也是正常回答
    _write(_caller(), f"命令 {shown} {why or f'退出码 {code}'}" + (f"：{detail}" if detail else ""))


@_safe
def event(where, what):
    """不是异常、但事后要能查到的事（工具程序换新）：每次都记。what 只能是调用方自己拼的说法。"""
    _write(where, what, every=True)


def run(*args, **kw):
    argv = args[0] if args else kw.get("args", ())
    try:
        p = _real_run(*args, **kw)
    except (subprocess.SubprocessError, OSError) as e:
        if isinstance(e, subprocess.CalledProcessError):
            _command(argv, e.returncode, e.stderr)
        elif isinstance(e, subprocess.TimeoutExpired):
            _command(argv, why=f"超时 {e.timeout} 秒")
        else:
            _command(argv, why=f"起不来 {type(e).__name__}")
        e._fail_logged = True
        raise
    if p.returncode:
        _command(argv, p.returncode, p.stderr)
    return p


def watch(service=""):
    """入口脚本的 __main__ 里调一次：本进程此后每条失败的外部命令都留痕，各模块不用各自写。"""
    global _service
    _service = service or _service
    subprocess.run = run


def _ours(text, before="\"'", after=DYNAMIC.pattern):
    """这句话是不是我们源码里原样写着的一整句（或写到拼接处为止）。是才能落盘：用户内容、文件名、签名都不可能在源码里。"""
    for m in list(sys.modules.values()):
        f = getattr(m, "__file__", None) or ""
        if f.startswith(ROOT) and f.endswith(".py") and f not in _src and not f.startswith(ROOT + "tests" + os.sep):
            _src[f] = Path(f).read_text(encoding="utf-8", errors="replace")
    return _in_source(text, before, after, len(_src))


@functools.lru_cache(maxsize=1024)
def _in_source(text, before, after, files):
    """files 是已读进来的源码份数，只增不减：有新代码加载就重新认，不沿用之前「没认出来」的结论。"""
    exact = re.compile(re.escape(text) + r"\s*" + after)
    return any(body[m.start() - 1] in before for body in list(_src.values()) for m in exact.finditer(body) if m.start())


def _segment(x):
    if re.fullmatch(r"|w[0-9A-Za-z]{1,8}:p[0-9A-Za-z]{1,8}", x):
        return x  # 会话号
    return x if re.fullmatch(r"[a-z][a-z-]{0,19}", x) and _ours(x, "/", "[^a-z-]") else "_"


@_safe
def http(method, target, code, data):
    """网页请求没成：记状态码和提示语。404 不记（公网扫描太多）。"""
    if code < 400 or code == 404:
        return
    segs = [unquote(x) for x in target.split("?", 1)[0].split("/")]
    where = "/share/_" if segs[1:2] == ["share"] else "/".join(map(_segment, segs[:8]))
    text = data.decode("utf-8", "replace") if isinstance(data, bytes) else str(data or "")
    try:
        obj = json.loads(text)
        text = next((obj[k] for k in ("error", "why", "reason", "message", "msg") if isinstance(obj.get(k), str)), "") if isinstance(obj, dict) else ""
    except ValueError:
        pass
    text = DYNAMIC.split(text.strip(), maxsplit=1)[0].strip()
    _write(f"{method} {where}", f"{code} {text if len(text) < 80 and text and _ours(text) else ''}".rstrip(), every=method == "POST")
