"""指挥页的外壳；怎么画、怎么动在 ui.py 和 actions.py。"""
from html import escape

from tower_app.features.web.core import mirror_nav, mirror_settings, mirror_ui_ask
from tower_app.features.web.core.ui_theme import TOKENS
from .actions import JS
from .ui import BODY, CSS


def html(token):
    return mirror_settings.inject(
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
        f'<title>总指挥 · Tower</title><style>{TOKENS}{mirror_nav.CSS}{mirror_ui_ask.CSS}{CSS}</style></head>'
        f'<body class="tn-pad" data-csrf="{escape(token)}">' + mirror_nav.head('/command') + BODY
        + '<script>(()=>{' + JS + '})();</script></body></html>')
