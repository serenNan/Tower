"""总管发起的停放：会话交完交接书就由发起人自己确认，并在发起人的窗口里接着关窗、放号。

为什么拆两半：
- 确认回执由 `park_submit._auto_confirm` 在子会话提交成功后直接写（子会话交完就该结束，不该等人）；
- 关窗/放号必须在**别的窗口**里跑，子会话自己关不了自己。所以发起时由 total 自己的窗口
  （`park_start.py` 那台）起一个后台等待进程，等回执落盘后照常跑 `continue`。
网页按钮（用户发起）不进这里：`initiated_by` 是 user，照旧等上级/用户确认。
"""
import os
import subprocess
import sys
import time

import tower_plugins.parking.park_store as ps

DONE = ('parked', 'restored', 'interrupted')
WAIT_TIMEOUT = 6 * 3600


def initiator(meta):
    """发起人 -> {'kind','session','name','pane'}；没记录时按网页按钮（用户）算。"""
    got = (meta or {}).get('initiated_by')
    got = dict(got) if isinstance(got, dict) else {}
    return dict(got, kind=str(got.get('kind') or 'user'))


def receipt(meta):
    """能自动确认就给回执，否则 None。

    by/kind 必须正好是 `park_confirmation.verified` 期望的那一对：有上级时 by=上级会话、kind=manager；
    这条线没有上级时它期望 by/kind 都是 user（用户身份），照同一个判据写，别自造第三种。
    """
    who = initiator(meta)
    parent = str(((meta or {}).get('origin') or {}).get('parent_session') or '')
    if who['kind'] != 'manager' or not str(who.get('session') or '').strip():
        return None
    if not parent:
        return {'by': 'user', 'kind': 'user'}
    if str(who['session']) != parent:
        return None  # 发起人不是这条线解析出来的上级：不代他确认
    return {'by': parent, 'kind': 'manager'}


def confirmed(park_id):
    """这条作业是否已有现成的确认回执（等待进程据此决定继续）。"""
    job = ps.read_job(park_id)
    return bool(job.get('confirmation')) and job.get('status') not in DONE


def wait(park_id, timeout=None, step=5.0):
    """等会话把交接书交上来（回执落盘）-> True；超时或作业已结束 -> False。"""
    deadline = time.time() + (WAIT_TIMEOUT if timeout is None else timeout)
    while time.time() < deadline:
        job = ps.read_job(park_id)
        if job.get('confirmation'):
            return True
        if job.get('status') in DONE:
            return False
        time.sleep(step)
    return False


def _popen(argv, env):  # 测试替换点：绝不真起后台进程
    return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, env=env, start_new_session=True)


def own_window(who):
    """当前窗口是不是这个发起人的窗口（关窗/放号的 continue 只能在这里跑）。"""
    pane = os.environ.get('HERDR_PANE_ID') or ''
    if not pane:
        return False, '不在会话窗口里（读不到 HERDR_PANE_ID），没人在后台关窗放号，需手工跑 continue'
    import tower_app.features.sessions.session_live as park_live
    live = str(park_live.pane_agent(pane).get('session') or '')
    if str(who.get('session') or '') and live != str(who['session']):
        return False, '这个窗口不是发起停放的会话，关窗/放号要在它自己窗口里跑，需手工跑 continue'
    return True, ''


def spawn(park_id):
    """在**当前窗口**（必须是发起人自己的窗口）起后台 waiting continue。

    不伪造窗口身份：环境原样继承，continue 里的上级校验照旧生效——在别人的窗口里跑就会被拒，
    这正是想要的（谁发起谁收尾）。起不来如实报错，不把「已确认」说成「已停好」。
    """
    import tower_plugins.parking.park_submit as park_submit
    ok, why = own_window(initiator(ps.load(park_id)[0]))
    if not ok:
        return False, why
    argv = [sys.executable, str(park_submit.receipt_cli()), 'continue', '--park-id', park_id, '--wait']
    try:
        _popen(argv, os.environ.copy())
    except OSError as exc:
        return False, f'后台等待进程没起来（{exc}），需手工跑 continue'
    return True, ''
