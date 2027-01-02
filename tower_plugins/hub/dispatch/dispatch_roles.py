#!/usr/bin/env python3
"""派活分工：个人/工作两组各自的组长、执行者用什么起。额度页（/quota）读写，总管和组长派活前读。

  dispatch_roles.py [--hub personal|work]            打印当前分工和各自的起法
  dispatch_roles.py set --hub work --lead claude --worker-model gpt-6.1-sol

每个角色存 kind/model/effort 三个自由文本（空值存 ""），不限白名单；只影响之后新开的线，在跑的不动。
存 <主仓库>/.local/dispatch-roles.json：{"personal": {"lead": {...}, "worker": {...}}, "work": {...}}
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
import argparse
import fcntl
import json
import re
import shlex
from pathlib import Path

from tower_app.features.web.core import safe_save
from tower_app.features.sessions import claude_models
from tower_app.features.sessions import ai

SCOPES = ("personal", "work")
ROLES = ("lead", "worker")
FIELDS = ("kind", "model", "effort")
MAX_LEN = 150  # UTF-8 字节数：页面单字段 POST 体积 = 66 字节固定开销 + value，要压在 mirror_req._json(256)（按 Content-Length 字节判）之内
DS_MODEL = "wb-local/auto/deepseek-v4.1-flash"
LEGACY = {  # 旧简写 -> (kind, model, effort)；kind 用 herdr 的真名，旧值 "ds" 实际是 pi
    "codex": ("codex", "gpt-6.1-sol", "medium"),
    "ds": ("pi", DS_MODEL, ""),
    "claude": ("claude", "opus", "medium"),
    "fable": ("claude", "fable", "medium"),
}
HERDR_KINDS = ("pi", "claude", "codex", "cursor", "devin", "agy", "cline", "omp", "mastracode", "opencode",
               "copilot", "kimi", "kiro", "droid", "amp", "grok", "hermes", "kilo", "qodercli", "qwen", "maki", "muse")
DEFAULT = {
    "personal": {"lead": dict(zip(FIELDS, LEGACY["codex"])), "worker": dict(zip(FIELDS, LEGACY["ds"]))},
    "work": {"lead": dict(zip(FIELDS, LEGACY["claude"])), "worker": dict(zip(FIELDS, LEGACY["codex"]))},
}
LABELS = {"personal": "个人分类", "work": "工作分类", "lead": "组长", "worker": "执行者"}


def path():
    """TOWER_DISPATCH_ROLES → TOWER_REPO → 脚本所在仓库根（worktree 里跑也落到主仓库）。"""
    if os.environ.get("TOWER_DISPATCH_ROLES"):
        return Path(os.environ["TOWER_DISPATCH_ROLES"])
    repo = os.environ.get("TOWER_REPO") or str(Path(__file__).resolve().parents[3]).split("/.claude/worktrees/")[0]
    return Path(repo) / ".local" / "dispatch-roles.json"


def _role(data, scope, role):
    d = data.get(scope) if isinstance(data.get(scope), dict) else {}
    d = d.get(role) if isinstance(d.get(role), dict) else {}
    base = DEFAULT[scope][role]
    return {f: d[f] if isinstance(d.get(f), str) and (d[f] or f != "kind") else base[f] for f in FIELDS}


def _read():
    """读不到、读坏了回落默认，不抛。旧扁平 {"lead":..,"worker":..} 只在内存里并入 personal，不写盘。"""
    try:
        data = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    if not (set(data) & set(SCOPES)) and set(data) & set(ROLES):
        data = {"personal": {r: dict(zip(FIELDS, LEGACY[data[r]])) for r in ROLES
                             if isinstance(data.get(r), str) and data[r] in LEGACY}}
    return {s: {r: _role(data, s, r) for r in ROLES} for s in SCOPES}


def load(scope="personal"):
    return _read()[scope]


def _expand(value):
    """旧简写 str -> 字段 dict；dict 原样；其余抛 ValueError。未知简写当 kind。"""
    if isinstance(value, str):
        return dict(zip(FIELDS, LEGACY[value])) if value in LEGACY else {"kind": value}
    if isinstance(value, dict):
        return value
    raise ValueError("角色要给 dict 或简写")


def _check(field, value):
    if field not in FIELDS:
        raise ValueError(f"字段只能是 {' / '.join(FIELDS)}")
    if not isinstance(value, str) or len(value.encode("utf-8", "replace")) > MAX_LEN or re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError(f"{field} 要是 ≤{MAX_LEN} 字节（UTF-8）、不含控制字符和换行的文本")
    if field == "kind" and not value:
        raise ValueError("kind 不能为空")
    return value


def _write(allroles):
    safe_save.write(path(), json.dumps(allroles, ensure_ascii=False))


def save(scope, lead=None, worker=None, *, require_solo=False):
    """给传进来的角色改字段（dict 只改给出的字段，str 是旧简写）；非法抛 ValueError，全部通过才写盘。"""
    if scope not in SCOPES:
        raise ValueError(f"scope 只能是 {' / '.join(SCOPES)}")
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.with_name(target.name + '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        allroles = _read()
        roles = allroles[scope]
        if require_solo and roles['lead'] != roles['worker']:
            raise ValueError('分工已变化，请刷新页面后重试')
        for role, value in (("lead", lead), ("worker", worker)):
            if value is not None:
                roles[role].update({field: _check(field, item) for field, item in _expand(value).items()})
        _write(allroles)
        return roles


def save_field(scope, role, field, value):
    """页面用：一次只改一格。"""
    if role not in ROLES:
        raise ValueError(f"role 只能是 {' / '.join(ROLES)}")
    return save(scope, **{role: {field: value}})


def _args(kind, model, effort):
    if kind in ("agy", "codex", "claude"):
        args = ai.need(kind, "model_args", model, effort)
        return " -- " + shlex.join(args) if args else ""
    parts = [("--model", model), ("--thinking" if kind == "pi" else "--effort", effort)]
    flat = [x for flag, v in parts if v for x in (flag, v)]
    return " -- " + " ".join(shlex.quote(x) for x in flat) if flat else ""


def describe(roles):
    lines = []
    for role in ROLES:
        kind, model, effort = (roles[role][f] for f in FIELDS)
        try:
            args, why = _args(kind, model, effort), ""
        except RuntimeError as error:  # 接入插件没开：别的角色照样要列出来
            args, why = "", f"　⚠ {error}，起会失败"
        line = (f"{LABELS[role]}：{kind}（模型 {model or '默认'}，档位 {effort or '默认'}）"
                f"　起法 herdr agent start --kind {shlex.quote(kind)}{args}　台账 --runtime {shlex.quote(kind)}{why}")
        if kind not in HERDR_KINDS:
            line += "　⚠ herdr 不支持该 kind，起会失败"
        lines.append(line)
    if roles["lead"] == roles["worker"]:
        lines.append("组长和执行者同一种：组长自己干活，不另起执行者 pane。")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="派活分工")
    ap.add_argument("--hub", choices=SCOPES)
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("set")
    s.add_argument("--hub", dest="set_hub", choices=SCOPES)
    for role in ROLES:
        s.add_argument(f"--{role}", help="旧简写 codex/ds/claude/fable，未知值当 kind")
        for f in FIELDS:
            s.add_argument(f"--{role}-{f}")
    args = ap.parse_args(argv)
    hub = getattr(args, "set_hub", None) or args.hub
    if args.cmd == "set":
        changes = {}
        for role in ROLES:
            d = _expand(getattr(args, role)) if getattr(args, role) is not None else {}
            d = dict(d, **{f: getattr(args, f"{role}_{f}") for f in FIELDS if getattr(args, f"{role}_{f}") is not None})
            changes[role] = d or None
        try:
            save(hub or "personal", **changes)
        except ValueError as e:
            print(f"没保存：{e}", file=sys.stderr)
            return 2
    allroles = _read()
    for scope in ((hub,) if hub else SCOPES):
        print(f"【{LABELS[scope]}】\n{describe(allroles[scope])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
