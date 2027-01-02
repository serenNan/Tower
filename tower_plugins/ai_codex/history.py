"""发生原生回退的线程永久读取 canonical history，失败也不回露旧 JSONL。"""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

from tower_app.features.web.core import safe_save
import tower_plugins.ai_codex.items as mirror_codex_items
import tower_plugins.ai_codex.rpc as rpc
import tower_app.features.web.chat.mirror_tools as mirror_tools
from tower_app.features.web.core.mirror_session_id import UUID_RE
from tower_app.features.web.chat.mirror_transcript_parse import _parse

PREFIX = 'codex-canonical:'
_CACHE, _LOCK = {}, threading.Lock()


def _file(sid):
    if not isinstance(sid, str) or not re.fullmatch(UUID_RE, sid):
        raise ValueError('Invalid canonical thread')
    root = os.environ.get('TOWER_CODEX_CANONICAL_DIR') or str(Path(__file__).resolve().parents[2] / '.local/codex-canonical')
    return Path(root) / (sid + '.json')


def revision(sid):
    try:
        path = _file(sid)
        if not path.exists():
            return ''
        with path.open() as stream:
            return stream.read(200) or 'invalid'  # 空/损坏标记仍切 canonical，不回物理旧支。
    except (OSError, ValueError):
        return 'unreadable' if isinstance(sid, str) and re.fullmatch(UUID_RE, sid) else ''


def mark(sid):
    path = _file(sid)
    safe_save.write(path, json.dumps(dict(sid=sid, revision=uuid.uuid4().hex)))
    with _LOCK:
        _CACHE.pop(str(path), None)


def source(pane):
    sid = pane.get('sid')
    return PREFIX + sid if pane.get('agent') == 'codex' and revision(sid) else None


def stamp(path):
    return revision(path[len(PREFIX):]) if isinstance(path, str) and path.startswith(PREFIX) else ''


def _load(sid, limit):
    client = rpc.Client(rpc.socket_path(), time.monotonic() + 5, response_limit=20 * 1024 * 1024)
    entries, seen, cursor = [], set(), None
    try:
        for _ in range(8):
            page = client._request('thread/items/list', dict(threadId=sid, limit=100, sortDirection='desc', cursor=cursor))
            rows = page.get('data')
            if not isinstance(rows, list) or len(rows) > 100:
                raise ValueError('Invalid canonical page')
            entries.extend(x for x in rows if isinstance(x, dict))
            out = _parse(mirror_codex_items.records(reversed(entries)))
            next_cursor = page.get('nextCursor')
            if len(out) >= limit or not next_cursor:
                return out
            if not isinstance(next_cursor, str) or next_cursor in seen:
                raise ValueError('Invalid canonical cursor')
            seen.add(next_cursor)
            cursor = next_cursor
        return out  # 最多 800 个原生条目；旧页不从 rollout 补齐。
    finally:
        client.close()


def messages(path, limit=80):
    sid = path[len(PREFIX):]
    rev, now, key = revision(sid), time.monotonic(), str(_file(sid))
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] == rev and now - hit[1] < 1 and hit[2] >= limit:
            return mirror_tools.Ms(hit[3][-limit:], hit[3].ov)
    try:
        out = _load(sid, limit)
        if revision(sid) != rev:
            return None
        with _LOCK:
            while len(_CACHE) >= 24:
                _CACHE.pop(next(iter(_CACHE)))
            _CACHE[key] = (rev, now, limit, out)
        return mirror_tools.Ms(out[-limit:], out.ov)
    except (OSError, ValueError, TypeError, KeyError):
        # 仅同一 revision 的最后安全 canonical 快照；未读到就显示不可读。
        return mirror_tools.Ms(hit[3][-limit:], hit[3].ov) if hit and hit[0] == rev and revision(sid) == rev else None
