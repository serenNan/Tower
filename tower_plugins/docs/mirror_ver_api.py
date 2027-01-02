"""mirror_ver_api.py — GET /docs/ver：讲解页改动对比的取数口。
?doc=<栏目/相对路径>          把现在的内容存成最新一版并回 {"list":[{n,at,mt,seen}]}
?doc=…&seen=<编号>           用户真看到这版了
?doc=…&n=<编号>              那一版的网页原文，给页面脚本拿去比（不带任何注入）
?doc=…&n=<编号>&view=1       那一版的整页，直接看；embed=1 时按阅读器内嵌处理
分享出去的页面走 /share/，碰不到这个口子，旧版不会漏给外人。"""
import html, json, os, re
from urllib.parse import parse_qs, quote, urlsplit

import tower_app.features.web.core.mirror_docs as docs
import tower_app.features.web.core.mirror_mdpage as mdpage
import tower_app.features.web.home.stage_bar as stage_bar
from tower_app.features.web.core.mirror_csp import CSP_BOARD, CSP_EMBED, TEXT
from tower_plugins.docs import mirror_live as live, mirror_ver_js as js, mirror_ver_store as store

JSON, HTML = "application/json", docs.TYPES[".html"]


def _page(col, real, data):
    """和 /f/ 出同样的网页：只有讲解页和指定文件放行内嵌网页代码，其余 md 转义。"""
    return mdpage.render(data, allow_html=col == "pinned" or stage_bar.is_page(real)) if real.lower().endswith(".md") else data


def _view(key, data, n, mt, embed):
    """旧版整页：相对图片按原地址找；顶上一条「正在看旧版 · 回到最新版」。"""
    s = data.decode("utf-8", "replace")
    col, rel = key.split("/", 1)
    base = f'<base href="/f/{quote(col)}/{quote(os.path.dirname(rel) + "/" if os.path.dirname(rel) else "")}">'
    m = re.search(r"<head(?:\s[^>]*)?>", s, re.I) or re.search(r"<!doctype[^>]*>", s, re.I)
    i = m.end() if m else 0  # 插在文档声明前面会变成怪异模式
    s = s[:i] + base + s[i:]
    if embed:
        s = live.embed_head(s)
    back = f"/f/{quote(key)}" + ("?embed=1" if embed else "")
    add = js.CSS + f'<div id="dv-old" hidden data-n="{n}" data-mt="{mt}" data-back="{html.escape(back)}"></div>' + js.OLD_JS
    i = s.lower().rfind("</body>")
    return (s[:i] + add + s[i:] if i >= 0 else s + add).encode()


def get(path_qs):
    """-> (code, body, ctype, csp)"""
    q = {k: v[0] for k, v in parse_qs(urlsplit(path_qs).query, keep_blank_values=True).items()}
    key, n = q.get("doc", ""), q.get("n")
    real = docs.locate(*key.split("/", 1)) if "/" in key and len(key) <= 400 else None
    if real is None or os.path.splitext(real)[1].lower() not in (".md", ".html", ".htm"):
        return 404, "not found", TEXT, CSP_BOARD
    num = lambda v: int(v) if v and v.isascii() and v.isdigit() and len(v) < 9 else None
    if "seen" in q:
        if num(q["seen"]) is None:
            return 404, "not found", TEXT, CSP_BOARD
        store.see(real, num(q["seen"]))
        return 200, "{}", JSON, CSP_BOARD
    if n is None:
        return 200, json.dumps({"list": store.record(real)}), JSON, CSP_BOARD
    data = store.read(real, num(n)) if num(n) is not None else None
    if data is None:
        return 404, "这一版没有存着", TEXT, CSP_BOARD
    page = _page(key.split("/", 1)[0], real, data)
    if "view" not in q:
        return 200, page, TEXT, CSP_BOARD
    mt = next(x["mt"] for x in store.listing(real) if x["n"] == int(n))
    return 200, _view(key, page, int(n), mt, "embed" in q), HTML, CSP_EMBED if "embed" in q else CSP_BOARD
