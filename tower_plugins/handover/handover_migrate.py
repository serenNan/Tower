"""一键接管的迁移：旧会话的全部位置与状态**原地**继承到新会话，然后才允许关旧窗。

原地继承（而不是删掉重建）是硬要求：编号、创建时刻、象限、阶段流水、Telegram 话题、
置顶位次、分档与等待排序、目标清单、父子关系都是这条线的身份，重建换个 id 就等于换了条线。
所以每一步都是「改字段/换文件名」，且各自独立加锁 —— 任何一步失败就停在那里，可原地重跑。

每一步都幂等：重跑时「已经迁过」判成功（不是「找不到就跳过」），这样 close 失败后的重试
不会把已经迁好的东西再迁一遍或迁丢。
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from tower_app.features.web.core import safe_save
import tower_plugins.handover.handover_owner as owner
import tower_plugins.handover.handover_store as store
from tower_app.plugin_api import Refused

_HERE = Path(__file__).resolve().parents[2]  # 当前这份代码的根（worktree 里就在 worktree）
_STEPS = ('shares', 'reminders', 'bark', 'pins', 'board', 'goals', 'parents', 'ledger', 'hub')


StepFailed = Refused  # 某一步迁不动：链停在这里，可原地重试；与 Refused 同类，外部插件无需 import handover


def _main_repo():
    return Path(str(_HERE).split('/.claude/worktrees/')[0])


def _local(name, env=''):
    """仓库本地文件（.local/<name>）：有环境变量覆盖就用它，否则主仓库下的 .local。"""
    got = os.environ.get(env) if env else ''
    return Path(got) if got else _main_repo() / '.local' / name


def _atomic(path, raw):
    safe_save.write(path, raw)
    return path


# ---------- 台账 ----------

def _tasks_py():
    """优先用当前这份代码里的 tasks.py（worktree 里主树的版本没有 handover-rebind）。"""
    local = _HERE / 'tower_app' / 'tasks.py'
    return local if local.is_file() else _main_repo() / 'tower_app' / 'tasks.py'


def rebind_ledger(job):
    """台账原地换 pane/session；没有编号的线不写台账（返回 not_applicable）。"""
    task = job.get('task') or {}
    if not task.get('id'):
        return {'ok': True, 'not_applicable': True}
    argv = ['handover-rebind', str(task['id']), '--old-pane', str(job['old_pane']),
            '--new-pane', str(job['new_pane']), '--new-session', str(job['new_session'])]
    if job.get('new_runtime'):
        argv += ['--runtime', str(job['new_runtime'])]
    out = subprocess.run([sys.executable, str(_tasks_py()), *argv],
                         capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise StepFailed((out.stderr or out.stdout or 'tasks.py handover-rebind 失败').strip()[:300])
    return {'ok': True}


# ---------- 置顶 ----------

def move_pins(job):
    """置顶顺序原索引替换；旧 pane 没被置顶就什么都不做。"""
    import tower_app.features.web.home.mirror_pins as pins
    got = pins.replace(str(job['old_pane']), str(job['new_pane']))
    return {'ok': True, 'pins': got}


# ---------- 看板分档与等待排序 ----------

def move_board_status(job):
    """分档/等待排序按会话 id 落盘：复制成新 sid 并按原样与修改时间，排序不会因为接管而变。"""
    old_sid, new_sid = str(job.get('old_session') or ''), str(job.get('new_session') or '')
    if not old_sid or not new_sid or old_sid == new_sid:
        return {'ok': True, 'not_applicable': True}
    base = Path(os.environ.get('TOWER_BOARD_STATUS_DIR') or _main_repo() / '.local' / 'board-status')
    src, dst = base / f'{old_sid}.json', base / f'{new_sid}.json'
    if dst.exists():
        return {'ok': True, 'already': True}
    if not src.is_file():
        return {'ok': True, 'missing': True}  # 这条线还没写过状态：没有可继承的，不算失败
    st = src.stat()
    _atomic(dst, src.read_bytes())
    os.utime(dst, (st.st_atime, st.st_mtime))
    return {'ok': True}


# ---------- 目标/进度清单 ----------

def move_goals(job):
    """有编号的线按 line-<id>-<created> 天然继承；无编号线按会话 id 命名，因此原子复制一份。"""
    task = job.get('task') or {}
    old_sid, new_sid = str(job.get('old_session') or ''), str(job.get('new_session') or '')
    if task.get('id') or not old_sid or not new_sid or old_sid == new_sid:
        return {'ok': True, 'not_applicable': True}
    from tower_app.features.web.core import mirror_plugins as plugins
    base = plugins.ask('task.goals_dir', default=None, off=True, safe=True)
    if base is None:
        return {'ok': True, 'not_applicable': True}
    src, dst = base / f'{old_sid}.json', base / f'{new_sid}.json'
    if dst.exists():
        return {'ok': True, 'already': True}
    if not src.is_file():
        return {'ok': True, 'missing': True}
    _atomic(dst, src.read_bytes())
    return {'ok': True}


# ---------- 会话通知开关 ----------

def move_bark(job):
    """沿用接管作业的 bark 步骤名，分别迁移手机和桌面开关。"""
    from tower_app.features.web.core import mirror_plugins
    old_pane, new_pane = str(job['old_pane']), str(job['new_pane'])
    return mirror_plugins.ask(
        'notify.move_pane', old_pane, new_pane,
        default={'ok': True, 'not_applicable': True}, off=True,
    ) or {'ok': True, 'not_applicable': True}


# ---------- 分享链接 ----------

def move_shares(job):
    """发出去的分享链接跟到新会话：放第一步，新会话还接不了（如沙箱守卫没就绪）就停在这，别的都没动。"""
    from tower_app.features.web.core import mirror_plugins
    return mirror_plugins.ask('share.move_session', job, default={'ok': True, 'not_applicable': True}, off=True)


# ---------- 定时提醒 ----------

def move_reminders(job):
    """定时提醒里的 pane 关联原地改到新 pane（行内 `· #<task>` 不动，提醒内容一个字不改）。"""
    import tower_app.features.notify.reminders.mirror_remind_file as rfile
    old_pane, new_pane = str(job['old_pane']), str(job['new_pane'])

    def fn(raw, meta):
        hit = [rec for rec in meta if rec.get('pane') == old_pane]
        for rec in hit:
            rec['pane'] = new_pane
        return raw, meta, len(hit)
    moved = rfile.transact(fn)
    return {'ok': True, 'moved': moved}


# ---------- 父子关系 ----------

def _db_path():
    if os.environ.get('TOWER_AGENT_MESSAGES_DB'):
        return Path(os.environ['TOWER_AGENT_MESSAGES_DB'])
    import tower_app.features.web.chat.mirror_parent as mirror_parent
    return Path(mirror_parent.database_path())


def move_parents(job, anchors=None):
    """父子关系双向迁移：旧窗口作为子方、作为父方（anchor 指向它）都换成新窗口/新会话。

    只改指针，不删关系：重新登记父子会丢掉「谁是谁的上级」这条历史，
    也会让子会话在上报时找不到上级。
    """
    import sqlite3
    old_pane, new_pane = str(job['old_pane']), str(job['new_pane'])
    old_sid, new_sid = str(job.get('old_session') or ''), str(job.get('new_session') or '')
    path = _db_path()
    if not path.is_file():
        return {'ok': True, 'missing': True}
    anchors = anchors or _live_anchors(new_pane)
    db = sqlite3.connect(str(path), timeout=20)
    try:
        with db:
            done = {'child_pane': 0, 'parent_anchor': 0, 'child_session': 0, 'parent_session': 0}
            done['child_pane'] = _rebind_child(db, old_pane, new_pane, old_sid, new_sid, anchors)
            done['parent_anchor'] = _rebind_parents(db, old_pane, new_pane, anchors)
            if old_sid and new_sid and old_sid != new_sid:
                done['child_session'] = db.execute(
                    'UPDATE agent_parents SET child_session=? WHERE child_session=?',
                    (new_sid, old_sid)).rowcount
                done['parent_session'] = db.execute(
                    'UPDATE agent_parents SET parent_session=? WHERE parent_session=?',
                    (new_sid, old_sid)).rowcount
    finally:
        db.close()
    return {'ok': True, **done}


def _live_anchors(pane):
    import tower_app.features.sessions.session_live as park_live
    got = park_live.pane_agent(pane)
    return got if got.get('terminal') else {}


def _merge_anchor(raw, pane, session, anchors):
    """锚点 JSON -> 换成新窗口：pane 必改，session_id 有就给，herdr 现读到的生命周期字段覆盖旧值。"""
    try:
        got = json.loads(raw or '{}')
    except ValueError:
        got = {}
    if not isinstance(got, dict):
        got = {}
    got['pane'] = pane
    if session:
        got['session_id'] = session
    for key, value in (anchors or {}).items():
        if key == 'session':
            got['session_id'] = value
        elif value:
            got[key] = value
    return json.dumps(got, ensure_ascii=False, sort_keys=True)


def _rebind_child(db, old_pane, new_pane, old_sid, new_sid, anchors):
    """旧窗口作为子方：child_pane + child_anchor 换到新窗口（主键就是 child_pane，只能删旧插新）。"""
    row = db.execute('SELECT * FROM agent_pane_parents WHERE child_pane=?', (old_pane,)).fetchone()
    if row is None:
        return 0
    if db.execute('SELECT 1 FROM agent_pane_parents WHERE child_pane=?', (new_pane,)).fetchone():
        db.execute('DELETE FROM agent_pane_parents WHERE child_pane=?', (old_pane,))
        return 1  # 新窗口已经登记过：旧的那条是残留，去掉即可
    keep = dict(zip(('child_pane', 'parent_session', 'child_anchor', 'parent_anchor',
                     'registered_by', 'updated_at', 'invalid_reason'), row))
    child = _merge_anchor(keep['child_anchor'], new_pane, new_sid or old_sid, anchors)
    db.execute('DELETE FROM agent_pane_parents WHERE child_pane=?', (old_pane,))
    db.execute('INSERT INTO agent_pane_parents (child_pane,parent_session,child_anchor,parent_anchor,'
               'registered_by,updated_at,invalid_reason) VALUES (?,?,?,?,?,?,?)',
               (new_pane, keep['parent_session'], child, keep['parent_anchor'],
                keep['registered_by'], store.now(), ''))
    return 1


def _rebind_parents(db, old_pane, new_pane, anchors):
    """旧窗口作为父方：parent_anchor.pane 指它的行全部改成新窗口，并按新窗口锚点重写。"""
    n = 0
    rows = db.execute('SELECT child_pane,parent_anchor FROM agent_pane_parents').fetchall()
    for child, raw in rows:
        try:
            got = json.loads(raw or '{}')
        except ValueError:
            continue
        if not isinstance(got, dict) or got.get('pane') != old_pane:
            continue
        db.execute('UPDATE agent_pane_parents SET parent_anchor=?, updated_at=?, invalid_reason=? '
                   'WHERE child_pane=?',
                   (_merge_anchor(raw, new_pane, '', anchors), store.now(), '', child))
        n += 1
    return n


# ---------- 总管专属 ----------

def note_hub(job):
    """总管接管完成：在 hub-pending.md 顶部插一行，下一步看板能看见接管发生在什么时候。

    幂等键是**接管标识与新旧窗口**，而不是行首时间：重跑隔了几分钟也算同一条，不重复插行。
    """
    task = job.get('task') or {}
    if not task.get('is_hub'):
        return {'ok': True, 'not_applicable': True}
    path = _local('hub-pending.md', 'TOWER_HUB_PENDING')
    stamp = time.strftime('%H:%M')
    key = f'[handover:{str(job["id"])[:8]}]'
    anchor = f'接管完成：旧窗口 {job["old_pane"]} → 新窗口 {job["new_pane"]}'
    line = f'# ✅ {stamp} {anchor} {key}\n'
    old = ''
    try:
        old = path.read_text(encoding='utf-8')
    except OSError:
        old = ''
    if anchor in old or key in old:
        return {'ok': True, 'already': True}
    _atomic(path, (line + old).encode('utf-8'))
    return {'ok': True}


STEPS = {'shares': move_shares, 'pins': move_pins, 'board': move_board_status, 'goals': move_goals, 'bark': move_bark,
         'reminders': move_reminders, 'parents': move_parents, 'ledger': rebind_ledger, 'hub': note_hub}


def steps_for(job):
    """通用步骤，加上管着这条会话的插件要做的。"""
    return {**STEPS, **owner.ask('handover.steps', job, job=job, default={})}


def order(names):
    """通用步骤按固定顺序，插件的排在后面：位置和台账都过去了才换绑。"""
    return [name for name in _STEPS if name in names] + [name for name in names if name not in _STEPS]


def migrate_all(handover_id, steps=None):
    """按顺序跑完全部迁移；任一步失败停在那里（已完成的步骤带 done 标记，可原地重跑）。"""
    with store.operation(handover_id):
        job = store.read_job(handover_id)
        handlers = steps_for(job)
        todo = [name for name in (steps or order(handlers)) if name in handlers]
        done = dict(job.get('migrated') or {})
        store.update_job(handover_id, state=store.MIGRATING)
        store.log('migrate.start', run=handover_id, steps=','.join(todo))
        for name in todo:
            previous = done.get(name) or {}
            if previous.get('ok') and (name != 'bark' or 'desktop' in previous):
                continue
            try:
                got = handlers[name](job)
            except StepFailed as exc:
                store.update_job(handover_id, migrated=done, reason=str(exc))
                store.log('migrate.failed', run=handover_id, step=name, error=str(exc)[:160])
                raise
            except (OSError, ValueError, KeyError) as exc:
                why = f'{name} 迁移失败：{exc}'
                store.update_job(handover_id, migrated=done, reason=why)
                store.log('migrate.failed', run=handover_id, step=name, error=str(exc)[:160])
                raise StepFailed(why) from exc
            done[name] = got if isinstance(got, dict) else {'ok': True}
            store.update_job(handover_id, migrated=done)
            store.log('migrate.step', run=handover_id, step=name, ok=done[name].get('ok'))
        return done
