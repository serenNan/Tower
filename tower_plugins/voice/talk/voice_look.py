"""读 Tower 页面上的字给前台看：用户问「昨晚睡得怎么样」「这一页写的什么」时有据可答。
像没登录的浏览器那样去取，所以锁着的理财总额到这里也是打码的。"""
import html
import json
import os
import re
import urllib.error
import urllib.request

from . import log

SITE, WAIT_S, MOST = 'http://127.0.0.1:8792', 2, 3000
SKIP = re.compile(r'<(script|style|svg|template|button|select)\b.*?</\1>', re.S | re.I)
BREAK = re.compile(r'<(?:br|/p|/div|/li|/tr|/h\d|/section|/summary|/article)\b[^>]*>', re.I)


def _get(path):
    with urllib.request.urlopen((os.getenv('TOWER_VOICE_SITE') or SITE)+path, timeout=WAIT_S) as reply:
        return reply.read(3_000_000).decode('utf-8', 'replace')


def _words(page):
    lines = html.unescape(re.sub(r'<[^>]+>', ' ', BREAK.sub('\n', SKIP.sub(' ', page)))).split('\n')
    return '；'.join(filter(None, (' '.join(line.split()) for line in lines)))


def _body(path):
    from tower_app.features.web.core import mirror_plugins as plugins
    from tower_app.features.web.core.mirror_route_table import GET_EXACT      # 会带上整个网页，用到才取
    source, start, end = plugins.ask('voice.views', default={}).get(path) or (path, None, None)
    source, _, tab = source.partition('#')
    bare, _, query = source.partition('?')
    query = query or (f't={tab}' if tab else '')          # 额度页的几栏：网址里 # 后面就是栏名
    if start is None and bare+'/m' in GET_EXACT:
        source = bare+'/m'+(f'?{query}' if query else '')
    page = _get(source)
    page = json.loads(page).get('html') or '' if page.startswith('{') else page
    if source.partition('?')[0] != bare or '<main' in page:      # 单取的那份里没有字，就看整页；整页的菜单、设置不要
        found = re.search(r'<main\b[^>]*>(.*?)</main>', page or _get(path.partition('#')[0]), re.S)
        page = found[1] if found else page
    if start and start in page:
        page = '<div '+page[page.index(start):page.rindex('<', 0, page.index(end)) if end and end in page else None]
    return page


def read(path, most=MOST):
    """这一页上写着什么；取不到返回空，不挡用户说话。"""
    if not re.match(r'/(?!/|s(?:/|$))', path or ''):
        return ''
    try:
        words = _words(_body(path))
    except (OSError, ValueError, urllib.error.URLError) as error:
        log(f'读页面没成 {path[:60]} {type(error).__name__}', -1)
        return ''
    return words if len(words) <= most else words[:most]+'……后面还有'
