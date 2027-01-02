"""TOML 文本最小编辑：只动我们自己那一节，别人的键、注释、顺序原样保留。

不用序列化整份文件——`tomllib` 只读；反过来写会把用户手写的注释、键顺序、
`startup_timeout_sec = 120` 这类值全都改掉（`codex mcp add` 就是这么干的）。
"""
import re

HEADER = re.compile(r"^\s*\[\[?\s*([^\]]+?)\s*\]?\]\s*$")
KEY = re.compile(r"^\s*([A-Za-z0-9_.\"'-]+)\s*=")


def header_name(line):
    match = HEADER.match(line)
    return match.group(1).strip().strip('"') if match else None


def section_range(lines, table):
    """-> (起, 止)，`[起, 止)` 是这一节正文的边界（不含后面紧跟的空行）；没有返回 None。"""
    start = None
    for i, line in enumerate(lines):
        name = header_name(line)
        if name is None:
            continue
        if start is None:
            if name != table:
                continue
            start = i
        else:
            return start, _trim(lines, start, i)
    return (start, _trim(lines, start, len(lines))) if start is not None else None


def _trim(lines, start, end):
    """节尾空行不算这一节，免得删节时连带吃掉别人的空行。"""
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return end


def _norm(text):
    return re.sub(r"\s+", " ", text.strip())


def read(lines, table):
    """-> {键: 值文本}，只认这一节里的简单 `key = value`。"""
    span = section_range(lines, table)
    if span is None:
        return {}
    seen = {}
    for line in lines[span[0] + 1:span[1]]:
        match = KEY.match(line)
        if match:
            seen[match.group(1).strip('"')] = _norm(line.split("=", 1)[1])
    return seen


def matches(lines, table, wanted):
    """这一节是否已经是期望状态：`wanted` 的键都在且一致（用户自己加的键不算冲突）。"""
    seen = read(lines, table)
    return bool(seen) and all(seen.get(k) == _norm(v) for k, v in wanted.items())


def upsert(text, table, wanted):
    """把 `wanted`（键 -> TOML 字面量文本）写进 `[table]`；-> (新文本, 有没有改动)。"""
    lines = text.splitlines()
    span = section_range(lines, table)
    if span is None:
        head = text.rstrip("\n")
        body = [f"[{table}]", *(f"{k} = {v}" for k, v in wanted.items())]
        return (head + "\n\n" if head else "") + "\n".join(body) + "\n", True
    if matches(lines, table, wanted):
        return text, False
    start, end = span
    body = lines[start + 1:end]
    for key, value in wanted.items():
        line = f"{key} = {value}"
        hit = [i for i, l in enumerate(body)
               if (KEY.match(l) and KEY.match(l).group(1).strip('"') == key)]
        if hit:
            body[hit[0]] = line
        else:
            body.append(line)
    return _join(lines[:start + 1] + body + lines[end:], text.endswith("\n")), True


def drop(text, table):
    """删掉 `[table]` 整节；-> (新文本, 有没有改动)。"""
    lines = text.splitlines()
    span = section_range(lines, table)
    if span is None:
        return text, False
    new = lines[:span[0]] + lines[span[1]:]
    while new and not new[-1].strip():
        new.pop()
    return _join(_squeeze(new), text.endswith("\n")), True


def _squeeze(lines):
    """删节处别留两个连着空行。"""
    out = []
    for line in lines:
        if not line.strip() and out and not out[-1].strip():
            continue
        out.append(line)
    return out


def _join(lines, trailing):
    body = "\n".join(lines).rstrip("\n")
    return body + ("\n" if trailing and body else "")
