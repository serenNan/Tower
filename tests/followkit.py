"""Git 面板「跟随会话」用例的搭架子：真 git 仓库 + 按时间写的 Claude 会话记录。"""
import json
import os
import subprocess
from datetime import datetime, timezone


def git(cwd, *args, at=None):
    env = {**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
           'GIT_COMMITTER_EMAIL': 't@t', 'GIT_CONFIG_GLOBAL': '/dev/null'}
    if at is not None:
        env.update(GIT_AUTHOR_DATE=f'{int(at)} +0000', GIT_COMMITTER_DATE=f'{int(at)} +0000')
    r = subprocess.run(['git', *args], cwd=cwd, env=env, capture_output=True, text=True)
    if r.returncode:
        raise AssertionError(f"git {args}: {r.stderr}")
    return r.stdout.strip()


def commit(cwd, files, subject, at):
    for name, text in files.items():
        full = os.path.join(cwd, name)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(text)
        git(cwd, 'add', name)
    git(cwd, 'commit', '-q', '-m', subject, at=at)
    return git(cwd, 'rev-parse', 'HEAD')


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


class Transcript:
    """按时间追加会话记录；形状与真实 Claude 记录一致（进出事件没有时间戳）。"""

    def __init__(self, path, cwd):
        self.path, self.cwd, self.n = str(path), str(cwd), 0
        open(self.path, 'w').close()

    def raw(self, row):
        with open(self.path, 'a') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')

    def tool(self, at, name, inp, took=1, error=False):
        tid = self.ask(at, name, inp)
        self.answer(at + took, tid, error)
        return tid

    def ask(self, at, name, inp):
        """只发出调用，还没有结果。"""
        self.n += 1
        tid = f'toolu_{self.n:04d}'
        self.raw({'cwd': self.cwd, 'isSidechain': False, 'type': 'assistant', 'timestamp': stamp(at), 'message': {
            'role': 'assistant', 'content': [{'type': 'tool_use', 'id': tid, 'name': name, 'input': inp}]}})
        return tid

    def answer(self, at, tid, error=False):
        self.raw({'cwd': self.cwd, 'isSidechain': False, 'type': 'user', 'timestamp': stamp(at), 'message': {
            'role': 'user', 'content': [{'type': 'tool_result', 'tool_use_id': tid, 'content': 'ok',
                                         **({'is_error': True} if error else {})}]}})

    def bash(self, at, command, **kw):
        return self.tool(at, 'Bash', {'command': command}, **kw)

    def said(self, at, text):
        self.raw({'cwd': self.cwd, 'type': 'user', 'timestamp': stamp(at), 'message': {'role': 'user', 'content': text}})

    def enter(self, tree, branch, base, repo):
        self.raw({'type': 'worktree-state', 'worktreeSession': {
            'originalCwd': str(repo), 'worktreePath': str(tree), 'worktreeName': os.path.basename(str(tree)),
            'worktreeBranch': branch, 'originalBranch': 'main', 'originalHeadCommit': base}, 'sessionId': 's'})

    def leave(self):
        self.raw({'type': 'worktree-state', 'worktreeSession': None, 'sessionId': 's'})
