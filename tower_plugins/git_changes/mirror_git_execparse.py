"""Codex `exec` 文本里只认真实工具调用的静态实参。

一段 `exec` 的 input 是 JS 代码：`tools.apply_patch("…")` / `tools.write({path:"…"})` 与
`tools.exec_command({cmd:"…"})` 混排。全文本子串搜索会把 shell 参数、注释、文档里的补丁样例
当成写证据（见审核 Finding 2），所以这里只做三件事：

1. 扫 JS 代码区，跳过字符串 / 模板字符串 / 注释里的伪调用；
2. `apply_patch` 只取紧随其后的**第一个双引号静态实参**，且必须含完整 Begin/End Patch 边界；
3. `write` 只取该对象字面量里的 `path:` 双引号静态值。

变量、拼接、模板插值、单引号实参一律不认（不 eval、不执行、不猜），调用方回落到手选。
"""
import json

TOOLS = ("apply_patch", "write")
HEADERS = ("*** Update File: ", "*** Add File: ", "*** Delete File: ", "*** Move to: ")
BEGIN, END = "*** Begin Patch", "*** End Patch"


def _skip_string(text, i):
    """i 指向引号；返回闭合后的下标（未闭合返回 len）。`'` `"` 都按转义跳过。"""
    quote, i, n = text[i], i + 1, len(text)
    while i < n:
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == quote:
            return i + 1
        i += 1
    return n


def _skip_template(text, i):
    """模板字符串：整体跳过（含 ${…} 插值），插值里的内容也不当代码认。"""
    return _skip_string(text, i)


def _code_spans(text):
    """逐个给出「代码区起点」的候选下标（字符串/模板/注释里的不算）。"""
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "/" and text.startswith("//", i):
            cut = text.find("\n", i)
            i = n if cut < 0 else cut + 1
        elif ch == "/" and text.startswith("/*", i):
            cut = text.find("*/", i + 2)
            i = n if cut < 0 else cut + 2
        elif ch in ("'", '"', "`"):
            i = _skip_template(text, i)
        else:
            if text.startswith("tools.", i):
                yield i
            i += 1


def _static_string(text, i):
    """i 处必须是双引号静态字符串；-> (值, 结束下标) 或 (None, i)。"""
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    if i >= len(text) or text[i] != '"':
        return None, i  # 模板/单引号/变量都不认
    try:
        value, end = json.JSONDecoder().raw_decode(text, i)
    except ValueError:
        return None, i
    return (value, end) if isinstance(value, str) else (None, i)


def _closing(text, i, opener="(", closer=")"):
    """从 i 处的 opener 走到配对的 closer，跳过字符串；找不到返回 -1。"""
    depth, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"', "`"):
            i = _skip_string(text, i)
            continue
        if text.startswith("//", i):
            cut = text.find("\n", i)
            i = n if cut < 0 else cut + 1
            continue
        if text.startswith("/*", i):
            cut = text.find("*/", i + 2)
            i = n if cut < 0 else cut + 2
            continue
        if ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def patch_paths(patch):
    """补丁文本 -> 头路径；必须先有 Begin/End 边界，只在窗口内取。"""
    if not isinstance(patch, str):
        return []
    start = patch.find(BEGIN)
    if start < 0:
        return []
    stop = patch.find(END, start + len(BEGIN))
    if stop < 0:
        return []

    out, window, pos = [], patch[start + len(BEGIN):stop], 0
    while True:
        hits = [(window.find(h, pos), len(h)) for h in HEADERS]
        hits = [(i, n) for i, n in hits if i >= 0]
        if not hits:
            return out
        i, n = min(hits)
        row = window[i + n:]
        cut = row.find("\n")
        out.append((row if cut < 0 else row[:cut]).strip())
        pos = i + n + (cut if cut >= 0 else len(row))


def _write_path(segment, key="path"):
    """`tools.write({…})` 的对象字面量文本 -> key 静态值；只认顶层键。"""
    body, pos, key = segment[1:-1], 0, key
    while True:
        k = body.find(key, pos)
        if k < 0:
            return None
        pos = k + len(key)
        rest = body[pos:].lstrip()
        if not rest.startswith(":"):
            continue
        if not rest[1:].lstrip().startswith('"'):
            return None  # 动态 path：不认，也不许往后扫别的
        value, _ = _static_string(body, pos + (len(body[pos:]) - len(rest)) + 1)
        return value if isinstance(value, str) else None


def paths(text):
    """exec 文本 -> 写路径列表（按出现顺序）；只认真实调用的静态实参。"""
    if not isinstance(text, str):
        return []
    out = []
    for at in _code_spans(text):
        name = next((t for t in TOOLS if text.startswith("tools." + t + "(", at)), None)
        if not name:
            continue
        i = at + len("tools.") + len(name)
        close = _closing(text, i)
        if close < 0:
            continue
        if name == "apply_patch":
            value, _ = _static_string(text, i + 1)
            out.extend(patch_paths(value))
        else:
            if text[i + 1:].lstrip()[:1] != "{":
                continue
            start = i + 1 + (len(text[i + 1:]) - len(text[i + 1:].lstrip()))
            end = _closing(text, start, "{", "}")
            if end > start:
                value = _write_path(text[start:end + 1])
                if value:
                    out.append(value)
    return out
