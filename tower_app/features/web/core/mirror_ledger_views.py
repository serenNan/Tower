"""台账视图链接：同源路径、保留其他 query，不引入客户端轮询。"""
import html
from urllib.parse import parse_qsl, urlencode, urlsplit

from tower_app.features.web.core import mirror_plugins

VIEWS = (("active", "进行中"), ("parked", "已停放"), ("closed", "已关闭"))
CSS = """.lg-wrap{max-width:940px;margin:0 auto;padding:12px 16px calc(32px + env(safe-area-inset-bottom));box-sizing:border-box}
.lg-views{display:flex;gap:6px;margin:8px 0 12px;flex-wrap:wrap}
.lg-views a{padding:7px 12px;border:1px solid var(--line);border-radius:999px;color:var(--mute);text-decoration:none;font-size:var(--fz-s)}
.lg-views a[aria-current="page"]{background:var(--sel);color:var(--fg);border-color:var(--faint)}
.lg-views a:focus-visible{outline:2px solid var(--acc);outline-offset:2px}"""


def selected(raw):
    values = dict(parse_qsl(urlsplit(raw).query, keep_blank_values=True))
    value = values.get("view", "active")
    return value if value in dict(VIEWS) else "active"


def url(raw, view, path="/ledger"):
    pairs = [(k, v) for k, v in parse_qsl(urlsplit(raw).query, keep_blank_values=True) if k != "view"]
    return path + "?" + urlencode(pairs + [("view", view)])


def tabs(raw):
    current = selected(raw)
    shown = [(v, n) for v, n in VIEWS if v != "parked" or v == current or mirror_plugins.has("ledger.parked_page")]
    links = ''.join(f'<a href="{html.escape(url(raw, view), quote=True)}"'
                    f'{" aria-current=page" if view == current else ""}>{label}</a>' for view, label in shown)
    return '<nav class="lg-views" aria-label="台账状态">' + links + '</nav>'
