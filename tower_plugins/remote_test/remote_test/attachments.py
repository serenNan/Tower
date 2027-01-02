"""Bounded JSON attachments kept outside the small control envelope."""
import base64
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

LIMIT = 16 * 1024 * 1024
TOTAL_LIMIT = 32 * 1024 * 1024
PAGE_SIZE = 90 * 1024  # base64 + frame stays below 128 KiB


def _path(root, name):
    if not isinstance(name, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', name):
        raise ValueError('Invalid attachment name')
    root = Path(root)
    if root.is_symlink():
        raise ValueError('Attachment directory is a symlink')
    path = root / (name + '.attachment')
    if path.is_symlink():
        raise ValueError('Attachment is a symlink')
    return path


def _descriptor(name, raw):
    if len(raw) > LIMIT:
        raise ValueError('Attachment exceeds 16 MiB')
    return {'name': name, 'sha256': hashlib.sha256(raw).hexdigest(),
            'size': len(raw), 'pages': max(1, math.ceil(len(raw) / PAGE_SIZE))}


def write(root, name, value):
    path = _path(root, name)
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    descriptor = _descriptor(name, raw)
    path.parent.mkdir(parents=True, exist_ok=True)
    current = sum(p.stat().st_size for p in path.parent.glob('*.attachment') if p != path)
    if current + len(raw) > TOTAL_LIMIT:
        raise ValueError('Attachments exceed 32 MiB per request')
    fd, staging = tempfile.mkstemp(prefix='attachment-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(staging, path)
    finally:
        Path(staging).unlink(missing_ok=True)
    return descriptor


def read_page(root, name, page):
    path = _path(root, name)
    if path.stat().st_size > LIMIT:
        raise ValueError('Attachment exceeds size bound')
    raw = path.read_bytes()
    descriptor = _descriptor(name, raw)
    if type(page) is not int or not 0 <= page < descriptor['pages']:
        raise ValueError('Invalid page')
    chunk = raw[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    return {**descriptor, 'page': page, 'data': base64.b64encode(chunk).decode('ascii')}


def assemble(pages, descriptor):
    _path(Path('.'), descriptor['name'])
    size, count = descriptor['size'], descriptor['pages']
    if type(size) is not int or not 0 <= size <= LIMIT:
        raise ValueError('Invalid attachment size')
    if type(count) is not int or count != max(1, math.ceil(size / PAGE_SIZE)):
        raise ValueError('Invalid page count')
    if len(pages) != count:
        raise ValueError('Incomplete attachment')
    pieces = []
    for index, frame in enumerate(pages):
        if frame.get('page') != index or any(frame.get(k) != v for k, v in descriptor.items()):
            raise ValueError('Attachment frame identity mismatch')
        encoded = frame['data']
        if not isinstance(encoded, str) or len(encoded) > PAGE_SIZE * 4 // 3 + 4:
            raise ValueError('Oversized frame')
        chunk = base64.b64decode(encoded, validate=True)
        expected = min(PAGE_SIZE, size - index * PAGE_SIZE)
        if len(chunk) != expected:
            raise ValueError('Attachment page size mismatch')
        pieces.append(chunk)
    raw = b''.join(pieces)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != descriptor['sha256']:
        raise ValueError('Attachment digest mismatch')
    return json.loads(raw)
