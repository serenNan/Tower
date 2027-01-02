"""mirror_open_with.py — 「打开方式」配置：后缀 → 打开方式。文件卡片、顶栏打开按钮、链接点击、设置页都读这一份。

配置文件 `<主仓库>/.local/open-with.json`（环境变量 TOWER_OPEN_WITH_FILE 可覆盖，调用时才读）：
  {"version": 1, "rules": [{"ext": ["docx", "xlsx"], "how": "app", "app": "wps"}, {"ext": ["md"], "how": "reader"}, ...]}
按顺序匹配，第一条含该后缀的生效；伪后缀 `url` = 网址，`*` = 其余。写了配置文件就以它为准（不再叠内置默认）；没有文件用 DEFAULT。
改完文件即时生效（按文件修改时间重读）。坏配置不崩：整体读不出回落 DEFAULT，单条规则坏了只丢这一条，都记一行日志。
字段说明、打开方式 id、App id 怎么查、示例见同目录 OPEN_WITH.md。设置页「打开方式」读写同一个文件（GET/POST /open-config）。"""
import json
import os
import re
import sys
from pathlib import Path

from tower_app.features.web.core import safe_save
import tower_app.features.sessions.launch.mirror_open_apps as apps
import tower_app.features.web.core.mirror_docs as docs

HOWS = (("reader", "看板阅读器"), ("browser_in", "内部浏览器"), ("browser_out", "外部浏览器"), ("app", "指定 App"),
        ("finder", "Finder 中显示"), ("system", "系统默认"))
HOW_IDS = tuple(h for h, _ in HOWS)
FILE_EXTS = ("doc", "docx", "xls", "xlsx", "csv", "ppt", "pptx", "pdf")  # 文件卡片认的后缀
DEFAULT = {"version": 1, "rules": [
    {"ext": list(FILE_EXTS), "how": "app", "app": "wps"},
    {"ext": ["md"], "how": "reader"},
    {"ext": ["html", "htm"], "how": "browser_in"},
    {"ext": ["url"], "how": "browser_in"},
    {"ext": ["*"], "how": "system"},
]}
MAX_RULES, MAX_EXTS = 60, 40
_EXT = re.compile(r"^(?:[a-z0-9]{1,10}|url|\*)$")
_cache = {"key": None, "cfg": None}


def _log(msg):
    print(f"[open-with] {msg}", file=sys.stderr)


def path():
    return Path(os.environ.get("TOWER_OPEN_WITH_FILE") or docs.main_repo() / ".local" / "open-with.json")


def ext_of(name):
    base = os.path.basename(str(name))
    return base.rsplit(".", 1)[-1].lower() if "." in base.lstrip(".") else ""


def _rule(r, strict):
    """一条规则 -> 规范化的 dict；strict 时有问题抛 ValueError，否则返回 None（调用方记日志丢弃）。"""
    def bad(msg):
        raise ValueError(msg)
    if not isinstance(r, dict) or set(r) - {"ext", "how", "app"}:
        bad("规则必须是只含 ext / how / app 的对象")
    exts = r.get("ext")
    if not isinstance(exts, list) or not exts or len(exts) > MAX_EXTS:
        bad(f"ext 要是 1~{MAX_EXTS} 个后缀的列表")
    out_ext = []
    for e in exts:
        e = e.strip().lower().lstrip(".") if isinstance(e, str) else None
        if not e or not _EXT.match(e):
            bad(f"后缀不合法：{e!r}（只许字母数字 1~10 位，或 url / *）")
        if e not in out_ext:
            out_ext.append(e)
    how = r.get("how")
    if how not in HOW_IDS:
        bad(f"how 不认识：{how!r}（可选 {', '.join(HOW_IDS)}）")
    out = {"ext": out_ext, "how": how}
    if how == "app":
        app = r.get("app")
        if not isinstance(app, str) or app not in {a[0] for a in apps.REGISTRY}:
            bad(f"how=app 要带白名单里的 app id：{app!r}")
        out["app"] = app
    elif "app" in r:
        bad("只有 how=app 才能带 app")
    return out


def normalize(raw, strict=False):
    """-> 规范化的配置 dict。strict（保存）：任何问题抛 ValueError；宽松（读取）：丢坏规则、整体坏了回落 DEFAULT，并记日志。"""
    if not isinstance(raw, dict) or not isinstance(raw.get("rules"), list):
        if strict:
            raise ValueError("配置必须是 {\"rules\": [...]}")
        _log(f"配置结构不对，回落默认：{type(raw).__name__}")
        return json.loads(json.dumps(DEFAULT))
    if len(raw["rules"]) > MAX_RULES:
        if strict:
            raise ValueError(f"规则最多 {MAX_RULES} 条")
        _log(f"规则超过 {MAX_RULES} 条，只取前面的")
    rules = []
    for i, r in enumerate(raw["rules"][:MAX_RULES]):
        try:
            rules.append(_rule(r, strict))
        except ValueError as e:
            if strict:
                raise ValueError(f"第 {i + 1} 条：{e}")
            _log(f"丢弃第 {i + 1} 条规则：{e}")
    if not rules:
        if strict:
            raise ValueError("至少要有一条规则")
        _log("没有可用规则，回落默认")
        return json.loads(json.dumps(DEFAULT))
    return {"version": 1, "rules": rules}


def load():
    p = path()
    try:
        st = p.stat()
    except OSError:
        return json.loads(json.dumps(DEFAULT))  # 没有配置文件：正常情况，不记日志
    key = (str(p), st.st_mtime_ns, st.st_size)
    if _cache["key"] != key:
        try:
            cfg = normalize(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            _log(f"读配置失败 {p}：{e}，回落默认")
            cfg = json.loads(json.dumps(DEFAULT))
        _cache.update(key=key, cfg=cfg)
    return _cache["cfg"]


def save(raw):
    """严格校验后原子写入，返回规范化配置；不合法抛 ValueError（文件不动）。"""
    cfg = normalize(raw, strict=True)
    p = path()
    safe_save.write(p, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    _cache["key"] = None
    _log(f"已保存 {p}：{len(cfg['rules'])} 条规则")
    return cfg


def rule_for(ext):
    """后缀（或 url）-> {"how": ..., "app"?: ...}；配置里没有就走 * 规则，再没有 system。"""
    ext = (ext or "").lower().lstrip(".")
    rules = load()["rules"]
    for key in (ext, "*"):
        for r in rules:
            if key and key in r["ext"]:
                return {k: r[k] for k in ("how", "app") if k in r}
    return {"how": "system"}


def public():
    """给前端（设置页、各打开入口）：配置 + 打开方式清单 + 本机已装 App。"""
    return {"config": load(), "hows": [{"id": h, "label": n} for h, n in HOWS], "apps": apps.public(), "file_exts": list(FILE_EXTS), "default": DEFAULT}


def post(body):
    """POST /open-config 的处理：-> (状态码, 正文)。整份配置覆盖保存；不合法 400 + 原因（文件不动）。"""
    try:
        return 200, json.dumps(save(body), ensure_ascii=False)
    except ValueError as e:
        _log(f"保存被拒：{e}")
        return 400, str(e)
