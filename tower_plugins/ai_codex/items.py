"""将原生 canonical ThreadItem 适配到既有 transcript 解析器；不读取物理旧分支。"""
import base64
import json
import math
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

from tower_app.features.web.chat.mirror_upload import upload_dir


def _content(blocks, budget):
    out = []
    uploaded_images = []
    for b in blocks if isinstance(blocks, list) else []:
        if not isinstance(b, dict):
            continue
        kind = b.get('type')
        if kind == 'text' and isinstance(b.get('text'), str):
            out.append(dict(type='input_text', text=b['text']))
        elif kind == 'image' and isinstance(b.get('url'), str) and b['url'].startswith('data:image/'):
            if len(b['url']) <= budget[0]:
                budget[0] -= len(b['url'])
                out.append(dict(type='input_image', image_url=b['url']))
        elif kind == 'localImage' and isinstance(b.get('path'), str):
            try:
                path = Path(b['path'])
                if path.is_relative_to(upload_dir()):
                    uploaded_images.append(str(path))
                limit = min(10 * 1024 * 1024, max(0, budget[0] - 100) * 3 // 4)
                info = path.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
                    continue
                with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), 'rb') as stream:
                    if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                        continue
                    raw = stream.read(limit + 1)
                if len(raw) > limit:
                    continue
                mime = ('image/png' if raw.startswith(b'\x89PNG') else 'image/jpeg' if raw.startswith(b'\xff\xd8')
                        else 'image/gif' if raw.startswith(b'GIF8') else 'image/webp' if raw[:4] == b'RIFF' and raw[8:12] == b'WEBP' else None)
                if mime:
                    budget[0] -= len(raw) * 4 // 3 + 100
                    out.append(dict(type='input_image', image_url='data:' + mime + ';base64,' + base64.b64encode(raw).decode()))
            except OSError:
                pass
    if uploaded_images:
        out.append(dict(type='input_text', text=f"[附 {len(uploaded_images)} 个文件]\n" + "\n".join(uploaded_images)))
    return out


def records(entries):
    out, budget = [], [16 * 1024 * 1024]
    for e in entries:
        item = e.get('item')
        if not isinstance(item, dict):
            continue
        stamp = e.get('startedAtMs')
        ts = datetime.fromtimestamp(stamp / 1000, timezone.utc).isoformat() if isinstance(stamp, (int, float)) and math.isfinite(stamp) and 0 <= stamp <= 253402300799000 else 'canonical:' + str(item.get('id', ''))
        def add(payload):
            out.append(json.dumps(dict(type='response_item', timestamp=ts, payload=payload)))
        kind = item.get('type')
        if kind == 'userMessage':
            add(dict(type='message', role='user', content=_content(item.get('content'), budget)))
        elif kind == 'agentMessage' and isinstance(item.get('text'), str):
            add(dict(type='message', role='assistant', content=[dict(type='output_text', text=item['text'])], phase=item.get('phase')))
        elif kind == 'commandExecution':
            call = str(item.get('id', ''))
            add(dict(type='function_call', call_id=call, name='exec_command', arguments=json.dumps(dict(cmd=item.get('command', '')))))
            if item.get('status') != 'inProgress':
                add(dict(type='function_call_output', call_id=call, output='Exit code: ' + str(item.get('exitCode')) + '\n' + str(item.get('aggregatedOutput') or '')))
        elif kind in ('fileChange', 'mcpToolCall', 'dynamicToolCall', 'webSearch'):
            call = str(item.get('id', ''))
            name = item.get('tool') or kind
            add(dict(type='function_call', call_id=call, name=name, arguments=json.dumps(item.get('arguments') or item.get('changes') or {})))
            if item.get('status') not in ('inProgress', None):
                add(dict(type='function_call_output', call_id=call, output=str(item.get('result') or item.get('error') or item.get('status'))))
    return out
