"""mirror_diff.py — 会话改了哪些文件：Edit/Write/MultiEdit 的 structuredPatch、Codex apply_patch 补丁 -> 小 diff。
每行过 mask；.env / *secret* / *credential* 等敏感文件整个隐藏；单文件最多留 LIMIT 行。纯函数。"""
import re

from tower_app.features.web.core.mirror_mask import display, mask
from tower_app.features.web.chat.mirror_wdiff import pair

LIMIT, LINE = 400, 400
HIDE = "(含敏感信息，已隐藏)"
SECRET = re.compile(r"(^|/)(\.env[^/]*|[^/]*(?:secret|credential|password|passwd)[^/]*|[^/]*(?:账号|密码)[^/]*"
                    r"|id_(?:rsa|ed25519)[^/]*|[^/]*\.(?:pem|key|p12|pfx))$", re.I)


def hidden(path):
    return bool(SECRET.search(path or ""))


def build(path, hunks, new=False, mod=False, raw=False):
    """hunks [{os,ns,lines:[[符号,文字]]}] -> {file,add,del,isNew,hunks,...}。
    raw=True（本地展示）：原文输出、不按文件名整块隐藏；raw=False 保持旧的遮码与隐藏口径。"""
    conv = display if raw else mask
    flat = [l[0] for h in hunks for l in h["lines"]]
    d = {"file": conv(path), "add": flat.count("+"), "del": flat.count("-"), "isNew": bool(new)}
    if mod:
        d["mod"] = True
    if not raw and hidden(path):
        return {**d, "hidden": True, "hunks": [{"os": 0, "ns": 0, "lines": [[" ", HIDE]]}]}
    left, out = LIMIT, []
    for h in hunks:
        ls = h["lines"][:left]
        left -= len(ls)
        if ls:
            ls = [(c, conv(t)[:LINE]) for c, t in ls]
            out.append({"os": h["os"], "ns": h["ns"], "lines": [[c, t, r] if r else [c, t] for (c, t), r in zip(ls, pair(ls))]})  # 第三项：词级变动区间
    if sum(len(h["lines"]) for h in out) < len(flat):
        d["trunc"] = True
    return {**d, "hunks": out}


def _sym(line):
    return (line[:1], line[1:]) if line[:1] in ("+", "-", " ") and line else (" ", line)


def _from_input(inp):
    """没有 structuredPatch 时（MultiEdit）退回 input 里的 old/new，没有行号。"""
    edits = inp.get("edits") if isinstance(inp.get("edits"), list) else [inp]
    hs = [{"os": 0, "ns": 0, "lines": [["-", x] for x in str(e.get("old_string") or "").splitlines()]
           + [["+", x] for x in str(e.get("new_string") or "").splitlines()]} for e in edits if isinstance(e, dict)]
    return hs if any(h["lines"] for h in hs) else None


def from_claude(name, inp, tur, raw=False):
    """Edit/Write/MultiEdit 的 input 和 toolUseResult -> diff；没有成功结果（在跑、失败）返回 None。
    raw=True 供本地工具详情展示（原文、不按文件名隐藏）；默认保持旧的脱敏口径。"""
    if not isinstance(tur, dict) or not tur.get("filePath"):
        return None
    sp = tur.get("structuredPatch")
    if isinstance(sp, list) and sp:
        hunks = [{"os": h.get("oldStart", 0), "ns": h.get("newStart", 0), "lines": [list(_sym(x)) for x in h.get("lines") or [] if isinstance(x, str)]}
                 for h in sp if isinstance(h, dict)]
    elif name == "Write" and isinstance(tur.get("content"), str):
        hunks = [{"os": 0, "ns": 1, "lines": [["+", x] for x in tur["content"].splitlines()]}]
    elif name == "MultiEdit" and (hunks := _from_input(inp if isinstance(inp, dict) else {})):
        pass
    else:
        return None
    return build(tur["filePath"], hunks, tur.get("type") == "create", tur.get("userModified"), raw=raw)


FILE = re.compile(r"^\*\*\* (Update|Add|Delete) File: (.+?)\s*$")


def from_input(path, inp, new=False, raw=False):
    """没有 structuredPatch 的工具（pi 的 edit/write）-> diff：edits 里的 old/new，或 write 的整份 content。
    没有可展示的内容返回 None（不是失败，只是这笔改动本来就没正文）。"""
    inp = inp if isinstance(inp, dict) else {}
    hunks = _from_input(inp)
    if not hunks and isinstance(inp.get("content"), str) and inp["content"]:
        hunks = [{"os": 0, "ns": 1, "lines": [["+", x] for x in inp["content"].splitlines()]}]
    return build(path, hunks, new, raw=raw) if hunks and path else None


def from_patch(text, raw=False):
    """Codex apply_patch 补丁文本 -> [diff]（每个文件一个）；没有行号（os/ns 记 0）。
    raw=True 供本地展示原文，默认保持旧口径。"""
    out, cur, hunk = [], None, None
    for ln in (text or "").splitlines():
        m = FILE.match(ln)
        if m:
            cur, hunk = [m.group(2), m.group(1), []], None
            out.append(cur)
            if m.group(1) == "Delete":
                cur[2].append({"os": 0, "ns": 0, "lines": [[" ", "(删除文件)"]]})
        elif cur is None or ln.startswith(("*** End", "*** Begin", "*** Move")):
            continue
        elif ln.startswith("@@"):
            hunk = None
        else:
            if hunk is None:
                hunk = {"os": 0, "ns": 0, "lines": []}
                cur[2].append(hunk)
            hunk["lines"].append(list(_sym(ln)))
    return [build(p, hs, kind == "Add", raw=raw) for p, kind, hs in out if hs]


def merge(diffs):
    """按时间顺序的 diff 列表 -> ({path,add,del,isNew,hunks,n} 列表, 总 +, 总 −)。同一文件的 hunk 依次排下去，不是净 diff。"""
    files = {}
    for d in diffs:
        f = files.setdefault(d["file"], {"path": d["file"], "add": 0, "del": 0, "isNew": d["isNew"], "hunks": [], "n": len(files)})
        f["add"] += d["add"]
        f["del"] += d["del"]
        f["hunks"] += d["hunks"]
        for k in ("mod", "hidden", "trunc"):
            if d.get(k):
                f[k] = True
    fs = list(files.values())
    return fs, sum(f["add"] for f in fs), sum(f["del"] for f in fs)
