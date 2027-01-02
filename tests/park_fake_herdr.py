"""跨进程可用的假 herdr，所有状态仅放临时目录。"""
import json
import sys
from pathlib import Path


class FakeHerdrScript:
    """真可执行的假 herdr：状态落 JSON 文件，跨子进程一致。"""

    def __init__(self, path, state):
        self.path, self.state = path, state
        path.write_text('#!/bin/sh\n'
                        f'exec {sys.executable} "{path}.py" "$@"\n', encoding='utf-8')
        path.chmod(0o755)
        Path(str(path) + '.py').write_text(IMPL, encoding='utf-8')

    def panes(self):
        return json.loads(self.state.read_text(encoding='utf-8'))['panes']

    def keys(self):
        """发给终端的按键记录（`agent send-keys` / `pane send-keys` 都算）。"""
        return json.loads(self.state.read_text(encoding='utf-8')).get('keys') or []

    def prompts(self):
        return json.loads(self.state.read_text(encoding='utf-8')).get('prompts') or []


IMPL = '''
import json, os, sys
S = os.environ['FAKE_HERDR_STATE']
argv = sys.argv[1:]
data = json.load(open(S))
def save():
    json.dump(data, open(S, 'w'))

def submit(text):
    """会话真收到这一轮：状态转 working，并按 ACK 语义把 marker 写进新会话自己的 transcript。"""
    data['agent_status'] = 'working'
    for line in (text or '').splitlines():
        if line.strip().startswith('PARK-ACK'):
            row = {'type': 'assistant',
                   'message': {'role': 'assistant',
                               'content': [{'type': 'text', 'text': line.strip()}]}}
            with open(data['transcript'], 'a') as f:
                f.write(json.dumps(row) + chr(10))

def find(target):
    """herdr 的目标既可以是 agent 名也可以是 pane 号。"""
    for p in data['panes']:
        if target in (p['pane_id'], p.get('agent_name')):
            return p
    return None

if argv[:2] == ['pane', 'list']:
    ws = argv[argv.index('--workspace') + 1] if '--workspace' in argv else None
    rows = [p for p in data['panes'] if ws is None or p['pane_id'].startswith(ws + ':')]
    json.dump({'result': {'panes': rows}}, sys.stdout); raise SystemExit(0)
if argv[:2] == ['pane', 'close']:
    data['panes'] = [p for p in data['panes'] if p['pane_id'] != argv[2]]
    save(); json.dump({'result': {}}, sys.stdout); raise SystemExit(0)
if argv[:2] == ['tab', 'create']:
    ws = argv[argv.index('--workspace') + 1]
    n = data['tab_seq'] = data.get('tab_seq', 0) + 1
    pane = {'pane_id': f'{ws}:pNEW{n}', 'tab_id': f'tab{n}', 'agent': '', 'cwd': os.getcwd(),
            'agent_session': {'value': ''}, 'terminal_id': f't{n}'}
    data['panes'].append(pane); save()
    json.dump({'result': {'tab': {'tab_id': f'tab{n}'}, 'root_pane': pane}}, sys.stdout)
    raise SystemExit(0)
if argv[:2] == ['agent', 'start']:
    pane = argv[argv.index('--pane') + 1]
    for p in data['panes']:
        if p['pane_id'] == pane:
            p['agent'] = argv[argv.index('--kind') + 1]
            p['agent_name'] = argv[2]
            # agent_session 起得晚：session_delay 次 agent get 之后才报（真实情况常晚几秒）
            if data.get('session_delay'):
                data['session_delay'] -= 1
                p['agent_session'] = {'value': ''}
            else:
                p['agent_session'] = {'value': 'sess-new.jsonl'}
    save()
    json.dump({'result': {'agent': {'interactive_ready': True, 'pane_id': pane}}}, sys.stdout)
    raise SystemExit(0)
if argv[:2] == ['agent', 'get']:
    p = find(argv[2])
    if not p:
        json.dump({'result': {'agent': None}}, sys.stdout); raise SystemExit(0)
    if data.get('session_delay'):
        data['session_delay'] -= 1
        p['agent_session'] = {'value': ''}
    else:
        p['agent_session'] = {'value': 'sess-new.jsonl'}
    save()
    json.dump({'result': {'agent': {'input_box_pane_id': None,
                                    'agent_session': p['agent_session'],
                                    'agent_status': data.get('agent_status') or 'idle',
                                    'interactive_ready': True,
                                    'pane_id': p['pane_id'],
                                    'name': p.get('agent_name')}}}, sys.stdout)
    raise SystemExit(0)
if argv[:2] == ['agent', 'prompt']:
    data.setdefault('prompts', []).append(argv[2:])
    # 终端现实：文字先落输入框，回车到了才算提交。enters_needed=N 表示 herdr 那一下回车被吞，
    # 还得补按 N 次 Enter；补不满就一直留在框里。默认 0 = 一下就提交成功。
    need = int(data.get('prompt_enters_needed', 0))
    if need:
        data['box'] = argv[3]
        data['prompt_enters_needed'] = need - 1
    else:
        submit(argv[3])
    save()
    # herdr 的 prompt 写完文字就返回成功，回车被吞不会报错——这正是当初漏判的地方
    json.dump({'result': {}}, sys.stdout); raise SystemExit(0)
if argv[:2] == ['agent', 'send-keys']:
    data.setdefault('keys', []).append(argv[2:])
    if data.get('box') and [k.lower() for k in argv[3:]] == ['enter']:
        need = int(data.get('prompt_enters_needed', 0))
        if need:
            data['prompt_enters_needed'] = need - 1
        else:
            text, data['box'] = data.pop('box'), ''
            submit(text)
    save(); json.dump({'result': {}}, sys.stdout); raise SystemExit(0)
if argv[:2] == ['pane', 'read']:
    # herdr pane read 回的是纯文本屏（不是 JSON）：横线夹一个 ❯ 输入行，字还在框里就能读回来
    if data.get('screen_fail'):
        print('pane gone', file=sys.stderr); raise SystemExit(1)
    text = data.get('box') or ''
    if data.get('folded') and text:
        # 多行正文在 Claude/pi 的输入框里只显示粘贴占位，不是明文
        text = '[Pasted text #1 +' + str(max(1, len(text.splitlines()) - 1)) + ' lines]'
    rule = '─' * 40
    sys.stdout.write(rule + chr(10) + '❯ ' + text.replace(chr(10), ' ') + chr(10) + rule + chr(10))
    raise SystemExit(0)
print('假 herdr 不认: ' + ' '.join(argv), file=sys.stderr); raise SystemExit(3)
'''
