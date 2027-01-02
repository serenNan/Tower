"""台账停放视图适配：委托给插件钩子 ledger.parked_page；插件关闭时展示占位页。"""
from tower_app.features.web.core import mirror_nav, mirror_plugins, mirror_settings
from tower_app.features.web.core.ui_theme import TOKENS
from tower_app.features.web.core import mirror_ledger_views as views


def get(raw, csrf):
    filters = views.tabs(raw)
    page = mirror_plugins.ask("ledger.parked_page", raw, csrf, filters, safe=True)
    if page is not None:
        return page
    return (f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>已停放 · Tower</title>{mirror_settings.HEAD}<style>{TOKENS}{mirror_nav.CSS}{views.CSS}'
            f'body{{margin:0;background:var(--bg);color:var(--fg);font:14px/1.6 var(--sans)}}</style>'
            f'<body class="tn-pad">{mirror_nav.head("/ledger")}'
            f'<main class="lg-wrap">{filters}<p role="status">停放插件未启用，可在「设置 → 插件」里打开。</p></main></body>')
