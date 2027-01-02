"""每个 MCP 进程一个后台槽；扫描、上传、lease 不依赖单次请求。"""
import atexit
import datetime
import threading
import time
from pathlib import Path

from . import client
from .local_state import Ledger


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc)


def verdict(code, ran=False, **fields):
    return {'code': code, 'ran': ran, 'ok': False, 'terminal': True,
            'phase': 'finished', **fields}


class Manager:
    def __init__(self, root=None):
        self.ledger = Ledger(root)
        self.guard = threading.Lock()
        self.worker = None
        self.channel = None
        self.current = None
        self.closing = threading.Event()
        self.recovery = None
        self.recovery_guard = threading.Lock()
        atexit.register(self.close)

    def submit(self, repo, test, sources, configs=None, fixtures=None, timeout=300,
               request_id=None):
        if not isinstance(repo, str) or not Path(repo).is_absolute():
            return verdict('invalid_request', reason='repo 必须显式传绝对根路径')
        if not isinstance(test, str) or not test or type(timeout) is not int or not 1 <= timeout <= 1800:
            return verdict('invalid_request', reason='test 必填，timeout 为 1–1800')
        from .snapshot import test_name
        try:
            test_name(test)
            if not test.split('::')[0].endswith('.py'):
                raise ValueError('test 必须是 pytest .py 路径/nodeid')
        except ValueError as error:
            return verdict('invalid_request', reason=str(error))
        request = {'repo': repo, 'test': test, 'sources': sources, 'configs': configs or [],
                   'fixtures': fixtures or [], 'timeout': timeout}
        with self.guard:
            return self._claim(request_id, request)

    def _claim(self, request_id, request):
        from .protocol import new_request_id, request_timestamp
        request_id = request_id or new_request_id()
        try:
            request_timestamp(request_id)
        except ValueError as error:
            return verdict('invalid_request', reason=str(error))
        owner = self.ledger.owner_lock(request_id)
        if owner is None:
            existing = self.ledger.read(request_id)
            if existing and any(existing.get(k) != v for k, v in request.items()):
                return verdict('request_conflict', request_id=request_id)
            return existing or verdict('busy', request_id=request_id)
        try:
            existing = self.ledger.read(request_id)
            if existing:
                if any(existing.get(k) != v for k, v in request.items()):
                    return verdict('request_conflict', request_id=request_id)
                return existing
            if self.worker and self.worker.is_alive():
                return verdict('busy', request_id=self.current)
            record = self.ledger.create(request_id, request)
            self.current = request_id
            self.worker = threading.Thread(target=self._work, args=(record, owner), daemon=True)
            response = dict(record)
            self.worker.start()
            owner = None  # 后台持有，不能在工具返回时释放
            return response
        finally:
            if owner:
                owner.close()

    def _update(self, record, **fields):
        fields = {k: v for k, v in fields.items() if k not in
                  {'token', 'staging', 'owner_pid', 'owner_created', 'timeout'}}
        record.update(fields)
        self.ledger.write(record)

    def _work(self, record, owner):
        try:
            self._perform(record)
        except Exception as error:
            code = getattr(error, 'code', 'transport_unknown' if record['reserve_sent'] else 'runner_error')
            self._update(record, **verdict(code, None if record['reserve_sent'] else False,
                                          reason=str(error)))
        finally:
            if self.channel:
                self.channel.close()
                self.channel = None
            self.ledger.cleanup(record)
            self.ledger.write(record)
            if owner:
                owner.close()

    def _perform(self, record):
        deadline = time.monotonic() + record['timeout']
        from . import manifest, registry
        project = registry.resolve(record['repo'])
        try:
            current, state = client.ready()
        except Exception as error:
            self._update(record, **verdict(getattr(error, 'code', 'offline'), reason=str(error)))
            return
        if not state['ok']:
            self._update(record, **state, terminal=True, phase='finished')
            return
        staging = Path(record['staging'])
        staging.mkdir(mode=0o700)
        (staging / '.owner').write_text(record['token'])
        if project.get('profile', {}).get('transport') == 'git':
            if record['sources'] or record['configs'] or record['fixtures']:
                self._update(record, **verdict('git_mode_no_sources',
                             reason='该项目走 git 同步，只传 test，不要传 sources/configs/fixtures'))
                return
            from . import git_payload
            bundle = git_payload.build(record['repo'], project, staging, record['test'],
                                       current.get('git_heads', {}).get(project['project_id'], []))
            self._send(record, bundle, deadline)
            return
        selections = {'test': [record['test'].split('::')[0]], 'source': record['sources'],
                      'config': record['configs'], 'fixture': record['fixtures']}
        bundle = manifest.build(record['repo'], selections, project, staging, test=record['test'])
        manifest.verify_source(bundle, record['repo'], selections, project)
        self._send(record, bundle, deadline)

    def _send(self, record, bundle, deadline):
        request = {key: bundle['manifest'][key] for key in
                   ('project_id', 'profile_id', 'profile_revision', 'test')}
        request.update({key: bundle[key] for key in ('identity_digest', 'content_digest', 'archive_digest')})
        request.update(request_id=record['request_id'], timeout=record['timeout'], manifest=bundle['manifest'])
        if self.closing.is_set():
            self._update(record, **verdict('client_lost'))
            return
        now = utc_now()
        import math
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self._update(record, **verdict('timeout', reason='准备阶段超过总deadline'))
            return
        request['timeout'] = max(1, math.ceil(remaining))
        request.update(reserve_send_at_utc=now.isoformat(),
                       reserve_not_after_utc=(now + datetime.timedelta(seconds=60)).isoformat())
        self._update(record, **{k: v for k, v in request.items() if k != 'manifest'}, reserve_sent=True)
        self._transmit(record, request, bundle['archive_path'], deadline)

    def _transmit(self, record, request, archive, deadline):
        self.channel = client.Channel()
        self.channel.send({'action': 'reserve', 'request': request})
        reserved = self.channel.receive(max(.001, min(10, deadline - time.monotonic())))
        if reserved.get('code') != 'accepted':
            self._update(record, **reserved)
            return
        token = reserved['token']
        self.channel.lease(record['request_id'], token)
        self._update(record, phase='uploading')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('任务总deadline在上传前到期')
        client.copy(archive, reserved['upload_path'], timeout=remaining)
        self.channel.send({'action': 'execute', 'request_id': record['request_id'],
                           'token': token, 'archive': reserved['upload_path']})
        self._update(record, phase='receiving')
        result = self.channel.receive(max(.001, deadline - time.monotonic()) + 30)
        self._update(record, **self._verify(result, request))

    def _verify(self, result, expected):
        from .result_verification import verify
        return verify(result, expected)

    def recover(self, record):
        if not record['reserve_sent']:
            result = verdict('client_lost', reason='准备阶段 owner 已退出')
        else:
            try:
                result = client.query(record['request_id'])
                if result.get('code') != 'no_record':
                    result = self._verify(result, record)
                if result.get('code') == 'no_record':
                    result = self._no_record(record, result)
            except Exception as error:
                code = getattr(error, 'code', 'transport_unknown')
                result = verdict(code, None, terminal_confirmation_unavailable=True, reason=str(error))
        self._update(record, **result)
        self.ledger.cleanup(record)
        self.ledger.write(record)
        return record

    def _no_record(self, record, result):
        from .protocol import request_timestamp, validate
        validate(result, {'request_id': record['request_id']})
        expiry = datetime.datetime.fromisoformat(record['reserve_not_after_utc']).timestamp()
        server = result.get('server_utc')
        floor = result.get('retention_floor')
        proven = (type(server) in (int, float) and type(floor) in (int, float)
                  and result.get('retention_complete') is True and bool(result.get('boot_id'))
                  and request_timestamp(record['request_id']) > floor
                  and abs(time.time() - server) <= 300 and server > expiry + 300)
        return verdict('reservation_expired') if proven else verdict(
            'transport_unknown', None, terminal_confirmation_unavailable=True)

    def result(self, request_id, wait=0):
        if not 0 <= wait <= 5:
            raise ValueError('result wait 必须为 0–5 秒')
        deadline = time.monotonic() + wait
        while True:
            record = self.ledger.read(request_id)
            if not record:
                return verdict('invalid_request', reason='本地无此 request_id')
            if record.get('terminal') and record['code'] != 'transport_unknown':
                return record
            owner = self.ledger.owner_lock(request_id)
            if owner:
                return self._recover_once(record, owner)
            if time.monotonic() >= deadline:
                return record
            time.sleep(min(.05, max(0, deadline - time.monotonic())))

    def _recover_once(self, record, owner):
        unknown = {**record, **verdict('transport_unknown', None,
                   terminal_confirmation_unavailable=True, reason='恢复槽忙或正在按原id查询，请稍后重查')}
        with self.recovery_guard:
            if self.closing.is_set() or (self.recovery and self.recovery.is_alive()):
                owner.close()
                return unknown
            self.recovery = threading.Thread(target=self._recover_work, args=(record, owner), daemon=True)
            try:
                self.recovery.start()
            except BaseException:
                self.recovery = None
                owner.close()
                raise
        return unknown

    def _recover_work(self, record, owner):
        try:
            self.recover(record)
        finally:
            owner.close()
            with self.recovery_guard:
                self.recovery = None

    def recover_all(self):
        for path in self.ledger.root.glob('*.json'):
            self.result(path.stem)

    def close(self):
        self.closing.set()
        if self.channel:
            self.channel.close()
        if self.worker and self.worker is not threading.current_thread():
            self.worker.join(timeout=1)
        with self.recovery_guard:
            recovery = self.recovery
        if recovery and recovery is not threading.current_thread():
            recovery.join(timeout=1)
