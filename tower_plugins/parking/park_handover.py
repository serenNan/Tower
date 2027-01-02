"""停放线的 B 资格判据与建议门槛：只用可取证来源，取不到一律判 A（不伪造 idle）。"""
import json
import os
import re
import subprocess
import time

import board_status
import tower_app.features.web.chat.mirror_awaiting as mirror_awaiting
import tower_app.features.web.home.mirror_priority as prio
import tower_app.features.web.core.mirror_transcript as mt
import tower_plugins.parking.park_brief as park_brief
import tower_plugins.parking.park_record as rec
from tower_plugins.parking.park_brief import acked, build, handover_dir, last_tokens, new_marker, wait_acked, write  # noqa: F401
from tower_plugins.parking.park_record import async_running, final_turn, local_epoch, pending_subtasks, tail_text as tail, ts_epoch

THRESHOLD_HOURS, THRESHOLD_TOKENS = 6, 100_000  # 试运行建议值：只提示，不阻断、不改默认
QUIET = ('idle', 'done')
AUTO_MARK = '自动停放'
ASK_TOOLS = re.compile(r'AskUserQuestion|ExitPlanMode|request_approval', re.I)


def status(parked):
    """停放记录 -> 会话的 board-status：身份取 parked.session（真实台账形状），读不到返回 {}。"""
    sid = rec.transcript_uuid((parked or {}).get('session'))
    if not sid:
        return {}
    try:
        return json.loads((board_status.status_dir() / (sid + '.json')).read_text(encoding='utf-8'))
    except (OSError, ValueError, AttributeError):
        return {}


def record_for(parked):
    """停放记录 -> 取证用的会话记录 {session_id, transcript}：状态文件优先，其次按会话路径反查。"""
    parked = parked or {}
    st, sid = status(parked), rec.transcript_uuid(parked.get('session'))
    path = str(st.get('transcript') or '')
    if not path:
        try:
            path = mt.transcript_path({'sid': sid, 'agent': parked.get('runtime')}) or ''
        except (OSError, ValueError, RuntimeError):
            path = ''
    if not path and str(parked.get('session') or '').endswith('.jsonl'):
        path = str(parked['session'])
    return {'session_id': sid, 'transcript': path or ''}


def approval_evidence(record, state=''):
    """审批/提问弹窗证据：blocked、记录里未完成的提问类工具调用、最后一轮里的审批问句。

    返回 True/False/None（None＝记录读不到，不能当成「没有弹窗」）。
    """
    if state == 'blocked':
        return True
    got = rec.rows(str((record or {}).get('transcript') or ''))
    if got is None:
        return None
    done, open_asks = set(), []
    for row in got:
        for b in rec._blocks(row):
            if b.get('type') == 'tool_use' and b.get('id'):
                if ASK_TOOLS.search(str(b.get('name') or '')):
                    open_asks.append(b['id'])
            elif b.get('type') == 'tool_result' and b.get('tool_use_id'):
                done.add(b['tool_use_id'])
    if [x for x in open_asks if x not in done]:
        return True
    return bool(rec.APPROVAL.search(rec.final_turn(record)[0] or ''))


def git_snapshot(cwd, run=None):
    """-> {head, dirty, unmerged}。任一条 git 命令失败或超时都返回 {}（证据缺失，判 A）。"""
    run = run or subprocess.run

    def out(*args):
        """成功返回 stdout；失败返回 None（不能拿空串冒充「clean / 已合」）。"""
        r = run(['git', '-C', cwd, *args], capture_output=True, text=True, timeout=5)
        return r.stdout if r.returncode == 0 else None

    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return {}
    try:
        head = (out('rev-parse', 'HEAD') or '').strip()
        if not re.fullmatch(r'[0-9a-f]{7,40}', head):
            return {}
        status_out, log = out('status', '--porcelain'), out('log', '--oneline', 'main..HEAD')
        if status_out is None or log is None:
            return {}
        return {'head': head, 'dirty': len([x for x in status_out.splitlines() if x.strip()]),
                'unmerged': len([x for x in log.splitlines() if x.strip()])}
    except (OSError, subprocess.SubprocessError):
        return {}


def _running_blocker(agent):
    """原会话还在安静态时，取不到或看到未完成的工具/后台/审批证据 -> 理由；都没有返回 None。"""
    if agent.get('subtasks') is None:
        return '取不到原会话未完成工具的清单，不能确认没在跑'
    if agent.get('subtasks'):
        return f'还有 {agent["subtasks"]} 个未完成的工具调用（可能是在跑的子任务）'
    # 异步子任务和后台命令一派出就立刻回 tool_result，上面的未配对计数看不出它们还在跑
    if 'async' not in agent:
        return '取不到原会话后台任务/异步子任务的证据，不能确认已经跑完'
    if agent.get('async') is None:
        return '原会话记录不完整或读不到，不能确认后台任务已经跑完'
    if agent.get('async'):
        return '原会话还有在跑的后台任务或异步子任务，不能换会话'
    if agent.get('approval') is None:
        return '取不到审批弹窗证据，不能确认没卡在确认框'
    if agent.get('approval'):
        return '会话停在审批或提问弹窗前，不能换会话'
    return None


def _final_turn_verdict(p, record, snap, quiet, proof_anchor):
    """会话身份、目录快照、最后一轮回复都核过之后，判最后一轮是不是在等用户。"""
    sid = str(p.get('session') or '')
    if not rec.transcript_uuid(sid) or str(record.get('session_id') or '') != rec.transcript_uuid(sid):
        return _a('最后一轮记录不属于这个会话（找不到或对不上），不能用旧证据')
    if not quiet and str(p.get('session') or '') != str(proof_anchor.get('session') or ''):
        return _a('台账会话与停放时的身份锚点不一致，不能用旧证据')
    if not snap:
        return _a('取不到目录快照（HEAD/未提交/未合），不能确认停稳')
    if snap.get('dirty'):
        return _a(f'有 {snap["dirty"]} 处未提交改动')
    if snap.get('unmerged'):
        return _a(f'有 {snap["unmerged"]} 个未合提交')
    text, _, after = rec.final_turn(record)
    if not text:
        return _a('取不到原会话最后一轮的助手回复，证据不足')
    if after:
        return _a(f'最后一轮助手回复之后原会话还有{after}，旧证据不再代表在等你')
    manual = str(p.get('waiting_on') or '') == '用户' and not re.search(AUTO_MARK, str(p.get('waiting_for') or ''))
    mine = [x for x in _awaiting_items(text)
            if not mirror_awaiting.is_other(x) and any(a['who'] == 'you' for a in prio.parse_aw(x))]
    if mine:
        return {'verdict': 'B', 'reason': '最后一轮在等你拍：' + mine[0][:60]}
    if manual and str(p.get('waiting_for') or '').strip():
        return {'verdict': 'B', 'reason': '停放时登记在等用户：' + str(p['waiting_for'])[:50]}
    return _a('最后一轮没有在等你拍板的条目')


def verdict(task, agent, record, snap):
    """-> {'verdict': 'A'|'B', 'reason': str}。只有「同一套证据都成立」才 B，其余一律保守 A。

    窗口还在时走 live 判据（原有行为）；窗口已关、状态取不到时改走 parked.proof，
    只比停放当刻留下的证据，不把「查不到」当成 idle。
    """
    import tower_plugins.parking.park_proof as pp
    p, agent, record = task.get('parked') or {}, agent or {}, record or {}
    state = str(agent.get('status') or '')
    if AUTO_MARK in str(p.get('waiting_for') or ''):
        return _a('这是自动停放写的机器标记，不算在等你')
    quiet, proof_anchor = state in QUIET, ((p.get('proof') or {}).get('anchor') or {})
    if not quiet:  # 旧 pane 已关、取不到状态时这里是空串 → 不能当成 idle，只认停放时的 proof
        closed, proof_record = pp.gate(p, record, snap)
        if closed:  # 关窗后的理由要带上当时的 live 状态，否则排查时看不出是哪一种
            return _a((f'会话状态是 {state}，不能确认在等你；' if state else '') + closed['reason'])
        record = proof_record
    else:
        blocker = _running_blocker(agent)
        if blocker:
            return _a(blocker)
    return _final_turn_verdict(p, record, snap, quiet, proof_anchor)


def _a(reason):
    return {'verdict': 'A', 'reason': reason}


def _awaiting_items(text):
    """助手文本里的 AWAITING 条目 -> 列表。"""
    try:
        return [x for x in (board_status.parse_awaiting(text) or []) if str(x).strip()]
    except (AttributeError, TypeError):
        return []


def _hours(p, now):
    at = rec.local_epoch((p or {}).get('at'))
    return None if at is None else max(0.0, (now - at) / 3600)


def hints(task, tokens, now):
    """建议门槛：只用于提示，不阻断、不改默认。"""
    p, out = task.get('parked') or {}, []
    hours = _hours(p, now)
    if hours is not None and hours < THRESHOLD_HOURS:
        out.append(f'停放 {hours:.1f} 小时，不足建议值 {THRESHOLD_HOURS} 小时（只提示，不阻断）')
    if tokens is not None and tokens < THRESHOLD_TOKENS:
        out.append(f'末次请求约 {tokens // 1000}k，低于建议值 {THRESHOLD_TOKENS // 1000}k（只提示，不阻断）')
    return out


_SNAP = {}


def cached_snapshot(cwd, ttl=30):
    """同一目录的 git 快照在 ttl 秒内复用，避免列表/恢复反复起 git。"""
    key, now = os.path.realpath(str(cwd or '')), time.monotonic()
    hit = _SNAP.get(key)
    if hit and now - hit[0] < ttl:
        return hit[1]
    snap = git_snapshot(cwd)
    _SNAP[key] = (now, snap)
    return snap
