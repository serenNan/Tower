"""mirror_docs_view.py — 讲解页目录（/docs）的数据和页面外壳：第一层「等你看的方案」大卡、其他在跑会话、常驻会话、历史、资料柜；
点会话直接进阅读视图（页面里用 iframe 嵌 /f/...?embed=1）。数据整包 JSON 嵌进页面，/docs/m 回同样的 JSON（回到页面时前端刷新一次，
不长轮询：讲解页很少变，读过状态也只在点开时变，长轮询换 DOM 会让正在读的 iframe 抖动重载）。样式和脚本见 mirror_docs_ui。
一条线的讲解页找法见 mirror_materials；会话分档沿用 mirror_priority（tier<=1 且有讲解页的非常驻线进「等你看的方案」）。"""
import datetime, html, json, os, re, time, traceback

import tower_app.features.web.chat.mirror_awaiting as awaiting
import tower_app.features.web.home.mirror_tiers as tiers
import tower_app.features.web.core.mirror_docs as docs
import tower_plugins.docs.mirror_doc_authors as authors
import tower_plugins.docs.mirror_docs_pins as docs_pins
import tower_app.features.web.home.mirror_docs_index as dix
import tower_plugins.docs.mirror_docs_ui as ui
import tower_app.features.sessions.launch.mirror_macbtn as mirror_macbtn
import tower_app.features.web.chat.mirror_materials as mat
from tower_app.features.web.core import mirror_plugins as plugins
import tower_app.features.web.core.mirror_nav as mirror_nav
import tower_app.features.web.home.mirror_priority as prio
import tower_app.features.web.core.mirror_settings as mirror_settings
import tower_plugins.docs.mirror_seen as seen
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.home.mirror_summary as mirror_summary
from tower_app.features.web.core.mirror_mask import display
from tower_app.features.web.core.mirror_transcript import transcript_path

CAB = ("daily", "kehu","lingdao", "companies")
ARCH = "归档"
_desc_cache = {}
_LOGGED = {"at": 0.0}


def _log_fail(e):
    """扫描失败写 docs-recent.log（时间、异常、堆栈前几行），失败不缓存会每次重试，所以 60 秒最多记一条。"""
    if time.monotonic() - _LOGGED["at"] < 60:
        return
    _LOGGED["at"] = time.monotonic()
    try:
        import tower_app.features.web.core.log_rotate as log_rotate
        path = log_rotate.log_dir() / "docs-recent.log"
        log_rotate.rotate(path, 256 * 1024)
        tb = "".join(traceback.format_exception(e)[-3:]).strip().replace("\n", " | ")
        with path.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} step=scan error={type(e).__name__} 返回空列表 tb={tb[:400]}\n")
    except OSError:
        pass
DAYS_CAP = 400


def desc(col, rel):
    """讲解页的一句话说明：<meta name=description>，没有就取第一个 <h1>；读前 40KB，按 (路径, mtime) 缓存，过 mask。"""
    real = docs.locate(col, rel)
    if not real:
        return ""
    key = (real, os.path.getmtime(real))
    if key not in _desc_cache:
        try:
            with open(real, encoding="utf-8", errors="replace") as f:
                s = f.read(40000)
        except OSError:
            return ""
        if real.lower().endswith(".md"):  # md：首个非标题、非注释的正文行
            m = re.search(r"^(?!\s*(?:#|<|>|\||```|-{3,}|!\[))\s*(\S.*)$", s, re.M)
        else:
            m = re.search(r'<meta[^>]+name=["\']description["\'][^>]*content=["\']([^"\']*)', s, re.I) or re.search(r"<h1[^>]*>(.*?)</h1>", s, re.I | re.S)
        _desc_cache[key] = display(" ".join(re.sub(r"<[^>]+>", "", html.unescape(m.group(1))).split()))[:90] if m else ""
    return _desc_cache[key]


def _slim(d, with_desc=False):
    out = {k: d[k] for k in ("key", "url", "title", "kind", "mt", "old", "unread")}
    out["source"] = d.get("source", "")
    out["done"] = bool(d.get("done"))
    m = re.match(r"#([0-9]+|[A-Z]+) ", os.path.basename(d["rel"]))
    out["num"] = m.group(1) if m else ""
    out["desc"] = desc(d["col"], d["rel"]) if with_desc else ""
    return out


def _mark_replaced(ds):
    """只认文件名里的「（旧版）」：新版标题 == 旧版标题去掉「（旧版）」时，新版记「替代了」它。"""
    olds = {(d.get("source", ""), re.sub(r"\s*（旧版）\s*", "", d["title"]).strip()): d["title"] for d in ds if d["old"]}
    for d in ds:
        d["rep"] = "" if d["old"] else olds.get((d.get("source", ""), d["title"].strip()), "")
    return ds


def _line(it, task, files, seen_map):
    all_ds = _mark_replaced([_slim(d, i == 0) for i, d in enumerate(mat.for_pane(it["name"], task, files, seen_map, cwd=it.get("cwd"), pane=it))])
    ds = [d for d in all_ds if not d["done"]]
    fin = [d for d in all_ds if d["done"]]
    num = re.match(r"#([0-9]+|[A-Z]+) ", it["name"])
    return dict(id=it["id"], name=it["name"], num=num.group(1) if num else "", co=it["company"], kind=tiers.kind(it), tier=it["tier"],
                wait=prio.fmt_age(it["wait"]), late=(it["wait"] or 0) >= prio.LATE, resident=it["resident"], ask=it["mine"][0]["obj"] if it["mine"] else "", aw=it["aw"] if it["mine"] or awaiting.split(it["aw"]) else "",
                docs=ds, done=fin, folder=bool(it["company"] and plugins.ask("company.folder", it["company"], safe=True)))


def _cab(seen_map, cols=CAB):
    out, roots = [], docs.roots()
    for col in (c for c in cols if c in roots):
        fs = docs.safe_scan(col, roots[col])
        ds = [] if fs is None else sorted((d for d in (mat.info(os.path.join(roots[col], rel)) for rel, _ in fs) if d), key=lambda d: -d["mt"])
        for d in ds:
            d["unread"] = seen.unread(d["key"], d["mt"], seen_map)
        out.append(dict(col=col, name=docs.NAMES.get(col, col), n=len(ds), bad=fs is None, files=[_slim(d) for d in ds]))
    return out


def _hist(files, claimed, seen_map):
    ds = [d for d in (mat.file_info(p, files) for p in files) if d and d["key"] not in claimed]
    for d in ds:
        d["unread"] = seen.unread(d["key"], d["mt"], seen_map)
    ds = sorted(ds, key=lambda d: -d["mt"])[:400]
    out = {"closed": [], "plain": []}
    for d in ds:
        out["closed" if re.match(r"#(?:[0-9]+|[A-Z]+) ", os.path.basename(d["rel"])) else "plain"].append(_slim(d))
    return out


def _arch(seen_map):
    """tower / dock 栏目根下「归档/」里的 html（已完成的方案，挪进去就不在列表上方显示），新的在前。"""
    out = []
    for col in mat.FLAT:
        root = docs.roots().get(col)
        d = os.path.join(root, ARCH) if root else ""
        if d and os.path.isdir(d):
            out += [x for x in (mat.info(os.path.join(d, rel)) for rel, _ in docs._scan(d, False)) if x]
    for x in out:
        x["unread"] = seen.unread(x["key"], x["mt"], seen_map)
    return [_slim(x) for x in sorted(out, key=lambda x: -x["mt"])]


def _order(s):
    """编号会话按编号从大到小（新线在前），无编号的常驻/个人排最后，同组按名字。"""
    n = s["num"]
    if n and n.isdigit():
        return (0, -int(n), s["name"])
    if n:
        return (0, 0, s["name"])
    return (1, 0, s["name"])


_REC, REC_TTL = {}, 60  # 讲解页全量条目缓存：{key: (monotonic, 条目列表)}，key 含栏目根和本地日期（跨日自动失效）


def _all_docs(now, files=None):
    """全量讲解页条目（扫描 + 取元数据）缓存 REC_TTL 秒；失败/空不缓存，返回 None。返回的是缓存本体，调用方别就地改。"""
    key = (tuple(sorted((c, str(r)) for c, r in docs.roots().items())), datetime.date.fromtimestamp(now))
    hit = _REC.get(key)
    if hit and 0 <= time.monotonic() - hit[0] < REC_TTL:
        return hit[1]
    try:
        files = files if files is not None else mat.flat_files()
        ds = [d for d in (mat.file_info(p, files) for p in files) if d]
    except Exception as e:  # noqa: BLE001 — 讲解页入口不能因扫描失败整页挂
        _log_fail(e)
        return None
    if not ds:
        return None
    ds.sort(key=lambda d: -d["mt"])
    _REC.clear()
    _REC[key] = (time.monotonic(), ds)
    return ds


def _recent(seen_map, now, files=None):
    """首页「今天」+「往期」：全量讲解页按 mt 的本地日期切开。今天 0 点后的进 today（mt 降序），其余按日分组进 days
    （日期降序、组内 mt 降序，总量 DAYS_CAP）。扫描失败时两者都空，首页照常出指定文件和日报。
    条目列表走 _all_docs 缓存，这里只在拷贝上算 unread 并切分。files：调用方已扫好的目录，缓存失效时直接用，不再扫一遍。"""
    cached = _all_docs(now, files)
    if cached is None:
        return [], []
    ds = [dict(d) for d in cached]
    for d in ds:
        d["unread"] = seen.unread(d["key"], d["mt"], seen_map)
    t0 = datetime.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    today = [_slim(d) for d in ds if d["mt"] >= t0]
    days = []
    for d in ds[len(today):][:DAYS_CAP]:
        day = datetime.datetime.fromtimestamp(d["mt"]).strftime("%Y-%m-%d")
        if not days or days[-1]["day"] != day:
            days.append(dict(day=day, docs=[]))
        days[-1]["docs"].append(_slim(d))
    return today, days


def zone_data():
    """讲解页总入口（/docs、/docs/m）专用：指定文件 + 日报 + 今天新增/改过的 + 按最后修改日归档的往期，不混入各会话分组。"""
    seen_map, now = seen.load(), time.time()
    today, days = _recent(seen_map, now)
    return dict(now=now, annot_cli=str(docs.main_repo() / "skills/central-hub/scripts/annot.py"), nrun=0,
                live=[], done=[], none=[], hist={"closed": [], "plain": []}, arch=[],
                cab=_cab(seen_map, cols=("daily",)), pinned=docs_pins.view_items(), today=today, days=days)


def data():
    groups = sess.sessions() or []
    authors.remember(groups)
    mirror_summary.enrich(groups, transcript_path, sess._last)
    tasks, files, seen_map = dix.by_pane(), mat.flat_files(), seen.load()
    today, days = _recent(seen_map, time.time(), files)  # 读阅读视图时整包会换成这份，首页「今天/往期」不能丢
    lines = [_line(it, tasks.get(it["id"]), files, seen_map) for it in prio.build(groups, files=files)]
    claimed = {d["key"] for s in lines for d in s["docs"] + s["done"]}
    live = sorted((s for s in lines if s["docs"]), key=_order)
    done = sorted((d for s in lines for d in s["done"]), key=lambda d: -d["mt"])
    return dict(now=time.time(), annot_cli=str(docs.main_repo() / "skills/central-hub/scripts/annot.py"), nrun=len(lines),
                live=live, done=done, none=[s["name"] for s in lines if not s["docs"] and not s["resident"]],
                hist=_hist(files, claimed, seen_map), arch=_arch(seen_map), cab=_cab(seen_map), pinned=docs_pins.view_items(), today=today, days=days)


def _direct_doc(doc, seen_map):
    """深链`?doc=<栏目>/<相对路径>` 指向清单里没有的文档（子目录里的讲解页、没标记的 .md）时，现场补一个条目；不合法/越界/不是网页或 .md 返回 None。"""
    col, sep, rel = (doc or "").partition("/")
    if not sep or col == "pinned":
        return None
    real = docs.locate(col, rel)
    if not real or not real.lower().endswith((".html", ".htm", ".md")):
        return None
    it = mat.info(real)
    if not it:
        return None
    it["unread"] = seen.unread(it["key"], it["mt"], seen_map)
    return _slim(it, with_desc=True)


def get(path, csrf, full=False, doc=""):
    """路由入口 -> (正文, Content-Type)。/docs 与 /docs/m 只出指定文件专区；/docs/r 与 /docs/m?full=1 按需给完整数据，
    ?doc= 直开的子目录讲解页只挂到 direct 上，不混进列表池。"""
    d = data() if (path == "/docs/r" or full) else zone_data()
    if doc and (path == "/docs/r" or full):
        d["direct"] = _direct_doc(doc, seen.load())
    if path == "/docs/m":
        return json.dumps(d, ensure_ascii=False), "application/json"
    js = json.dumps(d, ensure_ascii=False).replace("<", "\\u003c")
    return mirror_settings.inject(
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
        f'<title>讲解页</title><style>{ui.CSS}</style></head><body class="tn-pad" data-csrf="{html.escape(csrf)}">'
        f'<header class="bar">{mirror_nav.head("/docs")}<b class="ttl">讲解页</b></header><div id="app"></div>'
        f'<script type="application/json" id="dd">{js}</script>{ui.JS}{mirror_macbtn.JS}</body></html>'), "text/html; charset=utf-8"
