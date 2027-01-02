"""持久单槽、幂等、boot 感知恢复。锁序 worker → admission → policy。"""
from datetime import datetime
import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path
from . import lifetime, policy, request_store
from .locking import FileLock

ID = re.compile(r'^(\d{1,16})-(?:[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$')

def reply(rid, code, *, ran=False, phase='finished', **fields):
    from .protocol import envelope
    return envelope(rid, code, ran=ran, phase=phase, **fields)

def utc(value):
    if isinstance(value, str):
        return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    return float(value)

class Admission:
    def __init__(self, root, *, boot=None, tick=None):
        self.root = Path(root)
        self.state = self.root / 'remote-test-state'
        self.state.mkdir(parents=True, exist_ok=True)
        self.boot = boot or lifetime.boot_id()
        self.tick = tick or lifetime.tick

    def lock(self):
        return FileLock(self.root / 'admission.lock')

    def load(self):
        try:
            value=request_store.bounded_json(self.state/'index.json',request_store.INDEX_LIMIT,'index')
            if request_store.migrate(self.state,value):
                self.save(value)
            return value
        except FileNotFoundError:
            return {'slot':None, 'records':{}, 'retention_floor':0}

    def save(self, value):
        if len(request_store.canonical(value))>request_store.INDEX_LIMIT:
            raise ValueError('index too large; offline review required')
        policy.write_json(self.state / 'index.json', value)

    def fingerprint(self, request):
        return hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

    def prune(self, value, now):
        changed=False
        terminal = sorted((r['created'], rid) for rid,r in value['records'].items() if r['terminal'] and r.get('descendants_confirmed') is not False)
        while terminal and (len(terminal)>1000 or terminal[0][0]<now-7*86400):
            changed=True
            created,rid = terminal.pop(0)
            value['retention_floor'] = max(value['retention_floor'], created)
            record=value['records'].pop(rid)
            # attachments/results are request-owned, never a supplied path.
            from .storage import cleanup
            paths=[self.state/'results'/rid]
            if record.get('manifest_ref'):
                paths.append(request_store.input_path(self.state,record))
            status={}
            cleanup(self.state,paths,status)
            value['cleanup_pending']=list(dict.fromkeys(value.get('cleanup_pending',[])+status['cleanup_pending']))

        return changed

    def finish(self, value, rid, code, *, reason='', ran=None, **fields):
        old = value['records'][rid]
        outcome = reply(rid, code, ran=old['ran'] if ran is None else ran,
                        reason=reason, boot_id=self.boot, **fields)
        old.update(outcome,cleanup_done=False)
        if fields.get('descendants_confirmed') is False:
            value['unconfirmed_descendants_boot']=self.boot
        old.pop('request',None)
        if value['slot'] == rid:
            value['slot'] = None
        self.save(value)  # terminal durable before any caller reclaims files
        if old.get('manifest_ref'):
            from .storage import cleanup
            status={}
            cleanup(self.state,[request_store.input_path(self.state,old)],status)
            old['cleanup_pending']=list(dict.fromkeys(old.get('cleanup_pending',[])+status['cleanup_pending']))
            self.save(value)
        return old

    def recover(self,value):
        from .admission_recovery import recover
        recover(self,value)

    def reconcile_descendants(self,value):
        from .admission_recovery import reconcile
        reconcile(self,value)

    def reserve(self, request, *, now=None):
        now = time.time() if now is None else now
        rid = request.get('request_id', '')
        match = ID.fullmatch(rid)
        if not match:
            return reply(rid, 'invalid_request', reason='request_id')
        created = int(match[1])/1000
        try:
            sent = utc(request['reserve_send_at_utc']); deadline = utc(request['reserve_not_after_utc'])
            if not 0 < deadline-sent <= 60 or sent>now+300 or created>now+300:
                return reply(rid, 'invalid_request', reason='clock_skew')
        except (ValueError, TypeError, KeyError):
            return reply(rid, 'invalid_request', reason='reserve_window')
        with self.lock():
            value = self.load(); self.recover(value)
            if self.prune(value,now):
                self.save(value)
            old = value['records'].get(rid)
            if old:
                return old if old['fingerprint']==self.fingerprint(request) else reply(rid, 'request_conflict')
            if created <= value['retention_floor'] or created < now-7*86400:
                self.save(value)
                return reply(rid, 'result_expired')
            if now > deadline+300:
                return reply(rid, 'reservation_expired')
            if value['slot'] or value.get('unconfirmed_descendants_boot')==self.boot:
                return reply(rid, 'busy', reason='active_or_unconfirmed_descendants')
            current = policy.read(self.root)
            if not current['enabled']:
                return reply(rid, 'disabled')
            if not policy.gui_alive(current, boot=self.boot, tick=self.tick()):
                return reply(rid, 'gui_lost')
            token = secrets.token_hex(24)
            upload = self.state/'incoming'/f'{rid}-{token}.zip'
            upload.parent.mkdir(parents=True, exist_ok=True)
            record = reply(rid, 'accepted', phase='reserved', boot_id=self.boot,
                           token=token, upload_path=str(upload.resolve()), test=request['test'],
                           cancel_generation=current['stop_generation'])
            record.update(created=created, fingerprint=self.fingerprint(request),
                          stop_generation=current['stop_generation'], reserved_until=self.tick()+60,
                          lease_until=self.tick()+10, heartbeat_seq=0, started_tick=self.tick(),
                          owner_pid=os.getpid(), owner_created=lifetime.process_identity())
            self.publish(value,record,request)
            return record

    def publish(self,value,record,request):
        try:
            request_store.externalize(self.state,record,request)
            value['records'][record['request_id']]=record
            value['slot']=record['request_id']
            self.save(value)
        except BaseException:
            if record.get('manifest_ref'):
                from .storage import cleanup
                cleanup(self.state,[request_store.input_path(self.state,record)],{})
            raise

    def request(self,record):
        return request_store.load_request(self.state,record)

    def heartbeat(self, rid, token, seq):
        with self.lock():
            value=self.load(); record=value['records'].get(rid)
            if not record or record['terminal'] or record['token']!=token or type(seq) is not int:
                return False
            if (record['boot_id'] != self.boot or seq <= record['heartbeat_seq'] or
                    self.tick() > record['lease_until']):
                return False
            if self.tick()-record['started_tick']>=record['request'].get('timeout',300):
                return False
            record.update(heartbeat_seq=seq, lease_until=self.tick()+10)
            if record['phase']=='reserved':
                record['reserved_until']=min(self.tick()+60,record['started_tick']+record['request'].get('timeout',300))
            self.save(value)
            return True

    def channel_lost(self, rid, token):
        with self.lock():
            value=self.load(); record=value['records'].get(rid)
            if record and not record['terminal'] and record['token']==token:
                record['lease_until']=-1
                if record['phase']=='reserved':
                    self.finish(value, rid, 'client_lost')
                else:
                    self.save(value)

    def guard(self, record):
        current = policy.read(self.root)
        if current['stop_generation'] != record['stop_generation']:
            return 'cancelled'
        if not policy.gui_alive(current, boot=self.boot, tick=self.tick()):
            return 'gui_lost'
        if record['boot_id'] != self.boot or self.tick() > record['lease_until']:
            return 'client_lost'
        if self.tick()-record['started_tick'] >= record['request'].get('timeout',300):
            return 'timeout'
        return None

    def claim(self, rid, token):
        # Caller holds worker.lock across claim, receiving, execution and cleanup.
        with self.lock():
            value=self.load(); record=value['records'].get(rid)
            if not record or record.get('token')!=token:
                return reply(rid, 'invalid_request', reason='reservation_token')
            if record['terminal'] or record['phase']!='reserved':
                return record
            code=self.guard(record)
            if self.tick()>record['reserved_until']:
                code='reservation_expired'
            if code:
                return self.finish(value, rid, code)
            record.update(phase='receiving', owner_pid=os.getpid(), owner_created=lifetime.process_identity())
            self.save(value)
            return {**record,'_claimed':True}

    def phase(self, rid, phase, *, ran=False, **fields):
        with self.lock():
            value=self.load(); record=value['records'][rid]
            record.update(phase=phase, ran=ran, **fields)
            self.save(value)
            return record

    def note(self, rid, **fields):
        """只补观测字段（如 cpu_actual），不动 phase/ran；无变化或已收尾不写盘。"""
        with self.lock():
            index=self.load(); record=index['records'].get(rid)
            if not record or record['terminal']:
                return record
            if not any(record.get(key)!=given for key,given in fields.items()):
                return record
            record.update(fields)
            self.save(index)
            return record

    def complete(self, rid, code, **fields):
        with self.lock():
            value=self.load()
            return self.finish(value, rid, code, **fields)

    def snapshot(self,rid):
        with self.lock():
            return self.load()['records'][rid]

    def result(self, rid, *, now=None):
        with self.lock():
            value=self.load(); self.recover(value)
            if self.prune(value,time.time() if now is None else now):
                self.save(value)
            record=value['records'].get(rid)
            if record:
                return record
            match=ID.fullmatch(rid)
            expired=match and (int(match[1])/1000<=value['retention_floor'] or int(match[1])/1000<(time.time() if now is None else now)-7*86400)
            return reply(rid, 'result_expired' if expired else 'no_record',
                         boot_id=self.boot, retention_floor=value['retention_floor'],
                         retention_complete=True, server_utc=time.time() if now is None else now)
