"""示例插件的页面和接口。"""
import json

from tower_app.features.web.core import mirror_nav, mirror_settings
from tower_app.plugin_api import JSON, Reply

_clicks = 0


def count():
    return _clicks


def page(ask):
    return Reply(mirror_settings.inject(
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>示例 · Tower</title>'
        '<style>body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 var(--sans)}main{padding:24px}button{min-height:40px;padding:0 16px;border:0;border-radius:var(--r-lg);background:var(--fg);color:var(--bg);font:inherit}</style></head>'
        f'<body class="tn-pad"><main><p>点了 <b id="n">{_clicks}</b> 次</p><button id="add">点一下</button></main>'
        "<script>document.getElementById('add').onclick=function(){fetch('/hello/add',{method:'POST',headers:{'Content-Type':'application/json','X-Board-Token':" + json.dumps(ask.csrf) + "},body:'{}'})"
        ".then(function(r){return r.json()}).then(function(d){document.getElementById('n').textContent=d.count;if(window.tnBadge)tnBadge('hello',d.count,true)})}</script>"
        f'{mirror_nav.head("/hello")}</body></html>'))


def add(ask):
    global _clicks
    _clicks += 1
    return Reply(json.dumps({"count": _clicks}), type=JSON)
