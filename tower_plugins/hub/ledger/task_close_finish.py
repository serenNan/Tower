"""已授权的固定收尾：台账绑定子任务、临时文件和本地归档。"""
import hashlib
import json
from pathlib import Path

from tower_app.features.web.core import safe_save
from tower_plugins.hub.closeout.close_line_identity import bound, read_source
from tower_plugins.hub.closeout.close_line_finish import plan, resource, unlink_exact, verify


def cleanup(task, manifest, save):
    completed = task.setdefault('finish_cleanup', [])
    for item in plan(manifest).get('cleanup', []):
        path, token, done, inode = resource(task, manifest, item)
        if done:
            continue
        # 先持久化授权摘要；若 unlink 后进程中断，可由同一记录安全续做。
        if token not in completed:
            completed.append(token)
            save()
        unlink_exact(path, token, inode)


def archive(root, task, manifest):
    identity = bound(task)
    token = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    folder = root / '.local/close-line'
    if (root / '.local').is_symlink() or folder.is_symlink():
        raise ValueError('剩余动作：归档目录是符号链接，拒绝覆盖')
    folder.mkdir(parents=True, exist_ok=True)
    report = dict(identity=identity, outcome=manifest.get('outcome', 'completed'),
                  user_words=manifest.get('user_words'), handoffs=manifest.get('handoffs'),
                  finish=plan(manifest), manifest=manifest,
                  manifest_digest=hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
                  note='未解决但用户终止' if manifest.get('outcome') == 'terminated' else '按证据收尾')
    source = manifest.get('review', {}).get('source')
    if source:
        report['review'] = Path(read_source(source)).read_text(encoding='utf-8')
    target = folder / f'{token}.json'
    if target.is_symlink():
        raise ValueError('剩余动作：归档目标是符号链接，拒绝覆盖')
    if target.exists():
        prior = json.loads(target.read_text(encoding='utf-8'))
        if prior != report:
            raise ValueError('剩余动作：已有归档内容冲突，保留原文件')
        return
    safe_save.write(target, json.dumps(report, ensure_ascii=False, indent=2), sync=True)


def run(root, ledger, task, manifest, save):
    verify(ledger, task, manifest)
    archive(root, task, manifest)
    cleanup(task, manifest, save)
