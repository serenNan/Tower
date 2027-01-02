"""一键接管的 HTTP 端点：POST /s/<pane>/handover 发起，GET /handover/<uuid>/status 看进度。

安全边界与停放那套一致：只认 Handler 已经做完 Host/Origin/CSRF 之后调用；uuid 只接受规范形式，
返回给页面的 JSON 里没有内部命令、没有正文哈希、没有 nonce、没有 worker pid —— 那些是核回执的
凭据，泄到页面上就等于把「假装读过交接书」的门打开。

202 只表示受理：真正的接管（起新会话、核回执、迁移、关旧窗）在后台 runner 里跑，
页面靠 status 轮询看阶段，失败原因原样写进 reason 让人看得懂。
"""
import json
import re
from urllib.parse import unquote

import tower_plugins.handover.handover_initiate as initiate

UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
BODY_MAX = 256
TEXT = 'text/plain; charset=utf-8'
JSON = 'application/json'


def post_handover(handler, pane_id, body):
    """POST /s/<pane>/handover {confirm:true, hub?} -> 202 {handover_id, stage, status}。"""
    ok, hub, why = initiate.body_ok(body)
    if not ok:
        return handler.reply(400, json.dumps({'reason': why}, ensure_ascii=False), TEXT)
    code, got = initiate.start(unquote(pane_id or ''), hub)
    if code != 202:
        return handler.reply(code, json.dumps(got, ensure_ascii=False), TEXT)
    return handler.reply(202, json.dumps({'handover_id': got['id'], 'stage': got['state'],
                                          'status': got['state']}, ensure_ascii=False), JSON)


def get_status(handler, handover_id):
    """GET /handover/<uuid>/status -> 安全字段；不存在的作业 404，读坏了 409（不是 500）。"""
    hid = unquote(handover_id or '')
    if not UUID_RE.fullmatch(hid):
        return handler.reply(404, 'not found', TEXT)
    got = initiate.status(hid)
    if got is None:
        return handler.reply(404, 'not found', TEXT)
    if got.get('state') == 'broken':
        return handler.reply(409, json.dumps({'reason': got.get('reason') or '接管作业读不了'},
                                             ensure_ascii=False), TEXT)
    return handler.reply(200, json.dumps(got, ensure_ascii=False), JSON)
