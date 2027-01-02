"""停放三件套的后端 HTTP 端点：/parking 列表与状态、交接文档、发起停放、受理恢复。

安全边界：本模块只认 Handler 已经做完 Host/Origin/CSRF 之后调用；所有路径参数都当不可信输入，
uuid 只接受规范形式、pane 只接受会话号；返回给页面的 JSON 里没有 nonce、没有文档哈希、没有绝对命令。
页面渲染交 mirror_park_page（前端 DS 归属），这里只负责喂 rows 和接 POST。

资格判定与记录装配在 `mirror_park_state`（会话页热路径），这里只把它的结论接进 HTTP。
"""
import html
import json
import re
import threading
from urllib.parse import unquote

from tower_app.features.web.core import fail_log
import tower_app.features.web.core.mirror_csp as mirror_csp
import tower_plugins.parking.mirror_park_state as state
import tower_plugins.parking.park_initiate as park_initiate
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as park_store

UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
BODY_MAX = 256
TEXT = 'text/plain; charset=utf-8'
JSON = 'application/json'

try:  # 前端 DS 的渲染层：没落地就降级成最小可用页，不 500
    import tower_plugins.parking.mirror_park_page as page_ui
except ImportError:  # pragma: no cover
    page_ui = None
try:
    import tower_plugins.parking.mirror_park_button as button_ui
except ImportError:  # pragma: no cover
    button_ui = None


def _esc(v):
    return html.escape(str(v if v is not None else ''))


def _rows():
    try:
        return park_service.list_status()
    except Exception:  # 读盘坏了也要给页面一个可用空页，不能整页 500
        fail_log.note()
        return []


def _fail_rows(reason):
    return [{'park_id': '', 'status': 'failed', 'reason': _esc(reason), 'title': '', 'stage': '',
             'task_id': None}]


def fallback_page(rows, token):
    body = ''.join(
        f'<article class="pk-row" data-park-id="{_esc(r.get("park_id"))}">'
        f'<b>#{_esc(r.get("task_id") or "—")} {_esc(r.get("title"))}</b> '
        f'<span>{_esc(r.get("status"))}</span> <i>{_esc(r.get("reason"))}</i>'
        f'<p data-pk-error></p></article>' for r in rows) or '<p>暂无停放</p>'
    return (f'<!doctype html><meta charset="utf-8"><title>停放</title>'
            f'<main id="pk-list"><h1>会话停放</h1>{body}</main>')


def render(rows, token):
    """整页：UI 契约固定为 `page(rows, csrf)`；UI 未落地才用降级页。

    这里只调 UI 导出的具名函数、按固定签名传参，不做反射试探 —— 参数错了要当场炸出来，
    不能被「少传参数就补一个」掩盖成空页面。
    """
    if page_ui is None:
        return fallback_page(rows, token)
    return page_ui.page(rows, token)


def fragment(rows, token):
    """轮询片段：契约固定 `feed(rows) -> {html, total, updated}`，缺失才退回 `fragment(rows, token)`。"""
    if page_ui is None:
        return {'html': fallback_page(rows, token), 'rows': rows, 'total': len(rows)}
    feed = getattr(page_ui, 'feed', None)
    if callable(feed):
        got = feed(rows)
        if isinstance(got, dict):
            if 'rows' not in got:
                got['rows'] = rows
            return got
    return {'html': page_ui.fragment(rows, token), 'rows': rows, 'total': len(rows)}


def get_list(handler, token):
    """GET /parking -> 整页。

    页面自己 fetch('/parking/m') 轮询，所以必须用看板 CSP（connect-src 'self'），
    落成默认 CSP（connect-src 'none'）会被浏览器拦掉：顶部离线条常亮、刷新永远失败。
    """
    handler.reply(200, render(_rows(), token), 'text/html; charset=utf-8', csp=mirror_csp.CSP_BOARD)


def get_feed(handler, token):
    """GET /parking/m -> 页面轮询：既给片段 html 也给脱敏 rows，前端两种接法都能用。"""
    payload = fragment(_rows(), token)
    handler.reply(200, json.dumps(payload, ensure_ascii=False), JSON)


def get_status(handler, park_id):
    """GET /parking/<uuid>/status -> 只给 UI 安全字段（无 nonce、无哈希、无命令）。"""
    if not UUID_RE.fullmatch(unquote(park_id or '')):
        return handler.reply(404, 'not found', TEXT)
    row = park_service.status_of(unquote(park_id))
    if row is None:
        return handler.reply(404, 'not found', TEXT)
    safe = {k: row.get(k) for k in ('park_id', 'status', 'stage', 'reason', 'waiting_for', 'task_id',
                                    'title', 'doc', 'runtime', 'model', 'effort', 'role') if k in row}
    safe['doc_url'] = f'/parking/{unquote(park_id)}/doc'  # 交接文档的真实可访问地址，前端不用自己拼
    if isinstance(row.get('restored'), dict):
        restored = dict(row['restored'])
        pane = str(restored.get('pane') or '')
        restored['new_url'] = f'/s/{pane}' if pane else ''  # 同源站内链接由后端给，前端不按历史编号拼
        safe['restored'] = restored
        if restored['new_url']:
            safe['new_url'] = restored['new_url']
    handler.reply(200, json.dumps(safe, ensure_ascii=False), JSON)


def get_doc(handler, park_id):
    """GET /parking/<uuid>/doc -> 交接文档正文（只读）。

    只认规范 uuid，路径由记录目录推出来，不接受任何其它路径片段；只出正文，
    元信息块（含内部来源/上级）不返回，避免把恢复细节整块摊到页面上。
    """
    pid = unquote(park_id or '')
    if not UUID_RE.fullmatch(pid):
        return handler.reply(404, 'not found', TEXT)
    try:
        path = park_store.record_dir(pid) / park_store.DOC_NAME
    except ValueError:
        return handler.reply(404, 'not found', TEXT)
    if path.is_symlink() or not path.is_file():
        return handler.reply(404, 'not found', TEXT)
    try:
        if path.stat().st_size > park_store.MAX_DOC_BYTES:
            return handler.reply(413, '文档过大', TEXT)
        text = path.read_text(encoding='utf-8')
    except OSError:
        return handler.reply(404, 'not found', TEXT)
    try:
        _meta, body = park_store.split(text)
    except ValueError:
        return handler.reply(409, '文档元信息无法解析，请让上级重新定稿', TEXT)
    handler.reply(200, body, TEXT)


def post_park(handler, pane_id, body):
    """POST /s/<pane>/park {confirm:true, hub?, seen?} -> 202 {park_id, stage, status}。

    真流程在 `park_initiate`（批量命令 park_start.py 走同一条）：这里只做请求体校验和回包。
    """
    import tower_plugins.parking.park_hub as park_hub
    ok, hub, why = park_hub.park_body(body)
    if not ok:
        return handler.reply(400, json.dumps({'reason': why}, ensure_ascii=False), TEXT)
    code, got = park_initiate.start(unquote(pane_id or ''), hub, seen=bool(body.get('seen')))
    return handler.reply(code, json.dumps(got, ensure_ascii=False), TEXT if code >= 400 else JSON)


def post_resume(handler, park_id, body):
    """POST /parking/<uuid>/resume {confirm:true} -> 202，并在后台真跑恢复闭环。

    202 只是「已受理」（恢复要建新窗口、起会话，不能卡住 HTTP）；真正的结果由
    park_resume_chain 写进台账与作业文件，页面轮询 /parking/<uuid>/status 看 restored。
    """
    if not (isinstance(body, dict) and list(body) == ['confirm'] and body['confirm'] is True):
        return handler.reply(400, json.dumps({'reason': '只接受 {"confirm": true}'}), TEXT)
    pid = unquote(park_id or '')
    if not UUID_RE.fullmatch(pid):
        return handler.reply(400, json.dumps({'reason': '停放标识不合法'}), TEXT)
    import tower_plugins.parking.park_lock as park_lock
    try:
        with park_lock.operation(pid):
            row = park_service.status_of(pid)
            if row is None:
                return handler.reply(404, json.dumps({'reason': '没有这条停放记录'}, ensure_ascii=False), TEXT)
            if row.get('stage') != 'parked' or row.get('status') not in ('parked', 'resume_failed'):
                return handler.reply(409, json.dumps({'reason': '这条编号未释放、已恢复或恢复在途，不能重复恢复'}, ensure_ascii=False), TEXT)
            park_service.mark(pid, status='resuming')
    except (OSError, ValueError) as exc:
        return handler.reply(409, json.dumps({'reason': str(exc)}, ensure_ascii=False), TEXT)
    _resume(pid)
    handler.reply(202, json.dumps({'park_id': pid, 'status': 'resuming', 'waiting': True}), JSON)


def _resume(pid):
    """后台真跑：HTTP 线程不等建窗口/等 ACK；结果由作业文件与台账体现，失败原因写进状态。"""
    def work():
        try:
            import tower_plugins.parking.park_resume_chain as park_resume_chain
            park_resume_chain.resume_park(pid)
        except Exception as e:  # 后台线程不能把异常吞掉，也不能把失败说成成功
            try:
                park_service.mark(pid, status='resume_failed', reason=str(e)[:300])
            except Exception:
                fail_log.note()
    threading.Thread(target=work, name=f'park-resume-{pid[:8]}', daemon=True).start()


# 阶段函数与证据采集的真实实现搬到了 park_initiate（批量命令共用同一条路），这里只留别名。
_now = park_initiate.now
_steps = park_initiate.steps
park_evidence_check = park_initiate.evidence_check


def button_for(pane_id):
    """会话页右上角按钮：资格算完交前端渲染；没有前端模块就不显示按钮。"""
    if button_ui is None:
        return ''
    return button_ui.button(pane_id, state.eligible_for(pane_id))  # 单一签名，不做旧签名兜底
