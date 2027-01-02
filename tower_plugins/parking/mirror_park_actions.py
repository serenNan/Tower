"""停放页确认/删除动作；调用者必须已通过 Handler 的 Host/Origin/CSRF。"""
import json
import threading

import tower_plugins.parking.park_confirmation as park_confirmation
import tower_plugins.parking.park_lock as park_lock
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps


def confirm_user(park_id, body):
    if not isinstance(body, dict) or body.get('confirm') is not True:
        return 400, {'reason': '必须明确确认'}
    try:
        with park_lock.operation(park_id):
            job = ps.read_job(park_id)
            status = job.get('status')
            pending = status in ('awaiting_user', 'awaiting_close', 'failed') or (
                status == 'awaiting_manager' and job.get('waiting_for') == 'user')
            release_retry = status in ('closing', 'interrupted') and job.get('closed') is True
            if job.get('released') or not (pending or release_retry):
                return 409, {'reason': '当前状态不接受用户确认关闭'}
            result = park_confirmation.confirm(park_id, str(body.get('generation') or ''),
                      str(body.get('body_sha256') or ''), user=True)
            if result['verdict'] != 'ok':
                return 409, result
            park_service.mark(park_id, status='confirming')
        _continue(park_id)
        return 202, {'park_id': park_id, 'status': 'confirming'}
    except (OSError, ValueError) as exc:
        return 409, {'reason': str(exc)}


def _continue(park_id):
    def work():
        try:
            import tower_plugins.parking.park_chain as park_chain
            park_chain.continue_park(park_id)
        except Exception as exc:
            park_service.mark(park_id, status='failed', reason=str(exc)[:300])
    threading.Thread(target=work, name=f'park-confirm-{park_id[:8]}', daemon=True).start()


def post_confirm(handler, park_id, body):
    code, result = confirm_user(park_id, body)
    return handler.reply(code, json.dumps(result, ensure_ascii=False), 'application/json')


def post_delete(handler, park_id, body):
    if not isinstance(body, dict) or body.get('confirm') is not True:
        return handler.reply(400, json.dumps({'reason': '必须明确确认删除'}), 'application/json')
    import tower_plugins.parking.park_delete as park_delete
    result = park_delete.delete(park_id)
    return handler.reply(200 if result['verdict'] == 'ok' else 409,
                         json.dumps(result, ensure_ascii=False), 'application/json')
