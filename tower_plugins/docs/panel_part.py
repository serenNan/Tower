"""讲解页插件在会话资料面板与顶栏上的专属片段：讲解页清单、顶栏方案按钮与打开目录按钮。"""
import html, json, time
from urllib.parse import quote

import tower_app.features.web.chat.mirror_materials as mat
import tower_app.features.sessions.launch.mirror_macbtn as mac
import tower_app.features.sessions.launch.mirror_ui_openwith as ow
import tower_app.features.web.core.mirror_docs as mirror_docs
import tower_app.features.web.core.mirror_icons as mirror_icons
import tower_app.features.web.home.mirror_summary as mirror_summary
from tower_plugins.docs import mirror_doclink, mirror_seen

E = html.escape
IC = mirror_icons.svg("book-open")


def _when(mt):
    a = mirror_summary.ago(mt)
    return a if a and mt > time.time() - 86400 * 2 else time.strftime("%m-%d %H:%M", time.localtime(mt))


def _tag(d):
    return f'<span class="tg">{E(d["kind"])}</span>' if d["kind"] else ""


def _source(d):
    return f'<small>{E(d["source"])}</small>' if d.get("source") else ""


def _acts(d):
    return f'<a class="mb" href="{E(d["url"])}">打开</a>' + mac.btn({"doc": d["key"]}, "Mac 上打开", "mb")


def _row(d):
    nd = '<i class="nd" title="没读"></i>' if d["unread"] else ""
    return (f'<li class="mr{" un" if d["unread"] else ""}"><a class="mt" href="{E(d["url"])}">{nd}{_tag(d)}<b>{E(d["title"])}{_source(d)}</b>'
            f'<small>{_when(d["mt"])}</small></a>{mac.btn({"doc": d["key"]}, "", "mb ic", "在 Mac 上打开")}</li>')


def _docs(ds):
    if not ds:
        return '<p class="mn">还没有讲解页</p>'
    cur = next((d for d in ds if not d["old"]), ds[0])
    rest = [d for d in ds if d is not cur and not d["old"]]
    old = [d for d in ds if d is not cur and d["old"]]
    nd = '<i class="nd" title="没读"></i>' if cur["unread"] else ""
    h = (f'<div class="mcur"><div class="mm">{nd}{_tag(cur)}<small>{_when(cur["mt"])}</small></div><b>{E(cur["title"])}{_source(cur)}</b>'
         f'<div class="ma">{_acts(cur)}</div></div>')
    h += f'<ul class="ml">{"".join(map(_row, rest))}</ul>' if rest else ""
    return h + (f'<details class="mold"><summary>旧版 {len(old)} 份</summary><ul class="ml">{"".join(map(_row, old))}</ul></details>' if old else "")


def doc_items(ds):
    """会话页讲解页条 / 左侧阅读区要的清单（最新在前）：只带 key/url/title/old/unread/mt。"""
    return [{k: d.get(k) for k in ("key", "url", "title", "old", "unread", "mt")} for d in ds]


def _bubble_docs(bubbles, existing_keys):
    """从当前会话已渲染气泡的 doclink 卡片补录讲解页，覆盖 agy/opencode/pi 或非 #编号 命名。"""
    if not bubbles:
        return []
    seen_map, keys, out = None, set(existing_keys), []
    for item in bubbles:
        chunk = item[1] if isinstance(item, (tuple, list)) and len(item) >= 2 else ""
        if not isinstance(chunk, str):
            continue
        for key in mirror_doclink.extract_keys(chunk):
            if key in keys or "/" not in key:
                continue
            col, rel = key.split("/", 1)
            real = mirror_docs.locate(col, rel)
            d = mat.info(real) if real else None
            if not d:
                continue
            if seen_map is None:
                seen_map = mirror_seen.load()
            d["unread"] = mirror_seen.unread(d["key"], d["mt"], seen_map)
            keys.add(key)
            out.append(d)
    return out


def section(pane, task, bubbles=None):
    """-> (讲解页区块 HTML, 有未读, 有讲解页, reveal_body, 讲解页清单)。"""
    ds = mat.for_pane(pane["name"], task, cwd=pane.get("cwd"), pane=pane)
    extra = _bubble_docs(bubbles, {d["key"] for d in ds})
    if extra:
        ds = sorted(ds + extra, key=lambda d: -d["mt"])
    return (
        f'<h4>这条线的讲解页</h4>{_docs(ds)}',
        any(d["unread"] for d in ds),
        bool(ds),
        json.dumps({"reveal": ds[0]["key"]}, ensure_ascii=False) if ds else "",
        doc_items(ds),
    )


def buttons(pane_id, dot, has, body=None, docs=None):
    """顶栏讲解页入口：「方案」直达阅读视图 + 「打开讲解页目录」遥控按钮。"""
    attr = f' data-docs="{E(json.dumps(docs, ensure_ascii=False))}"' if docs is not None else ""
    docbtn = (f'<a class="pill ico" id="docbtn"{attr} href="{E(mat.reader_url(pane_id, "/s/" + quote(pane_id, safe="")))}" '
              f'title="方案 · 讲解页" aria-label="方案 · 讲解页"{"" if has else " hidden"}>{IC}'
              f'<i class="rdot" id="docdot"{"" if dot else " hidden"}></i></a>')
    docdir = ow.button(body, hidden=not has) if body is not None else ""
    return docbtn + docdir
