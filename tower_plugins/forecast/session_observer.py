"""只读观察：页面只取快照，后台限量读尾并按脱敏证据变化估算。"""
import hashlib
import json
import logging
import os
import threading
import time
from dataclasses import dataclass, replace

from tower_app.features.web.core.mirror_mask import mask
from tower_app import local_config, mcp_identity
from tower_app.features.notify.reminders.mirror_stuck import error_of
from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.features.web.home import mirror_priority, session_state
from tower_plugins.forecast import observer_calibration, observer_metrics, observer_pi, observer_ui
from tower_plugins.forecast.observer_estimate import STAGES, classify, short_text
from tower_plugins.forecast.observer_signals import _signals, find_turn, read_tail, signals, turn_token
from tower_app.features.web.core import mirror_preview, mirror_transcript

LOG = logging.getLogger(__name__)
ESTIMATE_COOLDOWN = 5
PARTIAL_SECONDS = 3
RANK = ('等你点选', '建议关注', '待你指示', '推进中', '后台运行', '等别人', '本轮已停', '空闲')


@dataclass(frozen=True)
class Sample:
    version: tuple
    labels: tuple
    warning: str
    stage: str = ''
    percent: int | None = None
    expires: float = 0
    turn: tuple | None = None
    request: str = '其他'
    updates: tuple = ()
    failures: int = 0
    assessment: str = '评估中'
    ended: bool = False
    asks_owner: bool = False
    eta: str = ''
    req_text: str = ''
    recent_updates: tuple = ()
    prev_turn: str = ''
    ops_total: int = 0
    todo: dict | None = None
    estimated: tuple | None = None
    boundary: bytes = b''
    invalid_end: int = 0
    todo_base: tuple | None = None  # 本轮开始时清单的（完成数, 总数）
    searched: bool = False  # 已往前找过本轮开头，找不到也不每次重翻

    def clues(self):
        return self.labels or self.req_text or self.recent_updates or self.todo

    def turn_todo(self):
        """本轮动过的清单；还停在开始时的样子就是上轮留下的，不计进度。"""
        return None if _counts(self.todo) == self.todo_base else self.todo

    def fingerprint(self):
        return self.labels, self.ops_total, self.req_text, self.recent_updates, self.todo, self.failures, self.updates

    def awaiting_estimate(self):
        if self.percent is not None and self.expires > time.monotonic():
            return self
        return replace(self, assessment='评估中')

    def evidence(self):
        started = self.turn[2] if self.turn else None
        elapsed = max(0, int(time.time() - started)) if started else None
        evidence = dict(elapsed=elapsed, ops=list(self.labels), warning=bool(self.warning),
                        req_text=self.req_text, recent_updates=list(self.recent_updates),
                        prev_turn=self.prev_turn, ops_total=self.ops_total, todo=self.todo,
                        request=self.request, updates=list(self.updates), failures=self.failures)
        if self.percent is not None:
            evidence['prev_percent'] = self.percent
        return evidence


def _counts(todo):
    return (todo['done'], todo['total']) if todo else ()


def _todo(sid):
    items = (plugins.ask("progress.load", sid, default=None, safe=True) or {}).get('items') or []
    if items:
        current = next((item['content'] for item in items if item['status'] == 'in_progress'), '')
        return dict(done=sum(item['status'] == 'completed' for item in items), total=len(items),
                    current=short_text(current, 40))


def identity(member):
    return member['id'], member.get('sid'), member.get('agent')


def _state(member):
    return session_state.state_of(member)


def _board_record(member, state):
    sid = member.get('sid')
    if state in ('待你指示', '空闲', '等你点选') and sid and mcp_identity.SAFE_ID.fullmatch(str(sid)):
        return mirror_priority.state_of(sid) or {}
    return {}


def _turn_token(sample, record):
    if sample and sample.turn:
        return turn_token(sample.turn)
    if not record:
        return ''
    source = record.get('transcript')
    offset = (record.get('offsets') or {}).get(source)
    revision = offset if offset is not None else record.get('_mt') or record.get('updated')
    return turn_token(('board', source, revision)) if revision is not None else ''


def context(member, state, record=None):
    sid = member.get('sid')
    if state == '等你点选':
        return state, '权限或选项待确认'
    if not sid or not mcp_identity.SAFE_ID.fullmatch(str(sid)):
        return ('本轮已停' if state == '待你指示' else state), ''
    if state in ('推进中', '后台运行'):
        plan = plugins.ask("progress.load", sid, default=None, safe=True) or {}
        items = plan.get('items') or []
        current = next((item for item in items if item['status'] == 'in_progress'), None)
        if current:
            done = sum(item['status'] == 'completed' for item in items)
            return state, f"清单 {done}/{len(items)} · {mask(current['content'])[:48]}"
    elif state in ('待你指示', '空闲'):
        if record is None:
            record = _board_record(member, state)
        if str(record.get('last_line')).startswith('API Error'):
            return '建议关注', '接口报错'
        if state == '待你指示':
            items = record.get('awaiting_items')
            awaiting = mask('；'.join(str(item) for item in items) if isinstance(items, list)
                            else str(record.get('awaiting') or ''))
            asks = mirror_priority.parse_aw(awaiting)
            if asks and all(ask['who'] in ('client', 'peer', 'hub') for ask in asks):
                return '等别人', awaiting[:64]
            if not any(ask['who'] == 'you' for ask in asks):
                return '本轮已停', awaiting[:64]
            return state, awaiting[:64]
    return state, ''


def _estimating():
    """默认不问 DeepSeek：估时每几秒一次，占了账号请求的大头；多数圆环由本机历史轮长算，不靠它。"""
    return local_config.get('TOWER_SESSION_ESTIMATE') == 'on'


def rows(groups, samples, active=()):
    result = []
    estimating = _estimating()
    trial = observer_pi.read_trial()
    slow_after = observer_calibration.slow_after()
    for _, members in groups:
        for member in members:
            if member.get('hub') == 'aside':
                continue
            state = _state(member)
            record = _board_record(member, state)
            state, detail = context(member, state, record)
            sample = samples.get(identity(member))
            if sample and sample.ended and sample.asks_owner and state in ('推进中', '后台运行'):
                state, detail = '待你指示', ''
            percent = 100 if state in ('等你点选', '待你指示') else None
            eta, slow = '', False
            if sample and state in ('推进中', '后台运行'):
                started = sample.turn[2] if sample.turn else None
                if sample.clues() and not sample.warning and not sample.ended and started:
                    elapsed = max(0, int(time.time() - started))
                    percent, eta = observer_calibration.estimate(elapsed, sample.turn_todo())
                    slow = state == '推进中' and elapsed > slow_after
                elif sample.clues() and sample.expires > time.monotonic() and not sample.warning and not sample.ended:
                    percent = sample.percent
                    eta = sample.eta
                recent = ' → '.join(sample.labels[-3:])
                detail = ' · '.join(filter(None, [sample.warning, detail, sample.stage, recent]))
                if sample.warning:
                    state = '建议关注'
            assessment = ''
            if state in ('推进中', '后台运行') and percent is None and not (sample and sample.ended):
                assessment = '评估中' if identity(member) in active else '暂无依据'
                if sample:
                    assessment = (sample.assessment or '评估中') if sample.clues() else '暂无依据'
                elif identity(member) in samples:
                    assessment = '暂无依据'
                if not estimating and assessment in ('评估中', '暂不可用'):
                    assessment = '空心环'  # 估时关着就不会有结果，别一直写「评估中」
            anchor = observer_ui.anchor(member)
            if (trial.get('anchor') == anchor and state in ('推进中', '后台运行')
                    and not (sample and sample.ended)):
                percent, eta, assessment = observer_pi.estimate(trial, sample)
                slow = False
            result.append(dict(id=member['id'], name=mask(member.get('name') or member['id']), state=state, assessment=assessment,
                               detail=detail, percent=percent, eta=eta, slow=slow, anchor=anchor,
                               turn=_turn_token(sample, record)))
    return sorted(result, key=lambda row: RANK.index(row['state']))


def _unchanged(sample):
    try:
        path, modified, size = sample.version
        stat = os.stat(path)
        return (modified, size) == (stat.st_mtime_ns, stat.st_size)
    except OSError:
        return False


def _complete_tail(lines):
    if not lines or lines[-1]:
        return False
    last = next((line for line in reversed(lines) if line.strip()), None)
    try:
        return last is None or isinstance(json.loads(last), dict)
    except ValueError:
        return False


def _same_turn_append(sample):
    shown = sample.turn and sample.turn[2] or sample.percent is not None and sample.expires > time.monotonic()
    if not sample.turn or not sample.boundary or not shown or sample.ended or sample.warning:
        return False
    path, _, size = sample.version
    try:
        with open(path, 'rb') as stream:
            stat = os.fstat(stream.fileno())
            if not 0 < stat.st_size - size <= 512 * 1024:
                return False
            start = max(0, size - 128)
            stream.seek(start)
            prefix = stream.read(size - start)
            if hashlib.sha256(prefix).digest() != sample.boundary:
                return False
            delta = stream.read(stat.st_size - size)
        if not (prefix.endswith(b'\n') or delta.startswith(b'\n')):
            return False
        complete, _, tail = delta.rpartition(b'\n')
        if tail and time.time() - stat.st_mtime_ns / 1e9 > PARTIAL_SECONDS:
            return False  # 末行写到一半：刚写的沿用旧值，停住超过 3 秒就不再沿用
        if complete.strip():
            facts = _signals((complete + b'\n').split(b'\n'), size, strict=True)
            if facts.turn or facts.ended or facts.repeated:
                return False
        return os.stat(path).st_mtime_ns == stat.st_mtime_ns
    except (OSError, ValueError, TypeError):
        return False


class Observer:
    def __init__(self, locate=mirror_transcript.transcript_path, model=classify):
        self.locate, self.model = locate, model
        self.lock = threading.Lock()
        self.active, self.samples, self.last = {}, {}, {}
        self.worker = None
        self.next_scan = 0
        self.pending = {}
        self.finishing = {}

    def snapshot(self, groups):
        members = {identity(member): member for _, group in groups for member in group
                   if member.get('hub') != 'aside' and member.get('sid') and member.get('agent') != 'opencode'}
        active = {key: member for key, member in members.items() if _state(member) in ('推进中', '后台运行')}
        with self.lock:
            for key in self.active.keys() - active.keys():
                previous = self.samples.pop(key, None)
                if previous and not previous.ended and key in members and not mirror_preview.active():
                    self.finishing[key] = observer_ui.anchor(members[key]), previous
            self.active = {key: self.active.get(key, object()) for key in active}
            self.last = {key: entry for key, entry in self.last.items()
                         if key in active or time.monotonic() - entry[0] < ESTIMATE_COOLDOWN}
            samples = self.samples.copy()
            generations = self.active
        stale = {key for key, sample in samples.items() if sample and not _unchanged(sample)}
        with self.lock:
            due = stale or time.monotonic() >= self.next_scan
            if (self.finishing or active and due) and generations is self.active and not (self.worker and self.worker.is_alive()):
                self.next_scan = time.monotonic() + 2
                self.worker = threading.Thread(target=self._scan, args=(active, self.active, stale), daemon=True, name='observer')
                self.worker.start()
            worker = self.worker
        if stale and worker:
            worker.join(0.05)
        with self.lock:
            for key in stale:
                current = self.samples.get(key)
                if current and self.active.get(key) is generations[key]:
                    samples[key] = current
                else:
                    samples.pop(key)
        for key in stale:
            if key in samples and not _unchanged(samples[key]) and not _same_turn_append(samples[key]):
                samples.pop(key)
        return rows(groups, samples, active)

    def _read(self, member, previous, generation, trial=False):
        path = self.locate(member)
        import tower_app.features.sessions.ai as ai
        if not path or ai.owner(str(path)):
            return None
        with self.lock:
            if self.active.get(identity(member)) is not generation:
                return None
        stat = os.stat(path)
        version = (path, stat.st_mtime_ns, stat.st_size)
        todo = _todo(member['sid'])
        if previous and previous.version == version and not (trial and previous.turn is None):
            return previous if previous.todo == todo else replace(previous, todo=todo)
        facts, lines, offset = read_tail(path, stat.st_size, trial)
        if not _complete_tail(lines):
            return previous or Sample((path, None, 0), (), '')
        same_file = (previous and previous.version[0] == path
                     and max(offset, facts.invalid_end) <= previous.version[2] <= stat.st_size)
        searched = bool(same_file and previous.searched)
        if facts.turn is None and offset and same_file and (previous.turn or searched):
            facts = facts._replace(turn=previous.turn, request=previous.request, req_text=previous.req_text,
                                   prev_turn=previous.prev_turn)
        elif facts.turn is None and offset and not facts.ended:
            searched = True
            if start := find_turn(path, stat.st_size):
                facts = facts._replace(turn=start.turn, request=start.request, req_text=start.req_text)
        same_turn = previous and previous.version[0] == path and previous.turn == facts.turn
        todo_base = previous.todo_base if same_turn else _counts(todo)
        if facts.ended:
            return Sample(version, (), '', turn=facts.turn, ended=True, asks_owner=facts.asks_owner, ops_total=facts.ops_total,
                          todo_base=todo_base)
        warning = '接口报错' if error_of(lines) else '连续三次操作失败' if facts.repeated else ''
        boundary = hashlib.sha256(b'\n'.join(lines[-129:])[-128:]).digest()
        sample = Sample(version, tuple(facts.labels), warning, turn=facts.turn, request=facts.request, boundary=boundary,
                        updates=facts.updates, failures=facts.failures, req_text=facts.req_text, todo=todo,
                        recent_updates=facts.recent_updates, prev_turn=facts.prev_turn, ops_total=facts.ops_total,
                        invalid_end=facts.invalid_end, searched=searched, todo_base=todo_base)
        if same_file and sample.clues() and previous.turn == sample.turn and not warning:
            return replace(sample, percent=previous.percent, expires=previous.expires, eta=previous.eta,
                           estimated=previous.estimated, assessment=previous.assessment,
                           stage=previous.stage if previous.labels == sample.labels else '')
        return sample

    def _scan(self, active, generations, stale):
        trial = observer_pi.read_trial()
        with self.lock:
            finishing, self.finishing = self.finishing, {}
            ordered = sorted(active, key=lambda key: (key not in stale, self.last.get(key, (float('-inf'), None))[0]))
        for anchor, previous in finishing.values():
            observer_metrics.finish(anchor, previous)
        for key in ordered:
            generation = generations[key]
            with self.lock:
                if self.active.get(key) is not generation:
                    continue
                previous = self.samples.get(key)
            try:
                selected = trial.get('anchor') == observer_ui.anchor(active[key])
                sample = self._read(active[key], previous, generation, selected)
                if sample is previous and key in stale:
                    continue
            except Exception as exc:
                LOG.warning('observer read failed: %s; dropping sample', type(exc).__name__)
                sample = None
            with self.lock:
                if self.active.get(key) is not generation:
                    continue
                latest = self.samples.get(key)
                if latest is not previous:
                    if sample is previous:
                        continue
                    if (sample and latest and sample.turn == latest.turn and sample.clues() and not sample.ended and not sample.warning
                            and sample.version[0] == latest.version[0]
                            and sample.invalid_end <= latest.version[2] <= sample.version[2]):
                        if sample.fingerprint() == latest.fingerprint():
                            sample = replace(sample, percent=latest.percent, expires=latest.expires, eta=latest.eta,
                                             estimated=latest.estimated, assessment=latest.assessment)
                        else:
                            sample = sample.awaiting_estimate()
                self.samples[key] = sample
            if sample and sample.ended:
                if not (previous and previous.ended and previous.turn == sample.turn):
                    observer_metrics.record('end', observer_ui.anchor(active[key]), sample)
                continue
            with self.lock:
                if self.active.get(key) is not generation or self.samples.get(key) is not sample:
                    continue
                stamp, last_turn = self.last.get(key, (float('-inf'), None))
                if (not sample or not sample.clues() or sample.warning or mirror_preview.active()
                        or selected
                        or key in self.pending or len(self.pending) >= 12
                        or (time.monotonic() - stamp < ESTIMATE_COOLDOWN and (not sample.turn or last_turn == sample.turn))
                        or (sample.assessment != '暂不可用' and sample.expires > time.monotonic()
                            and sample.estimated == sample.fingerprint())):
                    continue
                worker = threading.Thread(target=self._estimate, args=(key, sample, generation), daemon=True)
                self.pending[key] = worker
                self.last[key] = time.monotonic(), sample.turn
                worker.start()

    def _estimate(self, key, sample, generation):
        try:
            self._predict(key, sample, generation)
        finally:
            with self.lock:
                self.pending.pop(key, None)

    def _predict(self, key, sample, generation):
        with self.lock:
            if self.active.get(key) is not generation:
                return
        try:
            evidence = sample.evidence()
            result = self.model([evidence])
            stage, percent, eta = result[0] if result else ('', None, '')
            assessment = '' if percent is not None else '依据不足' if stage in STAGES else '暂不可用'
        except Exception as exc:
            LOG.warning('observer estimate failed: %s; retry after cooldown', type(exc).__name__)
            stage, percent, eta, assessment = '', None, '', '暂不可用'
        with self.lock:
            current = self.samples.get(key)
            if self.active.get(key) is not generation or not current or current.warning or current.ended or not current.clues():
                return
            if current is not sample:
                if (not sample.turn or current.turn != sample.turn or current.version[0] != sample.version[0]
                        or not current.invalid_end <= sample.version[2] <= current.version[2]):
                    return
            if current.fingerprint() != sample.fingerprint():
                self.samples[key] = current.awaiting_estimate()
                return
            if percent is None and current.percent is not None and current.expires > time.monotonic():
                if assessment == '依据不足':
                    self.samples[key] = replace(current, estimated=sample.fingerprint())
                return
            else:
                self.samples[key] = replace(current, stage=stage if stage in STAGES else '', assessment=assessment,
                                            estimated=sample.fingerprint(),
                                            percent=percent, eta=eta, expires=time.monotonic() + 125)
        if percent is not None:
            anchor = observer_ui.anchor(dict(zip(('id', 'sid', 'agent'), key)))
            observer_metrics.record('pred', anchor, replace(sample, stage=stage, percent=percent, eta=eta),
                                    elapsed=evidence['elapsed'], agent=key[2])

    def stop(self):
        """插件关掉时清空活跃代数与缓存，正在跑的后台估算线程自动丢弃结果且不再续跑。"""
        with self.lock:
            self.active.clear()
            self.samples.clear()
            self.finishing.clear()
            self.pending.clear()
            self.last.clear()


SERVICE = Observer(model=lambda batch: classify(batch) if _estimating() else [])
