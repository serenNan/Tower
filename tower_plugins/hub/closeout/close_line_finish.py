"""授权收尾的纯只读校验，检查器和锁内执行共用。"""
import hashlib
import os
import re
import tempfile
from pathlib import Path

from tower_app.features.web.core.mirror_session_id import PANE_RE


def plan(manifest):
    data = manifest.get('finish', {})
    if not isinstance(data, dict) or set(data) - {'background', 'cleanup'}:
        raise ValueError('收尾仅支持 background/cleanup 固定资源')
    for key in ('background', 'cleanup'):
        if not isinstance(data.get(key, []), list):
            raise ValueError(f'收尾 {key} 必须是明确清单')
    if data.get('background'):
        raise ValueError('后台资源缺生产可信父子归属协议，不能自动停止；请用原执行器核实并停止')
    return data


def sources(value):
    """来源和快照是审计成果，不能当临时垃圾删除。"""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ('source', 'accepted_source', 'snapshot') and isinstance(item, str):
                yield Path(item).resolve()
            else:
                yield from sources(item)
    elif isinstance(value, list):
        for item in value:
            yield from sources(item)


def resource(task, manifest, item):
    if not isinstance(item, dict) or not isinstance(item.get('path'), str):
        raise ValueError('剩余动作：清理项须明确文件路径')
    path = Path(item['path'])
    if (item.get('authorized') is not True or not path.is_absolute() or path.is_symlink() or
            str(path.resolve()) != str(path) or not path.is_relative_to(Path(tempfile.gettempdir()).resolve())):
        raise ValueError('剩余动作：只可清理明确授权的规范临时文件，保留工作成果')
    if any(path == source or (path.exists() and source.exists() and path.samefile(source))
           for source in sources(manifest)):
        raise ValueError('剩余动作：清理目标是收尾来源证据，必须保留')
    if any((parent / '.git').exists() for parent in path.parents):
        raise ValueError('剩余动作：临时路径属于 Git 工作目录，保留工作成果')
    token = dict(path=str(path), sha256=item.get('sha256'))
    if token in task.get('finish_cleanup', []) and not path.exists():
        return path, token, True, None
    if not path.is_file() or not isinstance(token['sha256'], str) or \
            hashlib.sha256(path.read_bytes()).hexdigest() != token['sha256']:
        raise ValueError(f'剩余动作：核实临时文件内容或删除记录：{path}')
    stat = path.lstat()
    return path, token, False, (stat.st_dev, stat.st_ino)


def unlink_exact(path, token, expected_inode=None):
    """打开后复核摘要，并确认 unlink 前路径仍指向同一个已打开的 inode。

    expected_inode 来自资源校验阶段（lstat），用于发现校验后换文件；未提供时
    以本次打开为准，只保证「验的与删的是同一个」。
    """
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags)
    try:
        opened = os.fstat(fd)
        identity = (opened.st_dev, opened.st_ino)
        if expected_inode is not None and identity != expected_inode:
            raise ValueError(f'剩余动作：清理目标在校验后已被替换：{path}')
        digest = hashlib.sha256()
        while chunk := os.read(fd, 65536):
            digest.update(chunk)
        if digest.hexdigest() != token['sha256']:
            raise ValueError(f'剩余动作：清理目标内容在校验后已变更：{path}')
        current = os.stat(path, follow_symlinks=False)
        if (current.st_dev, current.st_ino) != identity:
            raise ValueError(f'剩余动作：清理目标在删除前已被换掉：{path}')
    finally:
        os.close(fd)
    os.unlink(path)


def verify(ledger, task, manifest):
    data = plan(manifest)
    if task and not re.fullmatch(PANE_RE, str(task.get('pane', ''))):
        raise ValueError('目标 pane 标识不合法，尚未关闭台账')
    for item in data.get('cleanup', []):
        resource(task, manifest, item)
    return '固定资源清单已只读核实；归档与授权临时清理在原锁内重核（不支持自动停止后台）'
