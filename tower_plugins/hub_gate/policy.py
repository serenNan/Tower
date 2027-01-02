"""policy.py — 总管这一步算不算「自己动手干活」。只用标准库，在钩子里跑，要快。

judge(工具名, 参数, 目录) -> (类别, 对象) 或 None。只认明摆着的几类，认不出的一律放过：
  改代码 / 提交合并 / 部署重启 / 连服务器。
消息正文、任务书里提到这些词不算：命令先按引号拆好，heredoc 正文整段去掉，只看真正执行的那个程序。
眼下认不出：cp / mv 覆盖代码、gh 合并、python 脚本里自己写文件或调 git。真拦之前看记录再决定要不要补。"""
import os
import re
import shlex
from pathlib import Path

CODE, GIT, DEPLOY, REMOTE = "改代码", "提交合并", "部署重启", "连服务器"
CODE_EXT = {".py", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".vue", ".go", ".rs", ".swift", ".kt", ".java", ".c", ".h", ".cpp", ".m",
            ".sh", ".css", ".scss", ".html", ".sql", ".plist", ".toml", ".yml", ".yaml"}
FREE_DIRS = {".local", "tmp", "scratchpad", "Desktop", "Downloads", "Documents"}  # 台账、任务书、交接书、临时文件、给人看的文件
GIT_SUBS = {"commit", "merge", "push", "cherry-pick", "rebase", "revert", "am", "apply"}
GIT_ARGS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
PREFIX = {"sudo", "env", "command", "exec", "time", "nohup", "nice", "timeout"}
SHELLS = {"bash", "sh", "zsh"}
REMOTES = {"ssh", "scp", "sftp"}
LAUNCH = {"kickstart", "bootout", "bootstrap", "load", "unload", "stop", "start"}
SCRIPTS = {"restart_mirror.py": DEPLOY, "ios_reinstall.py": DEPLOY, "merge_small.py": GIT}
STOPS = {";", "&&", "||", "|", "&", "(", ")", "|&", ";;"}
LEAD = {"do", "then", "else", "elif", "if", "while", "until", "{", "}", "!"}  # 后面跟的才是真正执行的
TAKES = {"timeout": {"-k", "-s", "--kill-after", "--signal"}, "env": {"-u", "-C", "-S"}, "sudo": {"-u", "-g", "-h", "-p"}, "nice": {"-n"}}  # 这些选项后面还带一个值
LONG = 20000  # 再长的只看前一段，钩子不能拖
_DOC = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([A-Za-z_]\w*)\2(?!<)")
_SUB = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")


def _docs(command):
    """拿掉 heredoc 正文 -> (剩下的命令, 直接喂给 shell 执行的正文)。没有结尾的当它一直到末尾。"""
    out, fed, lines, i = [], [], command.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        i += 1
        m = _DOC.search(line)
        if not m:
            out.append(line)
            continue
        body = []
        while i < len(lines) and (lines[i].lstrip("\t") if m[1] else lines[i]) != m[3]:
            body.append(lines[i])
            i += 1
        i += 1
        rest = line[:m.start()] + " " + line[m.end():]
        out.append(rest)
        words = _strip(line[:m.start()].split())
        if words and words[0].rsplit("/", 1)[-1] in SHELLS:
            fed.append("\n".join(body))
    return "\n".join(out), fed


def _lines(command):
    """引号外的换行当作分号、注释去掉；引号里的原样留着。"""
    out, quote, skip, note, last = [], "", False, False, "\n"
    for ch in command:
        if note:
            if ch != "\n":
                continue
            note = False
        if skip:
            skip = False
        elif ch == "\\" and quote != "'":
            skip = True
        elif quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and last in " \t\n;&|(":
            note = True
            continue
        elif ch == "\n":
            out.append(" ; ")
            last = ch
            continue
        out.append(ch)
        last = ch
    return "".join(out)


def _split(text):
    lex = shlex.shlex(text, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    out = [[]]
    for w in lex:
        if w in STOPS:
            out.append([])
        else:
            out[-1].append(w)
    return [s for s in out if s]


def segments(command, cut=False):
    """一条命令 -> 一段段真正执行的词。引号没配上就一行行拆，拆不开的那行跳过；cut：是截断过的，拆不开多半断在引号里，不猜。"""
    text = command.replace("\\\n", " ")
    try:
        return _split(_lines(text))
    except ValueError:
        if cut:
            return []
        out = []
        for line in text.split("\n"):
            try:
                out += _split(_lines(line))
            except ValueError:
                continue
        return out


def is_code(path, cwd=""):
    """项目里的代码或测试文件；规则文档（.md）、.local 和临时目录里的不算。"""
    if not path or "$" in path:
        return False
    full = Path(os.path.normpath(os.path.join(cwd or "/", os.path.expanduser(path))))
    return full.suffix.lower() in CODE_EXT and not FREE_DIRS & set(full.parts[:-1]) and not str(full).startswith(("/var/", "/private/var/"))


def _strip(words):
    """去掉 do/then/!、变量赋值和 sudo、env、timeout 这类前缀（连同它们的选项）。"""
    i = 0
    while i < len(words):
        w = words[i]
        if w in LEAD or re.match(r"^[A-Za-z_]\w*=", w):
            i += 1
        elif w in PREFIX:
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in TAKES.get(w, ()) else 1
            i += w == "timeout"  # 时长
        else:
            break
    return words[i:]


def _written(words):
    """重定向写进去的文件。"""
    return [words[i + 1] for i, w in enumerate(words[:-1]) if w in (">", ">>", ">|", "&>")]


def _git(words):
    i = 0
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in GIT_ARGS else 1
    sub, rest = (words[i], words[i + 1:]) if i < len(words) else ("", [])
    if sub in GIT_SUBS and not {"--check", "--stat", "--dry-run", "--abort"} & set(rest):
        return GIT, f"git {sub}"
    return (CODE, "git reset --hard") if sub == "reset" and "--hard" in rest else None


def _files(rest):
    """sed / perl 的参数里去掉脚本，只剩文件：脚本原文不能当文件名记进日志。"""
    out, i, script = [], 0, False
    while i < len(rest):
        w = rest[i]
        if re.fullmatch(r"-\w*e|-f|--expression|--file", w):
            i, script = i + 2, True
            continue
        if not w.startswith("-") and w:
            out.append(w)
        i += 1
    return out if script else out[1:]


def _segment(words, cwd, depth):
    hit = next((f for f in _written(words) if is_code(f, cwd)), None)
    if hit:
        return CODE, hit
    words = _strip(words)
    if not words:
        return None
    prog, rest = words[0].rsplit("/", 1)[-1], words[1:]
    if prog in SHELLS and depth < 3:
        at = next((i for i, w in enumerate(rest) if re.fullmatch(r"-\w*c", w)), None)
        if at is not None:
            return _command(rest[at + 1], cwd, depth + 1) if at + 1 < len(rest) else None
    if prog == "git":
        return _git(rest)
    if prog in REMOTES or prog == "rsync" and any(re.match(r"^[\w.@-]+:", w) for w in rest):
        return REMOTE, prog
    if prog == "launchctl" and rest and rest[0] in LAUNCH:
        return DEPLOY, f"launchctl {rest[0]}"
    if prog == "tee" or prog == "sed" and any(re.match(r"^-[nEru]*i|^--in-place", w) for w in rest) or prog == "perl" and any(re.match(r"^-[pnlw0]*i", w) for w in rest):
        hit = next((w for w in (rest if prog == "tee" else _files(rest)) if not w.startswith("-") and is_code(w, cwd)), None)
        return (CODE, hit) if hit else None
    named = prog if prog in SCRIPTS else next((w.rsplit("/", 1)[-1] for w in rest[:3] if w.rsplit("/", 1)[-1] in SCRIPTS), "") if prog.startswith("python") or prog in SHELLS else ""
    return (SCRIPTS[named], named) if named and not {"--dry-run", "--help", "-h"} & set(rest) else None


def _command(command, cwd, depth=0):
    if depth > 3:
        return None
    text, fed = _docs(command[:LONG])
    for words in segments(text, len(command) > LONG):
        if words[0] == "cd" and len(words) > 1:
            cwd = os.path.join(cwd or "/", os.path.expanduser(words[1]))
            continue
        if hit := _segment(words, cwd, depth):
            return hit
    inner = [a or b for a, b in _SUB.findall(re.sub(r"'[^']*'", "''", text))]  # $(…) 和 `…` 里的也会执行；单引号里的不会
    return next((hit for x in fed + inner if (hit := _command(x, cwd, depth + 1))), None)


def judge(tool, tin, cwd=""):
    tin = tin if isinstance(tin, dict) else {}
    if tool == "Bash":
        return _command(str(tin.get("command") or ""), cwd)
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = str(tin.get("file_path") or tin.get("notebook_path") or "")
        return (CODE, path) if is_code(path, cwd) else None
    return None
