"""仅删除终态停放存档；先台账精确忘记、后存档清理，失败保留意图可重试。"""
import tower_plugins.parking.park_lock as park_lock
import tower_plugins.parking.park_store as ps


def _tasks(*argv):
    import tower_plugins.parking.park_chain as park_chain
    return park_chain._tasks(*argv)


def deletable(job):
    if job.get('status') not in ('parked', 'restored', 'failed'):
        raise ValueError('仅 parked/restored/failed 可删除')
    if job.get('prepared') or job.get('closed') and not job.get('released'):
        raise ValueError('仍有保号或待释放，先完成收尾')
    if job.get('resume') and not job.get('restored'):
        raise ValueError('恢复仍在途，不能删除')


def validate_paths(park_id):
    # remove 不能递归删除用户后来放入的任意文件；只接受受控的唯一文档。
    directory = ps.record_dir(park_id)
    for path in (directory / ps.DOC_NAME, ps.job_path(park_id), ps.job_path(park_id).with_suffix('.body.md')):
        if path.is_symlink():
            raise ValueError('停放数据包含符号链接，拒绝删除')
    if directory.exists() and [p.name for p in directory.iterdir()] not in ([ps.DOC_NAME], []):
        raise ValueError('停放目录存在非交接文件，拒绝删除')


def delete(park_id):
    holder = None
    try:
        holder = park_lock.acquire(park_id)
        if holder is None:
            raise ValueError('停放仍在处理，不能删除')
        job = ps.read_job(park_id)
        intent = job.get('deleting') or {}
        meta = {'generation': intent['generation']} if intent else ps.load(park_id)[0]
        deletable(job)
        validate_paths(park_id)
        job['deleting'] = {'generation': meta['generation']}
        ps.write_job(park_id, job)
        try:
            _tasks('park-forget', '--park-id', park_id, '--generation', meta['generation'])
        except Exception:
            if not intent:
                job.pop('deleting', None)
                ps.write_job(park_id, job)
            raise
        ps.remove(park_id)
        return {'verdict': 'ok', 'park_id': park_id}
    except Exception as exc:
        return {'verdict': 'refuse', 'reason': str(exc)}
    finally:
        park_lock.release_lock(holder)
