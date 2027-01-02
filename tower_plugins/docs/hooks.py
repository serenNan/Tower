"""讲解页插件给核心提供的口子（对应 plugin.json 的 provides）。"""
import os
import time
from urllib.parse import quote

from tower_app.features.web.core import mirror_docs as docs, mirror_mdpage as mdpage
from tower_app.features.web.core.mirror_csp import CSP_BOARD, CSP_EMBED, TEXT
from tower_plugins.docs import (
    mirror_doc_authors as authors,
    mirror_doclink as doclink,
    mirror_docs_pins as docs_pins,
    mirror_live as live,
    mirror_seen as seen,
    mirror_ui_docpane as docpane,
    panel_part,
)

DOCLINK_CSS = (
    ".doclink{display:inline-flex;align-items:center;gap:7px;min-height:34px;margin:5px 0;padding:0 12px;"
    "border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--fg);text-decoration:none;"
    "font-size:13.5px;font-weight:600;max-width:100%;box-sizing:border-box;vertical-align:middle}"
    ".doclink:hover{background:var(--sunk)}"
    ".doclink svg{flex:none;width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linejoin:round}"
    ".doclink span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}"
)


def chat_css():
    return DOCLINK_CSS + docpane.DP_CSS


def chat_js():
    return docpane.DP_JS


def panel_section(pane, line, bubbles=None):
    return panel_part.section(pane, line, bubbles=bubbles)


def panel_buttons(pane_id, dot, has, body=None, items=None):
    return panel_part.buttons(pane_id, dot, has, body, items)


def doclink_cards(rendered, frm="/"):
    return doclink.cards(rendered, frm)


def locate_pinned(item_id):
    return docs_pins.locate(item_id)


def file_enhance(handler, col, rel, real, data, ctype, embed, chat_url_fn):
    """/f/<col>/<rel> 讲解页增强：标已读、注入 live/批注脚本。返回 (data, ctype, csp) 或 None。"""
    if ctype.startswith("text/html"):
        if handler.command == "GET":
            seen.mark(f"{col}/{rel}")
        injected = live.inject(data, None if embed else chat_url_fn(real), embed)
        return injected, ctype, (CSP_EMBED if embed else CSP_BOARD)
    if os.path.splitext(real)[1].lower() == ".md":
        if handler.command == "GET":
            seen.mark(f"{col}/{rel}")
        return data, ctype, None
    return None


def pinned_file(handler, item_id, embed):
    """/f/pinned/<id>：指定文件实时阅读。返回 True 表示已由插件处理并回包。"""
    no_store = [("Cache-Control", "no-store")]
    entry = docs_pins.get_entry(item_id)
    if entry is None:
        handler.reply(404, "not found", TEXT, extra=no_store)
        return True
    real = docs_pins.locate(item_id)
    if real is None:
        handler.reply(200, live.inject(docs_pins.missing_html(entry), None, embed), docs.TYPES[".html"],
                      extra=no_store, csp=CSP_EMBED if embed else CSP_BOARD)
        return True
    try:
        with open(real, "rb") as f:
            data = f.read()
    except OSError:
        handler.reply(200, live.inject(docs_pins.missing_html(entry), None, embed), docs.TYPES[".html"],
                      extra=no_store, csp=CSP_EMBED if embed else CSP_BOARD)
        return True
    ext = os.path.splitext(real)[1].lower()
    ctype = docs.TYPES[ext]
    if ext == ".md":
        data, ctype = mdpage.render(data), docs.TYPES[".html"]
    if ctype.startswith("text/html"):
        handler.reply(200, live.inject(data, None, embed), ctype, extra=no_store, csp=CSP_EMBED if embed else CSP_BOARD)
        return True
    handler.reply(200, data, ctype, extra=no_store)
    return True


def author_paths(pane):
    return authors.paths(pane)


def author_pane_for(pane_id, refresh=True):
    return authors.pane_for(pane_id, refresh=refresh)


def seen_load():
    return seen.load()


def seen_unread(key, mt, seen_map):
    return seen.unread(key, mt, seen_map)


def reader_url(key):
    return "/docs/r?doc=" + quote(key, safe="")


def warm_caches():
    return (
        ("tower_plugins.docs.mirror_doc_authors", "_CACHE"),
        ("tower_plugins.docs.mirror_doc_authors", "_INDEX"),
    )


def warm_wait(timeout):
    end = time.monotonic() + timeout
    while authors._PENDING and time.monotonic() < end:
        time.sleep(0.05)
