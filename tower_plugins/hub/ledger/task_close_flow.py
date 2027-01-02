"""固定公司→个人行→台账→pane；run 在台账锁内只写 closed 与 receipt，finish 在锁释放后做 TG/pin/pane。"""
import json
import os
import subprocess
import sys

from tower_app import local_config
from tower_plugins.hub.ledger.task_close_protocol import CODE_ROOT, PROTOCOL, SCRIPTS

ORDER = ('公司', 'Markdown', 'tasks', 'herdr')
# 已知旧版（含 Chrome 的五步）仅用于映射历史进度，不参与执行。
ORDER_LEGACY = ORDER + ('Chrome',)
ERRORS = (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, ImportError, subprocess.SubprocessError)


def progress_done(done):
    """已知序列的完整前缀 → 映射为四步；乱序/未知/重复/过长一律拒绝。"""
    if not isinstance(done, list) or not all(isinstance(x, str) for x in done):
        raise ValueError('关闭进度不是固定前缀，拒绝续做')
    for known in (ORDER, ORDER_LEGACY):
        if len(done) <= len(known) and done == list(known[:len(done)]):
            return list(ORDER[:len(done)])
    raise ValueError('关闭进度不是固定前缀，拒绝续做')


class CloseFlow:
    def __init__(self, api, root, ledger, task, manifest, display):
        self.api, self.root, self.ledger = api, root, ledger
        self.task, self.manifest, self.display = task, manifest, display
        self.identity = sys.modules['tower_plugins.hub.closeout.close_line_identity']
        self.steps = sys.modules['tower_plugins.hub.closeout.close_line_steps']

    def save(self):
        self.api._save(self.api._tasks_file(), self.ledger)

    def run(self, progress):
        """直接调用的全流程：锁内段 + 锁外段；协议入口改为锁内只跑 run_locked。"""
        return self.run_locked(progress) or self.finish(progress)

    def run_locked(self, progress):
        """台账锁内：公司、关闭状态落盘；全部成功返回 None，交 finish 在锁外续做。"""
        done = progress['done']
        if progress_done(done) != done:
            # 旧版五步前缀 → 四步，映射后回写，后续按四步续做。
            progress['done'] = done = progress_done(done)
            self.save()
        # 新收尾凭据独立于历史 Markdown 步骤，旧进度也必须补做。
        if not progress.get('finish_receipt'):
            try:
                from tower_plugins.hub.ledger.task_close_finish import run
                run(self.root, self.ledger, self.task, self.manifest, self.save)
                progress['finish_receipt'] = True
                self.save()
            except ERRORS as exc:
                self.save()
                return dict(protocol=PROTOCOL, complete=False, exit_code=4, identity=self.identity.bound(self.task),
                            done=list(done), pending=['授权收尾', *ORDER[len(done):]], error=f'授权收尾：{exc}')
        for index in range(len(done), 2):
            try:
                (self.company, self.markdown)[index]()
                done.append(ORDER[index])
                self.save()
            except ERRORS as exc:
                self.save()
                return self.failure(index, done, exc)
        if 'tasks' not in done:
            try:
                self.closed()
            except ERRORS as exc:
                self.save()
                return self.failure(2, done, exc)
        return None  # 锁内到此为止；TG 话题、pin、pane 交 finish 在释放台账锁后做

    def failure(self, index, done, exc):
        return dict(protocol=PROTOCOL, complete=False, exit_code=4, identity=self.identity.bound(self.task),
                    done=list(done), pending=list(ORDER[len(done):]), error=f'{ORDER[index]}：{exc}')

    def persist(self, change):
        """锁已释放，短暂重取台账锁，把一次状态变化写到最新台账里的这一行。"""
        keys = ('id', 'pane', 'created')

        def mutate(data):
            hits = [t for t in data['tasks'] if all(t.get(k) == self.task.get(k) for k in keys)]
            if len(hits) != 1:
                raise RuntimeError('台账里找不到唯一的关线目标')
            change(hits[0])
        self.api._with_lock(mutate)

    def mark_done(self, name):
        def change(task):
            done = task['close_line']['done']
            if name not in done:
                done.append(name)
        self.persist(change)

    def finish(self, progress):
        """台账锁已释放：删 TG 话题、置顶刷新、关 pane；失败不回滚 closed，只回 pending 等重试。"""
        done = progress['done']
        for name, operation in (('tasks', self.after_closed), ('herdr', self.pane)):
            if name in done:
                continue
            try:
                operation()
                self.mark_done(name)
                done.append(name)
            except ERRORS as exc:
                return self.failure(ORDER.index(name), done, exc)
        return dict(protocol=PROTOCOL, complete=True, exit_code=0, identity=self.identity.bound(self.task),
                    done=list(done), pending=[])

    def company(self):
        script = local_config.private_dir() / 'scripts/company_page.py'
        if not script.exists():
            return  # 没装公司进度：没有公司页可更新
        path = self.root / '.local/companies.md'
        text = path.read_text(encoding='utf-8') if path.exists() else ''
        plan = self.steps.company_plan(self.task, self.ledger['tasks'], text, self.manifest.get('company', {}))
        if plan:
            env = dict(os.environ, TOWER_COMPANIES_FILE=str(path))
            result = subprocess.run([sys.executable, '-B', str(script), *plan],
                                    env=env, capture_output=True, text=True, timeout=30)
            if result.returncode:
                raise RuntimeError(f'公司更新失败：{result.stderr.strip()}')

    def markdown(self):
        # 历史步骤名保留兼容固定前缀；退役 Markdown 不再读写。
        pass

    def closed(self):
        task = self.task
        if task.get('state') != 'closed' or not task['close_line'].get('closed_receipt'):
            if task.get('state') != 'closed':
                task['state'], task['updated'] = 'closed', self.api._now()
                task['outcome'] = self.manifest.get('outcome', 'completed')
                self.api.stages.apply(task, task['updated'], '关闭')
            task['close_line']['closed_receipt'] = True
            self.save()  # closed 与 receipt 同一次持久化，不等 TG/pin 成功。

    def after_closed(self):
        topic = self.task.get('topic')
        if topic:
            if not self.api._delete_topic(topic):
                raise RuntimeError('TG topic pending；未进入 pane')
            self.persist(lambda t: t.__setitem__('topic', ''))
            self.task['topic'] = ''
        self.pin()

    def pin(self):
        # 不运行 hub_board main（会 sync 重入当前锁），不执行 TOWER_PIN_CMD 字符串。
        if os.environ.get('TOWER_PIN_CMD') == '' or not self.api.tg_chat():
            return
        special = set(r'_*[]()~`>#+-=|{}.!')
        ledger = self.api._with_lock(lambda data: data, read_only=True)  # 锁已释放，读最新台账
        rows = sorted((t for t in ledger['tasks'] if t.get('state') in ('running', 'awaiting')),
                      key=self.api.task_ids.task_order)
        lines = [f"#{t['id']} {t.get('title', '')}" for t in rows] or ['当前无会话']
        text = '\n'.join(''.join('\\' + c if c in special else c for c in line) for line in lines)
        env = dict(os.environ, TG_BOARD_STATE=str(self.root / '.local/tg-board.json'),
                   TOWER_TASKS_FILE=self.api._tasks_file())
        lock_path = self.api._pin_lock_path()
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        with open(lock_path, 'a+', encoding='utf-8') as lockf:
            try:
                self.api.fcntl.flock(lockf, self.api.fcntl.LOCK_EX | self.api.fcntl.LOCK_NB)
            except BlockingIOError as exc:
                # 旧 pin 可持 pin 锁再读 tasks；绝不持 tasks 阻塞等 pin。
                raise RuntimeError('pin-refresh.lock busy；释放 tasks 后重试，未进入 pane') from exc
            try:
                result = subprocess.run(['/bin/sh', str(SCRIPTS / 'tg_board.sh')], input=text, env=env,
                                        capture_output=True, text=True, timeout=180)
                if result.returncode:
                    raise RuntimeError('TG pin pending；未进入 pane')
            finally:
                self.api.fcntl.flock(lockf, self.api.fcntl.LOCK_UN)

    def pane(self):
        self.steps.close_pane(self.task)
