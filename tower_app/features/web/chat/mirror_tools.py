"""mirror_tools.py — 对话里的工具调用：Claude 的 tool_use / tool_result 与 Codex 的 function_call / *_output 按 id 配对，
翻成 {id,name,kind,arg,desc,status,out,diff}。没有结果算「run」（在跑），不算失败；Read 的正文和原文件全文都不下发。
文字（命令、输出、diff 每行、任务）出口统一过 mask。Acc 一次扫完整个尾窗，顺带汇总任务清单和文件改动。"""
import hashlib, json, re

import tower_app.features.web.chat.mirror_diff as mirror_diff
import tower_app.features.web.chat.mirror_todo as mirror_todo
from tower_app.features.web.core import message_rows
from tower_app.features.sessions.bgtasks import timeline
from tower_app.features.web.core.mirror_mask import display

ARG, LINE, HEAD, FULL = 200, 300, 6, 12
GROUP_MAX = 20
KIND = {"Bash": "bash", "Read": "read", "Grep": "grep", "Glob": "glob", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit",
        "Write": "write", "EnterWorktree": "tree", "ExitWorktree": "tree", "TodoWrite": "todo", "update_plan": "todo", "WebFetch": "web", "WebSearch": "web",
        "codemode": "codemode"}  # 最后一项是 pi 的 JS 调工具入口（claude/opencode 没有同名工具）
HIDE = {"Agent", "Task", "TaskCreate", "TaskUpdate", "TaskGet", "TaskList", "TaskOutput", "TaskStop"}  # 有专门的小卡片 / 只进任务清单
TODO_EV = {"TodoWrite", "TaskCreate", "TaskUpdate", "update_plan"}
ARGKEY = {"bash": ("command",), "read": ("file_path",), "edit": ("file_path", "notebook_path"), "write": ("file_path",),
          "grep": ("pattern",), "glob": ("pattern",), "web": ("url", "query")}
BASH = {"exec", "exec_command", "shell", "local_shell", "shell_command"}
HEADER = re.compile(r"^Script (?:completed|failed)\nWall time [\d.]+ seconds\nOutput:\n?")
EXIT = re.compile(r"Exit code:?\s*(\d+)|\"exit_code\":\s*(\d+)")
SGR_ESC = re.compile(r"\x1b\[[0-9;]*m")
SGR_BARE = re.compile(r"\[(?:0|1|2|3|4|7|9|22|23|24|27|29|3[0-9]|4[0-9]|9[0-7]|10[0-7])(?:;\d{1,3})*m(?!\])")  # ESC 被丢后的残码；颜色码总是成对出现，见 _plain
JS_PATCH = re.compile(r'\bpatch\s*=\s*("(?:[^"\\]|\\.)*")')
JS_CMD = re.compile(r'\bcmd"?\s*:\s*("(?:[^"\\]|\\.)*")')


def _one(v, n=ARG):
    return display(" ".join(str(v).split()))[:n] if v else ""


def _d(x):
    return x if isinstance(x, dict) else {}


def _content(o):
    c = _d(o.get("message")).get("content")
    return c if isinstance(c, list) else []


def objs(lines, notes=False):
    """transcript 行 -> [dict]，坏行跳过。notes：顺带插上后台命令的结束行（对话页用）。"""
    out = []
    for ln in lines:
        try:
            o = json.loads(ln)
        except ValueError:
            continue
        if isinstance(o, dict):
            out.append(o)
    from tower_app.features.web.core.step_rows import normalize as agy_normalize
    if notes:
        out = timeline.insert(out)
    return agy_normalize(out)  # Antigravity 的行换成 Claude 形状；其他文件原样


class Ms(list):
    """消息条目列表，多带一个 .ov（Acc.overview 的结果：任务清单、文件改动汇总）。"""

    def __init__(self, items=(), ov=None):
        super().__init__(items)
        self.ov = ov
        self._scope = None

    def add_tools(self, new, ts, scope=None):
        """同源消息的相邻工具合组，每20项稳定分段；默认feed与历史窗保持相同身份。"""
        while new:
            if self and self[-1][0] == "tools" and self._scope == scope and len(self[-1][1]) < GROUP_MAX:
                size = min(len(new), GROUP_MAX - len(self[-1][1]))
                self[-1][1].extend(new[:size])
            else:
                size = min(len(new), GROUP_MAX)
                self.append(("tools", list(new[:size]), new[0]["id"], ts or "", []))
            self._scope = scope
            new = new[size:]


def pairs(objs):
    """所有行 -> {tool_use_id / call_id: (结果块, toolUseResult)}。"""
    res = {}
    for o in objs:
        pl = o.get("payload")
        if o.get("type") == "message" and isinstance(o.get("message"), dict):  # pi
            if got := message_rows.result_of(o):
                res[got[0]] = got[1]
        elif o.get("type") == "response_item" and isinstance(pl, dict):
            if pl.get("type") in ("function_call_output", "custom_tool_call_output"):
                res[pl.get("call_id")] = (pl, None)
        elif o.get("type") == "user":
            for b in _content(o):
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    res[b.get("tool_use_id")] = (b, o.get("toolUseResult"))
    return res


def _plain(t):
    """工具输出里的颜色码剥掉：带 ESC 的一律剥；ESC 已丢的残码（`[32m` `[0m`）只在同一段里出现 ≥2 处标准 SGR 形态时才剥，单个 `[1m`、`a[2m]`、`[1]`、`[x]` 原样留。"""
    if "[" not in t:
        return t
    t = SGR_ESC.sub("", t)
    return SGR_BARE.sub("", t) if len(SGR_BARE.findall(t)) >= 2 else t


def _text(blk, tur):
    if isinstance(tur, dict) and ("stdout" in tur or "stderr" in tur):
        return _plain("\n".join(x for x in (tur.get("stdout"), tur.get("stderr")) if isinstance(x, str) and x))
    c = blk.get("content", blk.get("output")) if blk else None
    if isinstance(c, list):
        c = "\n".join(b["text"] for b in c if isinstance(b, dict) and isinstance(b.get("text"), str))
    return _plain(HEADER.sub("", c)) if isinstance(c, str) else ""


def _out(text):
    """文本 -> {"head","tail","total"}：只留前 6 行和后 6 行（共 ≤12 行全给），每行过 mask。"""
    if not text.strip():
        return None
    total = text.count("\n") + 1
    if total <= FULL:
        lines, tail = text.split("\n"), []
    else:
        lines, tail = text[:8000].split("\n")[:HEAD], text[-8000:].split("\n")[-HEAD:]
    return {"head": [display(x)[:LINE] for x in lines], "tail": [display(x)[:LINE] for x in tail], "total": total}


def _status(blk, tur, codex):
    if blk is None:
        return "run"
    if not codex:
        return "err" if blk.get("is_error") else "ok"
    text = _text(blk, tur)
    header = re.match(r'^(?:Chunk ID: [\w-]+\n)?(?:Wall time: [\d.]+ seconds\n)?'
                      r'Process (?:exited with code (-?\d+)|running with session ID \d+)(?:\r?\n|$)', text)
    if header:
        return 'run' if header[1] is None else 'err' if int(header[1]) else 'ok'
    m = EXIT.search(text)
    return "err" if (m and int(m.group(1) or m.group(2))) or str(blk.get("output", "")).startswith("Script failed") else "ok"


def _make(tid, name, kind, arg, blk, tur, codex=False, **kw):
    t = {"id": str(tid), "name": name, "kind": kind, "arg": arg, "status": _status(blk, tur, codex)}
    if blk is not None and kind == "read" and not blk.get("is_error"):
        n = _d(_d(tur).get("file")).get("numLines")
        t["out"] = {"head": [], "tail": [], "total": n if isinstance(n, int) else _text(blk, tur).count("\n") + 1}
    elif blk is not None and not kw.get("diff") and (o := _out(_text(blk, tur))):
        t["out"] = o
    t.update({k: v for k, v in kw.items() if v})
    return t


def _todos(raw):
    """TodoWrite / update_plan 的清单原文 -> [{"s": 状态, "c": 文字}]（文字过 mask），对话里直接画 ☐/◼/☒。"""
    its = [mirror_todo._item(x.get("content") or x.get("step"), x.get("status")) for x in raw if isinstance(x, dict)]
    return [{"s": i["status"], "c": i["content"]} for i in its if i["content"]]


def _operation(name, inputs):
    if isinstance(inputs, dict) and (name in BASH or name == 'Bash'):
        inputs = {key: value for key, value in inputs.items() if key not in ('description', 'yield_time_ms', 'max_output_tokens')}
    if not inputs:
        return ''
    payload = json.dumps([name, inputs], sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode()).hexdigest()[:24]


def _claude(b, res):
    name, inp = b.get("name") or "", _d(b.get("input"))
    blk, tur = res.get(b.get("id"), (None, None))
    kind = KIND.get(name, "other")
    no_patch = bool(b.get("_pi") or b.get("_agy"))  # pi/agy 的 toolCall：没有 toolUseResult，改动从参数里的 old/new 现算
    arg = next((_one(inp[k]) for k in ARGKEY.get(kind, ()) if inp.get(k)), "")
    if kind == "codemode":
        arg = message_rows.codemode_arg(inp.get("code"))
    elif kind == "todo":
        raw = inp.get("todos") or []
        arg = f"{len(raw)} 项 · 完成 {sum(isinstance(x, dict) and x.get('status') == 'completed' for x in raw)}"
    elif kind in ("other", "tree"):
        arg = name.split("__")[-1] + (" " + _one(next(iter(inp.values()), ""), 120) if inp else "")
    diff = None
    if kind in ("edit", "write") and not (blk and blk.get("is_error")):
        diff = (mirror_diff.from_input(inp.get("file_path"), inp, new=kind == "write", raw=True) if no_patch else None) \
            or (mirror_diff.from_claude(name, inp, tur, raw=True) if blk is not None else None)
    t = _make(b.get("id"), name, kind, arg, blk, tur, diff=diff, desc=_one(inp.get("description")) if kind == "bash" else "",
              todos=_todos(inp.get("todos") or []) if kind == "todo" else None)
    t["_ev"] = (name, inp, tur)
    t['operation'] = _operation(name, inp)
    return t


def _json(s):
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        return {}


def _cmd(a):
    c = a.get("cmd") or a.get("command") or ""
    return c[-1] if isinstance(c, list) and len(c) >= 3 and c[-2] in ("-lc", "-c") else (" ".join(map(str, c)) if isinstance(c, list) else str(c))


def _codex(pl, res):
    name, cid = pl.get("name") or "", pl.get("call_id")
    blk, tur = res.get(cid, (None, None))
    raw = pl.get("input") if pl.get("type") == "custom_tool_call" else pl.get("arguments")
    raw = raw if isinstance(raw, str) else ""
    plain = raw.lstrip().startswith(("*** Begin", "const ", "tools.", "await ", "let "))  # 不是 JSON：补丁原文或一段 JS
    args = {} if plain else _d(_json(raw))
    patch = raw if raw.lstrip().startswith("*** Begin") else (args.get("input") if name == "apply_patch" else None)
    if name in BASH and (m := JS_PATCH.search(raw)):
        patch = _json(m.group(1))
    if isinstance(patch, str) and "*** Begin Patch" in patch:
        ok = blk is not None and _status(blk, tur, True) == "ok"
        operation = _operation(name, args or raw)
        return [_make(f"{cid}:{i}", "apply_patch", "write" if d["isNew"] else "edit", d["file"], blk, tur, True, diff=d if ok else None, operation=operation)
                for i, d in enumerate(mirror_diff.from_patch(patch, raw=True))]
    if name == "update_plan":
        t = _make(cid, name, "todo", f"{len(args.get('plan') or [])} 项", blk, tur, True, todos=_todos(args.get("plan") or []))
        t["_ev"] = (name, args, None)
        return [t]
    if name in BASH:
        m = JS_CMD.search(raw)
        cmd = _cmd(args) or (_json(m.group(1)) if m else "") or "执行脚本 " + raw[:80]
        return [_make(cid, name, "bash", _one(cmd), blk, tur, True, operation=_operation(name, args or raw))]
    return [_make(cid, name, "other", name + " " + _one(raw, 80), blk, tur, True, operation=_operation(name, args or raw))]


class Acc:
    """扫整个尾窗：take(行) 取出该行里的新工具调用（按 id 去重）；overview() 汇总任务清单和文件改动。"""

    def __init__(self, objs):
        self.res, self.seen, self.ev, self.shown = pairs(objs), set(), [], []

    def take(self, o, side=False):
        pl, calls = o.get("payload"), []
        if o.get("type") == "message" and isinstance(o.get("message"), dict):  # pi
            calls = [_claude(b, self.res) for b in message_rows.call_blocks(o)]
        elif o.get("type") == "response_item" and isinstance(pl, dict):
            if pl.get("type") in ("function_call", "custom_tool_call"):
                calls = _codex(pl, self.res)
        elif o.get("type") == "assistant" and (side or not o.get("isSidechain")):
            calls = [_claude(b, self.res) for b in _content(o) if isinstance(b, dict) and b.get("type") == "tool_use"]
        out = []
        for t in calls:
            if t["id"] in self.seen:
                continue
            self.seen.add(t["id"])
            ev = t.pop("_ev", None)
            if ev and ev[0] in TODO_EV:
                self.ev.append(ev)
            if t["name"] not in HIDE:
                out.append(t)
        self.shown += out
        return out

    def overview(self, whole=True):
        fs, add, dele = mirror_diff.merge([t["diff"] for t in self.shown if t.get("diff")])
        return {"todo": mirror_todo.replay(self.ev, whole), "files": fs, "add": add, "del": dele}


def summary(ov):
    """overview -> /m 回包里的 {"todo", "chg"}（改动胶囊要的 n / +x / −y，没有改动 chg 为 None）。"""
    ov = ov or {}
    fs = ov.get("files") or []
    return {"todo": ov.get("todo"), "chg": {"n": len(fs), "add": ov["add"], "del": ov["del"]} if fs else None}
