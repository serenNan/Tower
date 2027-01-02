"""停放回执：ready（上级定稿交接文档）/ accept（恢复收尾）都钉真实身份、代次与文档哈希。

回执只写作业文件（parking-jobs），台账编号与任务行仍只经 tasks.py 写；这样回执是
可核对的一次性凭据，不会绕过台账的唯一写入口。
"""
import hashlib
from pathlib import Path

import tower_plugins.parking.park_store as ps

STAGES = ('check', 'doc', 'verify', 'prepare', 'close_verified', 'release', 'parked')
ORDER = {s: i for i, s in enumerate(STAGES)}


def sha256_file(path):
    h = hashlib.sha256()
    with open(str(path), 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def sha256_body(text):
    """正文哈希：阶段推进会把元信息块重写一遍，整份文件的哈希随即变化，
    所以「上级定的是正文」这件事要按正文本身核，才不会被系统自己的阶段写入弄失效。"""
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()


def _refuse(reason, **extra):
    return {'verdict': 'refuse', 'reason': reason, **extra}


def ready(park_id, generation, stage, doc_sha, session='', doc=''):
    """兼容命令入口：仅确认子会话的已提交正文。"""
    import tower_plugins.parking.park_confirmation as park_confirmation
    return park_confirmation.ready(park_id, generation, stage, doc_sha, session, doc)


def accept(park_id, generation, resume_generation, new_pane, new_session, task_id, doc,
           doc_sha, pane_exists=None, pane_session=None, task_of=None, ledger_resume=None):
    """恢复收尾：恢复代次必须是台账里已绑定的那一个；新窗口/新会话/新任务都要对得上。

    权威绑定在台账（park-resume-claim 只写台账），作业文件里的 resume 只是镜像；
    传 ledger_resume 就以台账为准，没传才退回作业文件（老数据/单测可以直接用作业文件）。
    """
    try:
        meta, _, path = ps.load(park_id)
    except (ValueError, OSError) as e:
        return _refuse(f'读不到这条停放记录：{e}')
    if str(meta.get('generation') or '') != str(generation):
        return _refuse('停放代次不符（陈旧回执或不是这一次停放）')
    job = ps.read_job(park_id)
    bound = str(ledger_resume or '') or str((job.get('resume') or {}).get('generation') or '')
    if not bound:
        return _refuse('还没登记恢复代次，不能收尾（恢复代次必须在建新窗口前绑定）')
    if bound != str(resume_generation):
        return _refuse(f'恢复代次不符：当前是 {bound}，回执写的是 {resume_generation}')
    done = job.get('restored') if isinstance(job.get('restored'), dict) else {}
    if done:
        same = (str(done.get('task_id')) == str(task_id) and done.get('pane') == new_pane
                and done.get('session') == new_session
                and str(done.get('resume_generation')) == str(resume_generation))
        if same:
            return {'verdict': 'ok', 'idempotent': True, 'restored': done}
        return _refuse('这条停放已经收尾过，回执与首次绑定不一致')
    bad = _same_window(meta, new_pane, new_session, doc, doc_sha, path)
    if bad:
        return bad
    if pane_exists is not None and not pane_exists(new_pane):
        return _refuse(f'新窗口 {new_pane} 不在 herdr 里')
    if pane_session is not None:
        got = pane_session(new_pane)
        if not got:
            return _refuse(f'读不到新窗口 {new_pane} 里的会话')
        if str(got) != str(new_session):
            return _refuse(f'新窗口 {new_pane} 里的会话是 {got}，与回执的 {new_session} 不一致')
    if task_of is not None:
        bad = _same_task(task_of, meta, task_id, new_pane, new_session)
        if bad:
            return bad
    # 只回报「这一份回执核对通过」，不写作业文件：台账 CAS 成功之前写这里就是假成功
    return {'verdict': 'ok', 'restored': {'task_id': task_id, 'pane': str(new_pane),
                                          'session': str(new_session),
                                          'resume_generation': str(resume_generation)}}


def _same_window(meta, new_pane, new_session, doc, doc_sha, path):
    """这个窗口能不能当恢复目标：不是原窗口、有号有会话、文档就是这条停放的文档。"""
    origin_pane = str((meta.get('origin') or {}).get('pane') or '')
    if origin_pane and str(new_pane) == origin_pane:
        return _refuse(f'新窗口就是停放前的原窗口（{origin_pane}），说明原窗口没关或号被复用')
    if not str(new_pane or '') or not str(new_session or ''):
        return _refuse('回执缺新窗口或新会话，判不了恢复是否真的发生')
    try:
        actual = sha256_file(doc or path)
    except OSError as e:
        return _refuse(f'读不到交接文档：{e}')
    if str(doc_sha or '') != actual:
        return _refuse('交接文档哈希不符（文档被改过或不是这一份）')
    if Path(str(doc or path)).resolve() != Path(path).resolve():
        return _refuse('回执指的交接文档不是这条停放记录的文档')
    return None


def _same_task(task_of, meta, task_id, new_pane, new_session):
    """台账里的新号与回执、与停放的模型/档位/目录都要一致，且不能是个已关闭的号。"""
    task = task_of(task_id) or {}
    if not task:
        return _refuse(f'台账里没有任务 #{task_id}')
    if str(task.get('state') or '') == 'closed':
        return _refuse(f'任务 #{task_id} 已关闭，不能当恢复目标')
    if str(task.get('pane') or '') != str(new_pane):
        return _refuse(f'任务 #{task_id} 的窗口是 {task.get("pane") or "空"}，与回执的 {new_pane} 不一致')
    if str(task.get('session') or '') not in ('', str(new_session)):
        return _refuse(f'任务 #{task_id} 的会话与回执的 {new_session} 不一致')
    origin = meta.get('origin') or {}
    for key in ('model', 'effort', 'cwd'):
        want = str(origin.get(key) or '')
        got = str(task.get(key) or '')
        if want and got and got != want:
            return _refuse(f'任务 #{task_id} 的 {key} 是 {got}，与停放的 {want} 不一致')
    return None
