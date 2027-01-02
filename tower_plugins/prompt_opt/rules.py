"""rules.py — 自动加载三层润色规则文档（内置通用规则 + 本地私有分类/项目专属文档），并带上本机公司台账里的公司名。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILTIN_DEFAULT = Path(__file__).resolve().parent / "rules" / "default.md"
COMPANY_RULES = BUILTIN_DEFAULT.with_name("companies.md")
NOT_COMPANY = ("通用", "待定")
MAX_COMPANIES = 80
MAX_COMPANY_CHARS = 20

MAX_DOC_CHARS = 2400
MAX_RULES_CHARS = 6000


def local_dir():
    """本地私有润色文档目录（不进公开仓库）：支持 TOWER_PROMPT_OPT_DIR 覆盖。"""
    raw = os.getenv("TOWER_PROMPT_OPT_DIR", "").strip()
    if raw:
        return Path(raw).expanduser()
    base = Path(str(ROOT).split("/.local/worktrees/")[0].split("/.claude/worktrees/")[0])
    return base / ".local" / "prompt-opt"


def _read_md(path, limit=MAX_DOC_CHARS):
    try:
        if not path.is_file():
            return ""
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def company_names():
    """本机公司台账（润色文档目录旁的 companies.md，一行一家、竖线分栏）第一栏的公司名；每次现读，新增公司自动跟上。"""
    try:
        lines = (local_dir().parent / "companies.md").read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return []
    names = []
    for line in lines:
        name, bar, _rest = line.replace("｜", "|").partition("|")
        name = name.strip()
        if bar and name and name[0] != "#" and name not in NOT_COMPANY and len(name) <= MAX_COMPANY_CHARS and name not in names:
            names.append(name)
    return names[:MAX_COMPANIES]


def _safe_slug(name):
    s = str(name or "").strip()
    if not s or "/" in s or "\\" in s or "\x00" in s or s in (".", ".."):
        return ""
    return s


def _match_category(meta):
    raw = f"{meta.get('cat') or ''} {meta.get('hub') or ''}".lower()
    if "work" in raw or "工作" in raw:
        return "work", "工作分类规则"
    if "personal" in raw or "个人" in raw:
        return "personal", "个人分类规则"
    return "", ""


def _find_project_docs(proj_dir, candidates):
    """在 projects/ 目录下按目录名/项目名精确（忽略大小写）匹配专属规则，严防路径穿越。"""
    if not proj_dir.is_dir():
        return []
    wanted = []
    seen = set()
    for raw in candidates:
        slug = _safe_slug(raw)
        key = slug.lower()
        if slug and key not in seen:
            seen.add(key)
            wanted.append((key, slug))
    if not wanted:
        return []
    by_lower = {}
    try:
        for entry in sorted(proj_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_file() and entry.suffix.lower() == ".md":
                by_lower[entry.stem.lower()] = entry
    except OSError:
        return []
    found = []
    used = set()
    for key, _slug in wanted:
        path = by_lower.get(key)
        if path and path not in used:
            used.add(path)
            found.append(path)
    return found


def load(meta=None):
    """拼装通用规则 + 本地个人通用 + 分类文档 + 项目专属文档 -> (rules_text, sources)。"""
    meta = meta if isinstance(meta, dict) else {}
    parts, sources = [], []
    total = 0

    def add(label, header, text):
        nonlocal total
        if not text:
            return
        chunk = f"{header}\n{text}" if header else text
        remain = MAX_RULES_CHARS - total
        if remain <= 80:
            return
        if len(chunk) > remain:
            chunk = chunk[:remain].rstrip() + "…"
        parts.append(chunk)
        sources.append(label)
        total += len(chunk) + 2

    add("通用规则", "", _read_md(BUILTIN_DEFAULT, MAX_DOC_CHARS))
    ldir = local_dir()
    add("个人通用规则", "## 个人补充规则", _read_md(ldir / "global.md", 1600))

    names = company_names()
    if names:
        add("对接公司名单", "## 对接公司名单", _read_md(COMPANY_RULES).replace("{names}", "、".join(names)))

    cat_file, cat_label = _match_category(meta)
    if cat_file:
        add(cat_label, f"## {cat_label}", _read_md(ldir / f"{cat_file}.md", 1800))

    cands = [meta.get("repo_name"), meta.get("company"), meta.get("line_root"), meta.get("group")]
    for pdoc in _find_project_docs(ldir / "projects", cands):
        add(f"项目规则({pdoc.stem})", f"## 项目专属规则：{pdoc.stem}", _read_md(pdoc, 2000))

    return "\n\n".join(parts), sources
