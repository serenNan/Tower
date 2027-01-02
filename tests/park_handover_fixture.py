"""短交接测试的共用夹具：停放任务、旧 pane 证据、写一条真实形状的助手回合。"""
import json, tempfile, time
from pathlib import Path

NOW = time.mktime(time.strptime('2026-11-12T12:00', '%Y-%m-%dT%H:%M'))


def task(**over):
    p = {'at': '2026-11-12T04:00', 'waiting_on': '用户', 'waiting_for': '拍方案', 'next_step': '改完重跑',
         'remind_after_days': 3, 'runtime': 'claude', 'session': 'sess-0001-abcd', 'model': 'opus', 'effort': 'medium',
         'cwd': '/repo/wt', 'worktree': '', 'old_pane': 'w1:p1'}
    p.update(over.pop('parked', {}))
    return dict({'id': 'A', 'title': '等拍方案', 'state': 'parked', 'pane': '', 'space': 'w1', 'parked': p}, **over)


def agent(status='idle', **over):
    """旧 pane 的实时状态 + 记录里取到的子任务/后台任务/审批证据；None 表示取不到（要判 A）。"""
    return dict({'status': status, 'subtasks': 0, 'async': False, 'approval': False}, **over)


def turn(path, text, ts='2026-11-12T03:00:00.000Z'):
    """写一条真实的助手回合进记录文件（资格证据从记录里读，不看 board-status 的 awaiting 字段）。"""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({'type': 'assistant', 'timestamp': ts, 'message': {
        'role': 'assistant', 'content': [{'type': 'text', 'text': text}]}}) + '\n', encoding='utf-8')
    return str(path)


TMP = Path(tempfile.mkdtemp(prefix='ph-test-'))
RECORD = {'session_id': 'sess-0001-abcd', 'transcript': turn(TMP / 'turn.jsonl', 'AWAITING:\n1. 你拍：方案 C 行不行')}
