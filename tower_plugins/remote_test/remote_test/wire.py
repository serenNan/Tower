"""Windows 私有 CLI 通道；唯一主 stdin 续约。"""
import json
import sys
import threading

from . import wire_frames


def channel(service, source=None, sink=None):
    source, sink = source or sys.stdin, sink or sys.stdout
    lock = threading.Lock()
    worker = None
    identity = None

    def emit(value):
        with lock:
            from .protocol import MAX_ENVELOPE
            raw = json.dumps(value, ensure_ascii=False)
            if len(raw.encode('utf-8')) > MAX_ENVELOPE:
                raise ValueError('结果 envelope 超过256KiB')
            sink.write(raw + '\n')
            sink.flush()

    def execute(frame):
        try:
            emit(service.execute(frame['request_id'], frame['token'], frame['archive']))
        except Exception as error:
            from .protocol import envelope
            emit(envelope(frame['request_id'], 'runner_error', ran=None, reason=str(error)))

    try:
        while True:
            frame = wire_frames.read(source)
            if frame is None:
                break
            action = frame['action']
            if action == 'reserve' and identity is None:
                result = service.reserve(frame['request'])
                emit(result)
                if result.get('token'):
                    identity = (frame['request']['request_id'], result['token'])
            elif action == 'heartbeat' and identity == (frame['request_id'], frame['token']):
                service.heartbeat(*identity, frame['seq'])
            elif action == 'execute' and identity == (frame['request_id'], frame['token']) and worker is None:
                worker = threading.Thread(target=execute, args=(frame,))
                worker.start()
            else:
                raise ValueError('非法通道帧或重复 execute')
    finally:
        if identity:
            service.channel_lost(*identity)
        if worker:
            worker.join(timeout=15)
