"""mirror_docs_pins.py — 讲解页总入口「我指定的文件」白名单配置、CLI 登记/取消与安全定位。
配置存 .local/pinned-docs.json（权限 600，TOWER_PINNED_DOCS_FILE 可覆盖）；
前端只认 12 位 hex id（/f/pinned/<id>），绝不接受前端传任意路径。"""
import argparse
import fcntl
import hashlib
import html
import json
import os
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from tower_app.features.web.core import safe_save
from tower_app.features.web.core.ui_theme import TOKENS

ID_RE = re.compile(r"^[0-9a-f]{12}$")
BODY_MAX = 1024
ALLOWED_EXTS = {".md", ".html", ".htm", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".pdf"}


def _main_repo():
    return Path(str(Path(__file__).resolve().parents[2]).split("/.claude/worktrees/")[0])


def config_path():
    env = os.environ.get("TOWER_PINNED_DOCS_FILE")
    return Path(env) if env else _main_repo() / ".local" / "pinned-docs.json"


def _lock_path(cfg):
    return Path(str(cfg) + ".lock")


@contextmanager
def _locked(cfg):
    cfg.parent.mkdir(parents=True, exist_ok=True)
    with open(_lock_path(cfg), "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def _normalize_path(raw):
    if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
        raise ValueError("路径必须是非空字符串")
    p = os.path.expanduser(raw.strip())
    if not os.path.isabs(p):
        raise ValueError("路径必须是绝对路径")
    abs_p = os.path.abspath(p)
    ext = os.path.splitext(abs_p)[1].lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError(f"不支持的文件类型: {ext or '无后缀'}")
    return abs_p


def _make_id(abs_path):
    return hashlib.sha256(abs_path.encode("utf-8")).hexdigest()[:12]


def _default_title(abs_path):
    return os.path.splitext(os.path.basename(abs_path))[0] or os.path.basename(abs_path)


def _read_items(cfg):
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw = data.get("items") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return []
    out, seen = [], set()
    for it in raw:
        if not isinstance(it, dict):
            continue
        iid, path = it.get("id"), it.get("path")
        if not (isinstance(iid, str) and ID_RE.fullmatch(iid) and isinstance(path, str) and os.path.isabs(path) and "\0" not in path):
            continue
        if iid in seen:
            continue
        seen.add(iid)
        title = it.get("title") if isinstance(it.get("title"), str) and it.get("title").strip() else _default_title(path)
        added = it.get("added_at")
        out.append({
            "id": iid,
            "path": path,
            "title": title.strip()[:120],
            "added_at": float(added) if isinstance(added, (int, float)) else 0.0,
        })
    return out


def _write_items(cfg, items):
    safe_save.write(cfg, json.dumps({"items": items}, ensure_ascii=False, indent=2) + "\n", mode=0o600, sync=True)


def load():
    return _read_items(config_path())


def add(path, title=""):
    abs_p = _normalize_path(path)
    iid = _make_id(abs_p)
    ttl = (title or "").strip()[:120] or _default_title(abs_p)
    cfg = config_path()
    with _locked(cfg):
        items = _read_items(cfg)
        for it in items:
            if it["id"] == iid or it["path"] == abs_p:
                it["path"] = abs_p
                if (title or "").strip():
                    it["title"] = ttl
                _write_items(cfg, items)
                return dict(it)
        entry = {"id": iid, "path": abs_p, "title": ttl, "added_at": round(time.time(), 3)}
        items.append(entry)
        _write_items(cfg, items)
        return dict(entry)


def remove(target):
    if not isinstance(target, str) or not target.strip() or "\0" in target:
        return False
    t = target.strip()
    abs_t = os.path.abspath(os.path.expanduser(t)) if t.startswith(("/", "~")) else None
    cfg = config_path()
    with _locked(cfg):
        items = _read_items(cfg)
        kept = [it for it in items if it["id"] != t and (abs_t is None or it["path"] != abs_t)]
        if len(kept) == len(items):
            return False
        _write_items(cfg, kept)
        return True


def get_entry(item_id):
    if not isinstance(item_id, str) or not ID_RE.fullmatch(item_id):
        return None
    return next((it for it in load() if it["id"] == item_id), None)


def locate(item_id):
    """白名单 id -> 真实可读文件路径；未登记、非合法 id、文件不存在或后缀不合法均返回 None。"""
    entry = get_entry(item_id)
    if entry is None:
        return None
    real = os.path.realpath(entry["path"])
    if not os.path.isfile(real):
        return None
    ext = os.path.splitext(real)[1].lower()
    return real if ext in ALLOWED_EXTS else None


def view_items():
    """给 /docs 前端用的指定文件列表：只含元数据，绝不读取/摘取文件内容。"""
    out = []
    for it in load():
        p = it["path"]
        try:
            st = os.stat(p)
            exists = os.path.isfile(os.path.realpath(p))
            mt = st.st_mtime if exists else 0.0
        except OSError:
            exists, mt = False, 0.0
        out.append({
            "id": it["id"],
            "key": f"pinned/{it['id']}",
            "url": f"/f/pinned/{it['id']}",
            "title": it["title"],
            "kind": "",
            "mt": mt,
            "exists": exists,
            "pinned": True,
            "old": False,
            "unread": False,
            "source": "",
            "done": False,
            "num": "",
            "desc": "",
        })
    return out


def missing_html(entry):
    """已登记但文件当前不存在时的友好提示页（bytes）。"""
    title = html.escape(entry.get("title") or "指定文件")
    return (
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{title} · 文件不存在</title>'
        f'<style>{TOKENS}body{{margin:0;padding:36px 20px;font-family:var(--sans);background:var(--bg);color:var(--fg)}}'
        '.box{max-width:520px;margin:0 auto;padding:22px 24px;border:1px solid var(--line);border-radius:14px;background:var(--card)}'
        'h1{margin:0 0 10px;font-size:18px}p{margin:0;color:var(--mute);line-height:1.6;font-size:14.5px}</style>'
        f'</head><body><div class="box"><h1>{title}</h1>'
        '<p>文件当前不存在或尚未生成。文件恢复后刷新即可查看最新内容，也可在左侧点「取消指定」移除。</p>'
        '</div></body></html>'
    ).encode("utf-8")


def post(body):
    """POST /docs/pins：目前只开放页面内取消指定 {"action": "remove", "id": "<12位hex>"}。"""
    if not isinstance(body, dict):
        return 400, json.dumps({"ok": False, "error": "body 必须是 JSON 对象"}, ensure_ascii=False)
    action = body.get("action")
    item_id = body.get("id")
    if action != "remove" or not isinstance(item_id, str) or not ID_RE.fullmatch(item_id):
        return 400, json.dumps({"ok": False, "error": "仅支持 action=remove 且提供合法 id"}, ensure_ascii=False)
    removed = remove(item_id)
    return 200, json.dumps({"ok": True, "removed": removed, "pinned": view_items()}, ensure_ascii=False)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mirror_docs_pins", description="管理讲解页「指定文件」清单")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add", help="登记一个文件到讲解页专区")
    p_add.add_argument("path", help="文件绝对路径")
    p_add.add_argument("--title", default="", help="显示标题（默认取文件名）")
    p_rm = sub.add_parser("remove", help="取消指定（按 id 或绝对路径）")
    p_rm.add_argument("target", help="条目 id 或绝对路径")
    p_ls = sub.add_parser("list", help="列出已指定文件")
    p_ls.add_argument("--json", action="store_true", dest="as_json", help="JSON 格式输出")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "add":
            entry = add(args.path, args.title)
            print(f"ok id={entry['id']} title={entry['title']}")
            return 0
        if args.cmd == "remove":
            ok = remove(args.target)
            print("ok removed" if ok else "not found")
            return 0 if ok else 1
        items = view_items()
        if args.as_json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
        elif not items:
            print("（空）")
        else:
            for it in items:
                flag = "" if it["exists"] else " [不存在]"
                print(f"{it['id']}  {it['title']}{flag}")
        return 0
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
