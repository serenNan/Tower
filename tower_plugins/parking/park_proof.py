"""正常关窗停放的取证：停放当刻落一份可复核的快照，关窗后只比这份证据，不靠 live 状态猜。"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import tower_plugins.parking.park_handover as ph
import tower_plugins.parking.park_panes as park_panes
import tower_plugins.parking.park_record as rec
from tower_plugins.parking.park_panes import pane_gone, pane_live  # noqa: F401  采集与判定共用同一份 pane 实况

SCAN_LIMIT = rec.SCAN_LIMIT
fingerprint = rec.fingerprint
record_for = ph.record_for
QUIET = ('idle', 'done')
SHA = re.compile(r'[0-9a-f]{64}')
ANCHOR_KEYS = ('pane', 'cwd', 'runtime', 'session', 'terminal')
TASKS_PY = Path(__file__).resolve().parents[2] / 'tower_app/tasks.py'


def lifecycle(path, limit=None):
    """全文件流式扫后台/异步任务生命周期；默认用本模块的 SCAN_LIMIT（调用时读，便于调参）。"""
    return rec.lifecycle(path, limit=SCAN_LIMIT if limit is None else limit)


def _sha(text):
    return hashlib.sha256(str(text or '').encode('utf-8')).hexdigest()


def anchor_of(parked):
    """台账里记的原始身份 -> dict；缺项留空串，由 schema/identity 判 A。"""
    parked = parked or {}
    return {'pane': parked.get('old_pane') or '', 'cwd': parked.get('cwd') or '',
            'runtime': parked.get('runtime') or '', 'session': parked.get('session') or '',
            'terminal': parked.get('terminal') or ''}


def identity_problem(parked):
    """台账与 proof 的身份锚点必须逐项相等 -> '' 或不符的说明。"""
    proof = (parked or {}).get('proof')
    if not isinstance(proof, dict):
        return '停放记录里没有身份锚点（没留证据）'
    got, want = proof.get('anchor'), anchor_of(parked)
    if not isinstance(got, dict):
        return '停放记录里没有身份锚点（没留证据）'
    bad = [k for k in want if str(got.get(k) or '') != str(want[k])]
    return '身份锚点与台账不一致：' + '、'.join(bad) if bad else ''


def live_anchor(pane, herdr=None):
    """pane -> (anchor, status, why)。只从 herdr 实况取五要素，不参考台账（台账可以是稀疏的）。"""
    pane = str(pane or '')
    panes, why = pane_live(pane, herdr)
    if panes is None:
        return {}, '', why
    row = next((p for p in panes if p.get('pane_id') == pane), None)
    if row is None:  # 工作区在、这个 pane 不在：不是「关掉了」的场景，这里就是取不到
        return {}, '', f'窗口 {pane} 不在 herdr 实况里，取不到原始身份'
    anchor = {'pane': str(row.get('pane_id') or ''), 'cwd': str(row.get('cwd') or ''),
              'runtime': str(row.get('agent') or ''),
              'session': str((row.get('agent_session') or {}).get('value') or ''),
              'terminal': str(row.get('terminal_id') or '')}
    bad = [k for k in ANCHOR_KEYS if not anchor[k]]
    if bad:
        return {}, '', '实况里取不到 ' + '、'.join(bad) + '，不能确认是哪一个会话'
    return anchor, str(row.get('agent_status') or ''), ''


def live_identity(parked):
    """-> (anchor, status, why)。anchor 只从 herdr 实时列表取，台账里非空的身份必须与它相符。"""
    anchor, status, why = live_anchor((parked or {}).get('old_pane'))
    if why:
        return {}, '', why
    want = anchor_of(parked)
    bad = [k for k in ANCHOR_KEYS if want.get(k) and str(want[k]) != anchor[k]]
    if bad:
        return {}, '', '实况身份与台账不符（' + '、'.join(bad) + '），取不到可信的原始身份'
    return anchor, status, ''


def _scanned(parked, status, now, missing):
    """扫一次会话记录 -> 证据位（含指纹）并把缺项补进 missing。读前读后指纹不一致就不算读到。"""
    record, path = record_for(parked), str(record_for(parked).get('transcript') or '')
    before = fingerprint(path) if path else None
    life = lifecycle(path, limit=SCAN_LIMIT) if path else None
    after = fingerprint(path) if path else None
    stable = bool(before) and before == after
    if not stable:
        missing.append('transcript')
    launched, done = life if life else (set(), set())
    async_ = None if life is None else (bool(launched - done) or bool(rec.subagents_running(path, now)))
    if async_ is None:
        missing.append('async')
    pending = rec.pending_subtasks(record) if stable else None
    if pending is None:
        missing.append('pending')
    approval = ph.approval_evidence(record, status) if stable else None
    if approval is None:
        missing.append('approval')
    return {'path': path, 'session': rec.transcript_uuid(parked.get('session')),
            'fingerprint': before if stable else None,
            'text': rec.final_turn(record)[0] if stable else '',
            'async': async_, 'pending': pending, 'approval': approval}


def collect(parked, snap=None, status='', now=None):
    """停放当刻采一份证据。任一项取不到就记进 missing，调用方据此判 A。

    status 入参只为兼容旧调用：真实状态只认 herdr 实况，入参永远不能当证据。
    """
    parked, missing, now = parked or {}, [], time.time() if now is None else now
    anchor, status, why = live_identity(parked)  # 入参不可信：状态必须是 live 采到的
    if why:
        missing.append('anchor')
    # 身份一律以 live 为准：真实台账里 session 常为空、也没有 cwd/terminal，凭台账去查记录一定查不到
    parked = dict(parked, **anchor) if anchor else parked
    if status not in QUIET:
        missing.append('status')
    if not snap:
        missing.append('git')
    got = _scanned(parked, status, now, missing)
    fp = got['fingerprint']
    proof = {'at': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now)),
             'anchor': anchor, 'status': status,
             'transcript': {'path': got['path'], 'session': got['session'], 'size': fp['size'],
                            'mtime': fp['mtime'], 'sha256': fp['sha256']} if fp else None,
             'final_turn_sha': _sha(got['text']) if got['text'] else '',
             'pending': got['pending'], 'async': got['async'], 'approval': got['approval'],
             'git': snap or {}, 'missing': missing,
             'collected': '' if not missing else '缺少：' + '、'.join(missing)}
    return proof


def schema_problem(proof):
    """proof 的完整 schema 校验 -> '' 或问题说明。字段缺失/空白一律不算有效证据。"""
    if not isinstance(proof, dict) or not proof:
        return '停放时没留证据（旧记录不迁移），不能确认停稳'
    if not isinstance(proof.get('missing'), list):
        return '证据里没有漏项清单，无法判断采集是否完整'
    if not isinstance(proof.get('collected'), str):
        return '证据里的采集结论无效，无法判断采集是否完整'
    if proof.get('collected'):
        return '停放时证据不全：' + str(proof.get('collected'))
    if str(proof.get('status') or '') not in QUIET:
        return '停放时会话状态是 ' + (str(proof.get('status') or '') or '取不到') + '，不能确认在等你'
    if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', str(proof.get('at') or '')):
        return '证据里没有可信的采集时刻，不能确认证据属于这一次停放'
    anchor = proof.get('anchor')
    if not isinstance(anchor, dict):
        return '证据里没有身份锚点，不能确认是哪一个会话'
    bad = [k for k in ANCHOR_KEYS if not str(anchor.get(k) or '')]
    if bad:
        return '证据里的身份锚点不全（缺 ' + '、'.join(bad) + '），不能确认是哪一个会话'
    tr = proof.get('transcript')
    if not isinstance(tr, dict):
        return '证据里没有原会话记录指纹，不能确认记录未变'
    need = {'path': str, 'session': str, 'size': int, 'mtime': int}
    for k, kind in need.items():
        if not isinstance(tr.get(k), kind) or (kind is int and tr[k] <= 0):
            return f'证据里的原会话记录指纹不完整（{k}）'
    if not SHA.fullmatch(str(tr.get('sha256') or '')):
        return '证据里的原会话记录指纹无效'
    for key in ('async', 'pending', 'approval'):
        if key not in proof or proof[key] is None:
            return f'证据里缺 {key} 项，不能确认当时没在跑'
    if not isinstance(proof.get('git'), dict) or not proof['git']:
        return '证据里没有原目录快照，不能确认停稳'
    if not SHA.fullmatch(str(proof.get('final_turn_sha') or '')):
        return '证据里没有最后一轮内容的指纹，不能确认记录未变'
    return ''


def _a(reason):
    return {'verdict': 'A', 'reason': reason}


def _gate_parked(parked, proof):
    """关窗回执与「当时确实停稳」的判据 -> A 的理由 | None。"""
    if str(parked.get('close') or '') != 'closed':
        why = str(parked.get('close_error') or '') or '关闭结果没回填'
        return f'窗口关闭未确认（{why}），不能换会话'
    if not str(parked.get('closed_at') or ''):
        return '关闭结果没有关闭时刻，证据不完整，不能换会话'
    bad = identity_problem(parked)
    if bad:
        return bad
    if proof.get('async'):
        return '原会话还有在跑的后台任务或异步子任务，不能换会话'
    if proof.get('pending') is None:
        return '取不到原会话未完成工具的清单，不能确认没在跑'
    if proof.get('pending'):
        return f'还有 {proof["pending"]} 个未完成的工具调用（可能是在跑的子任务）'
    if proof.get('approval') is None:
        return '取不到审批弹窗证据，不能确认没卡在确认框'
    if proof.get('approval'):
        return '会话停在审批或提问弹窗前，不能换会话'
    return None


def _gate_record(proof, record, snap):
    """记录本身必须还是停放时那一份，且末轮仍是在等你 -> A 的理由 | None。"""
    record, bad = _record_for_proof(proof, record)
    if bad:
        return bad
    if not proof.get('git') or proof['git'] != snap:
        return '原目录快照（HEAD/未提交/未合）与停放时不一致，不能确认停稳'
    text, _, after = rec.final_turn(record)
    if not text:
        return '取不到原会话最后一轮的助手回复，证据不足'
    if after:
        return f'最后一轮助手回复之后原会话还有{after}，旧证据不再代表在等你'
    if proof.get('final_turn_sha') and _sha(text) != proof['final_turn_sha']:
        return '原会话最后一轮内容在停放后有变化，旧证据不再代表在等你'
    return None


def gate(parked, record, snap, now=None):
    """关窗后只认 proof -> (A 的理由 | None, 据此确定的记录)。

    成立时返回 (None, 记录)；第二个返回值是核过指纹的那份记录——关窗后 board-status
    可能已经没了，只有 proof 里记的路径可查。
    """
    proof = (parked or {}).get('proof')
    bad = schema_problem(proof) or _gate_parked(parked, proof) or _gate_record(proof, record, snap)
    if bad:
        return _a(bad), None
    return None, _record_for_proof(proof, record)[0]


def _record_for_proof(proof, record):
    """-> (要用的记录, 问题说明)。记录必须还是停放时那一个：路径、会话、内容指纹都没变。"""
    tr = proof.get('transcript')
    if not isinstance(tr, dict) or not tr.get('path'):
        return None, '停放时没拿到原会话记录，不能确认停稳'
    if rec.transcript_uuid((proof.get('anchor') or {}).get('session')) != str(tr.get('session') or ''):
        return None, '原会话记录不属于这个会话，不能用旧证据'
    given = str((record or {}).get('session_id') or '')
    if given and given != str(tr.get('session') or ''):  # 调用方拿来的记录不属于这个会话
        return None, '传进来的原会话记录不属于这个会话，不能用旧证据'
    found = str((record or {}).get('transcript') or '')
    if found and found != str(tr['path']):
        return None, '原会话记录路径与停放时不一致（记录被换过），不能用旧证据'
    now_fp = fingerprint(tr['path'])
    if not now_fp or (now_fp['size'], now_fp['sha256']) != (tr.get('size'), tr.get('sha256')):
        return None, '原会话记录在停放后又有变化，旧证据不再代表在等你'
    # 关窗后 board-status 可能已经没了，这时只有 proof 记的路径可查；内容指纹已经核过，指的就是同一份记录
    return {'session_id': str(tr['session']), 'transcript': str(tr['path'])}, ''


def proof_file(parked, snap, status, now=None):
    """采集并落一个临时证明文件 -> 路径（交给 tasks.py park --proof-file）。"""
    import tempfile
    proof = collect(parked, snap, status, now)
    fd, path = tempfile.mkstemp(prefix='park-proof-', suffix='.json')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(proof, f, ensure_ascii=False)
    return path, proof
