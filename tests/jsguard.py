"""整页内联脚本的静态守卫：语法能过 node --check；裸调用的函数名都有定义（防上线后 ReferenceError）。
不是完整解析器：先剥掉字符串 / 模板 / 注释 / 正则字面量，再按名字做差集，够抓「调用了但没装配进来」。"""
import re
import subprocess
import tempfile

KEYWORDS = set("if for while switch catch function return typeof new delete void in of do else with throw case async await yield super".split())
# 浏览器 / 语言内建：页面里以裸名字调用的那些
BUILTINS = set("""fetch setTimeout clearTimeout setInterval clearInterval requestAnimationFrame cancelAnimationFrame matchMedia getSelection
getComputedStyle encodeURIComponent decodeURIComponent encodeURI parseInt parseFloat isNaN isFinite alert confirm prompt atob btoa
String Number Boolean Array Object Date Promise Error TypeError RegExp Math JSON Symbol Map Set WeakMap Blob File FileReader FormData URL
URLSearchParams Image Audio AudioContext BroadcastChannel Float32Array Notification AbortController MutationObserver ResizeObserver IntersectionObserver DOMParser XMLHttpRequest
EventSource WebSocket CustomEvent Event KeyboardEvent Uint8Array TextEncoder TextDecoder Intl queueMicrotask structuredClone
ClipboardItem ClipboardEvent createImageBitmap addEventListener removeEventListener""".split())


def scripts(html):
    """页面里每个 <script> 块的正文。"""
    return re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)


def check_syntax(js):
    """-> node 的报错文本；语法没问题返回空串。"""
    with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as f:
        f.write(js)
        f.flush()
        r = subprocess.run(["node", "--check", f.name], capture_output=True, text=True, timeout=30)
    return "" if r.returncode == 0 else r.stderr[-600:]


def _regex_end(js, i):
    """js[i] 是正则字面量开头的 /，返回它结束后的下标。"""
    j, in_class = i + 1, False
    while j < len(js) and js[j] != "\n":
        ch = js[j]
        if ch == "\\":
            j += 2
            continue
        if ch == "[":
            in_class = True
        elif ch == "]":
            in_class = False
        elif ch == "/" and not in_class:
            return j + 1
        j += 1
    return i + 1  # 不是正则（是除号）


def strip(js):
    """把字符串、模板、注释、正则字面量换成空格，代码结构留着。"""
    out, i, n, prev = [], 0, len(js), ""
    while i < n:
        ch, two = js[i], js[i:i + 2]
        if two == "//":
            i = js.find("\n", i) if "\n" in js[i:] else n
        elif two == "/*":
            i = js.find("*/", i + 2) + 2 if "*/" in js[i + 2:] else n
        elif ch in "\"'`":
            j = i + 1
            while j < n and js[j] != ch:
                j += 2 if js[j] == "\\" else 1
            i = j + 1
            out.append(" S ")
            prev = "S"
        elif ch == "/" and (prev == "" or prev in "(,=:[!&|?{};+-*%<>~^" or out and re.search(r"\b(return|typeof|case)\s*$", "".join(out[-12:]))):
            i = _regex_end(js, i)
            out.append(" R ")
            prev = "R"
        else:
            out.append(ch)
            if not ch.isspace():
                prev = ch
            i += 1
    return "".join(out)


def undefined_calls(js):
    """裸调用了、但整段脚本里找不到定义（函数声明 / 赋值 / 形参 / 内建）的名字。"""
    code = strip(js)
    called = set(re.findall(r"(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(", code)) - KEYWORDS
    defined = set(re.findall(r"\bfunction\s+([A-Za-z_$][\w$]*)", code))
    defined |= set(re.findall(r"(?<![.\w$])([A-Za-z_$][\w$]*)\s*=(?!=)", code))
    defined |= set(re.findall(r"\b(?:var|let|const)\s+([A-Za-z_$][\w$]*)", code))
    for params in re.findall(r"\bfunction\b[^(]*\(([^)]*)\)", code) + re.findall(r"\bcatch\s*\(([^)]*)\)", code):
        defined |= set(re.findall(r"[A-Za-z_$][\w$]*", params))
    for params in re.findall(r"\(([\w$,\s]*)\)\s*=>", code) + re.findall(r"(?<![\w$])([A-Za-z_$][\w$]*)\s*=>", code):
        defined |= set(re.findall(r"[A-Za-z_$][\w$]*", params))
    return sorted(called - defined - BUILTINS)
