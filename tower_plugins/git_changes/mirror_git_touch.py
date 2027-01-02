"""一次工具调用的字面内容说明了什么：有没有提交某个标题、有没有可能改到某个文件。纯文本判断，不执行、不读盘。"""
import re

EDITS = {"write", "edit", "multiedit", "notebookedit"}
COMMIT = re.compile(r"\bgit\b(?:(?!\bgit\b)[^\n;&|]){0,400}?\scommit\b")
FROM_FILE = re.compile(r"\s(?:-\w*F|--file)\b|\$\(\s*(?:cat\b|<)|-\w*m\s*\"?\$\{?\w")   # 说明不在命令里：来自文件或变量
UNQUOTE = (("'\\''", "'"), ("'\"'\"'", "'"), ('\\"', '"'), ("\\$", "$"), ("\\`", "`"))
SEND = re.compile(r"\bherdr\s+(?:pane|agent)\b(?:[^\n;&|'\"]|'[^']*'|\"(?:[^\"\\]|\\.)*\")*", re.S)   # 连同发过去的整段话
ESCAPED = re.compile(r"\\([ ()\[\]&'])")
AFTER = re.compile(r"[\w\-]|\.\w")                     # 文件名后面还连着字：是更长的名字
JOINED = re.compile(r"[\w.\-/$~}]")                    # 路径前面还连着字：是别的目录
ROOT = re.compile(r"(?:(?:\.{1,2}/)+|\$(?:\w{1,60}|\{\w{1,60}\}|\([^()\n]{1,99}\))\"?/|~/)\Z")
HEREDOC = re.compile(r"<<-?\s*['\"]?\w")
QUOTED = re.compile(r"'[^'\n]*'|\"[^\"\n]*\"")
SPLIT = re.compile(r"\|\||&&|[;|\n]|(?<!>)&(?![>\d])")
REDIRECT = re.compile(r"(?<![<>&=-])>{1,2}(?!\s*(?:/dev/null|&))")
READERS = re.compile(r"""(?:\w+=\S*\s+)*(?:env\s+)?(?:
    (?:cd|cat|head|tail|less|grep|egrep|rg|ugrep|ls|wc|stat|file|diff|cmp|echo|printf|true|sleep|pwd|which|md5|shasum|uniq|cut|jq|nl|test|\[)(?=\s|$)
    |sed\s+-n\s | sort\b(?!.*\s(?:-\w*o|--output)) | find\s(?!.*\s-(?:exec|delete)) | pytest\b | node\s+--check\b
    |git\s+(?:-[Cc]\s+\S+\s+|--no-pager\s+)*(?:diff|log|show|status|blame|grep|add|commit|push|ls-files|rev-parse)\b
    |(?:\S*/)?python[\d.]*\s+(?:-[WX]\s+\S+\s+|-[A-VYZa-ln-z]+\s+)*-m\s+(?:pytest|unittest|py_compile|json\.tool)\b)""", re.X)


def shell(name, args, command):
    """这次调用执行的命令文本；不是跑命令的工具给空串。Codex 把命令写在一段脚本里，先还原转义。"""
    if isinstance(command, str):
        return command
    text = args.get("input")
    return text.replace("\\n", "\n") if isinstance(text, str) else ""


def is_edit(name):
    return str(name or "").lower() in EDITS


def written(text, subject):
    """标题作为完整的一行 / 一个引号串出现在文本里；只是夹在别的词里不算。"""
    end = r"\s{0,20}(?:$|[\n\"'`\\]|[;&|)])"
    form = re.compile(r"(?:^|[\n\"'`]|\s-\w*m\s{0,9}|--message[=\s])\s{0,20}" + re.escape(subject) + end)
    plain = text
    for raw, char in UNQUOTE:
        plain = plain.replace(raw, char)
    return bool(form.search(text) or form.search(plain))


def commits(text):
    """这条命令自己在跑 git commit；把提交命令发给别的终端去跑的不算。"""
    return bool(COMMIT.search(text) and COMMIT.search(SEND.sub("", text)))


def aims(text, full):
    """命令里有没有写到这个文件：按整个文件名认；带目录的，目录也要对得上。逐字往回比，长命令也只走一遍。"""
    text, parts = ESCAPED.sub(r"\1", text), full.strip("/").split("/")
    name, at = parts[-1], text.find(parts[-1])
    while at >= 0:
        end = at + len(name)
        if not AFTER.match(text, end) and _leads(text, at, parts[:-1]):
            return True
        at = text.find(name, end)
    return False


def _leads(text, at, folders):
    """文件名前面写的目录是不是这个文件的：一级级往上对，对到头是空白引号、`./`、`$变量/`、`~/` 或根目录都算。"""
    while folders and text.endswith(folders[-1] + "/", 0, at) and at > len(folders[-1]):
        at, folders = at - len(folders[-1]) - 1, folders[:-1]
    if not folders and at and text[at - 1] == "/":
        at -= 1                                        # 完整的绝对路径
    elif at and text[at - 1] == "/":
        lead = ROOT.search(text, max(0, at - 200), at)
        if not lead:
            return False
        at = lead.start()
    return not at or not JOINED.match(text[at - 1])


def only_reads(text):
    """每一段都是看文件、跑测试、提交这类不改内容的命令，也没有重定向到文件。拿不准就当它会写。"""
    bare = QUOTED.sub("''", text)
    if HEREDOC.search(text) or REDIRECT.search(bare):
        return False
    parts = (p.strip(" \t({") for p in SPLIT.split(bare))
    return all(READERS.match(p) for p in parts if p and p not in ("}", ")") and p[0] != "#")
