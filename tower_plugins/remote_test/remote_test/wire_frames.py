"""独立请求帧边界；大 manifest 不套结果 envelope 上限。"""
import json

MANIFEST_LIMIT = 16 * 1024 * 1024
METADATA_LIMIT = 64 * 1024
REQUEST_FIELDS = {'request_id', 'project_id', 'profile_id', 'profile_revision', 'test',
                  'timeout', 'identity_digest', 'content_digest', 'archive_digest',
                  'reserve_send_at_utc', 'reserve_not_after_utc', 'manifest'}
MAX_FRAME = MANIFEST_LIMIT + METADATA_LIMIT + 64  # JSON结构固定开销


def _raw(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def validate(frame):
    if not isinstance(frame, dict):
        raise ValueError('通道帧必须为对象')
    action = frame.get('action')
    allowed = {'reserve': {'action', 'request'},
               'execute': {'action', 'request_id', 'token', 'archive'},
               'heartbeat': {'action', 'request_id', 'token', 'seq'}}
    if action not in allowed or set(frame) != allowed[action]:
        raise ValueError('非法通道帧 schema')
    metadata = frame
    if action == 'reserve':
        request = frame['request']
        if not isinstance(request, dict) or not isinstance(request.get('manifest'), dict):
            raise ValueError('reserve 必须携 manifest 对象')
        if set(request) != REQUEST_FIELDS:
            raise ValueError('reserve request schema不完整或未知字段')
        if any(not isinstance(request[key], str) or not request[key] for key in
               ('request_id', 'project_id', 'profile_id', 'test', 'reserve_send_at_utc', 'reserve_not_after_utc')):
            raise ValueError('reserve 字符串字段无效')
        if type(request['timeout']) is not int or not 1 <= request['timeout'] <= 1800:
            raise ValueError('reserve timeout无效')
        if len(_raw(request['manifest'])) > MANIFEST_LIMIT:
            raise ValueError('manifest 超过16MiB')
        metadata = {'action': action, 'request': {k: v for k, v in request.items() if k != 'manifest'}}
    else:
        if any(not isinstance(frame[key], str) or not frame[key]
               for key in ('request_id', 'token')):
            raise ValueError('任务 id/token 必须非空字符串')
        if action == 'execute' and (not isinstance(frame['archive'], str) or not frame['archive']):
            raise ValueError('archive 必须非空字符串')
        if action == 'heartbeat' and (type(frame['seq']) is not int or frame['seq'] < 1):
            raise ValueError('heartbeat seq 必须正整数')
    if len(_raw(metadata)) > METADATA_LIMIT:
        raise ValueError('通道元数据超过64KiB')
    return frame


def encode(frame):
    validate(frame)
    raw = _raw(frame)
    if len(raw) > MAX_FRAME:
        raise ValueError('通道帧超限')
    return raw.decode('utf-8') + '\n'


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('重复 JSON 字段')
        result[key] = value
    return result


def read(source):
    # readline 有界字符数；随后按 UTF-8 字节再核，防多字节超限。
    line = source.readline(MAX_FRAME + 2)
    if not line:
        return None
    if not line.endswith('\n') or len(line.encode('utf-8')) > MAX_FRAME + 1:
        raise ValueError('通道输入超限或缺换行')
    try:
        frame = json.loads(line, object_pairs_hook=_object)
    except (ValueError, RecursionError) as error:
        raise ValueError('非法通道 JSON') from error
    return validate(frame)
