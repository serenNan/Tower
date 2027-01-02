"""番茄钟预览页（只在 TOWER_PREVIEW=1 预览副本响应）。"""
from urllib.parse import parse_qs, urlsplit

import tower_app.features.web.core.mirror_preview as preview
from tower_app.features.web.core.mirror_csp import CSP_BOARD, CSP_EMBED
from tower_plugins.pomodoro import mirror_ui_pomo_preview as pomo_preview

TEXT = "text/plain; charset=utf-8"


def _args(raw_path):
    q = parse_qs(urlsplit(raw_path).query)
    def pick(key, ok, default):
        value = q.get(key, [default])[0]
        return value if value in ok else default
    return (pick("state", tuple(s[0] for s in pomo_preview.STATES), "idle"),
            pick("theme", ("light", "dark"), "light"),
            pick("width", ("desktop", "mobile"), "desktop"))


def preview_page(handler, _path, tok):
    if not preview.active():
        return handler.reply(404, "not found", TEXT)
    state, theme, width = _args(handler.path)
    return handler.reply(200, pomo_preview.page(state, theme, width, tok), csp=CSP_BOARD)


def preview_frame(handler, _path, _tok):
    if not preview.active():
        return handler.reply(404, "not found", TEXT)
    state, theme, _ = _args(handler.path)
    return handler.reply(200, pomo_preview.frame(state, theme), csp=CSP_EMBED)
