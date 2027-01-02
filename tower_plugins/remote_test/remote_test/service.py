"""Windows 内部协议入口；不得直接接受任意路径或 pytest argv。"""
import base64
import os
import time
from pathlib import Path
from . import admission, execution, lifetime, policy, storage
from .locking import FileLock

PRIVATE={'request','fingerprint','owner_pid','owner_created','created','started_tick',
         'reserved_until','lease_until','heartbeat_seq','stop_generation','descendant_proof','manifest_ref'}

def manifest_transport(request):
    return (request.get('manifest') or {}).get('transport')


def public(record):
    value={k:v for k,v in record.items() if k not in PRIVATE}
    header=record.get('request')
    test=header.get('test',record.get('test')) if isinstance(header,dict) else record.get('test')
    if not isinstance(test,str):
        test=str(record.get('request_id') or '未知测试')
    value['test']=''.join(char for char in test if char.isprintable())[:512]
    return value

class WindowsService:
    def __init__(self,root=policy.TOOL_ROOT,registry=None):
        self.root=Path(root); self.registry=registry or self.root
        self.store=admission.Admission(root)

    def reserve(self,request):
        from .registry import profile
        try:
            if request.get('manifest',{}).get('tool_protocol')!=2:
                raise ValueError('unsupported request protocol')
            approved=profile(request['project_id'],self.registry)
            if (request.get('profile_id')!=approved['profile_id'] or
                request.get('profile_revision')!=approved['revision']):
                return admission.reply(request.get('request_id',''),'unsupported_environment',reason='profile_revision')
            from .snapshot import test_name
            test_name(request['test'])
            for key in ('identity_digest','content_digest','archive_digest'):
                digest=request[key]
                if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
                    raise ValueError('invalid '+key)
            timeout=request.get('timeout',300)
            if type(timeout) is not int or not 1<=timeout<=1800:
                raise ValueError('timeout must be 1..1800')
            result=self.store.reserve(request)
            self.retry_cleanup()
            return public(result)
        except (KeyError,ValueError) as exc:
            return admission.reply(request.get('request_id',''),getattr(exc,'code','invalid_request'),reason=str(exc))

    def heartbeat(self,request_id,token,seq):
        return self.store.heartbeat(request_id,token,seq)

    def channel_lost(self,request_id,token):
        self.store.channel_lost(request_id,token)

    def execute(self,request_id,token,archive,*,emit=lambda data:None,lease=None):
        lock=FileLock(self.root/'worker.lock',blocking=False)
        try:
            lock.__enter__()
        except OSError as exc:
            return admission.reply(request_id,'busy',reason=str(exc))
        try:
            return self._execute(request_id,token,archive,emit)
        except OSError as exc:
            return admission.reply(request_id,'runner_error',ran=None,reason=str(exc))
        finally:
            lock.__exit__(None,None,None)

    def _execute(self,rid,token,archive,emit):
        record=self.store.claim(rid,token)
        if not record.pop('_claimed',False):
            return public(record)
        request={**record['request'],'manifest':{}};owned=Path(record['upload_path'])
        run=self.store.state/'runs'/rid
        outcome={}
        try:
            request=self.store.request(record)
            record['request']=request
            if Path(archive).resolve()!=owned.resolve() or owned.is_symlink():
                raise ValueError('archive must be reservation-owned upload path')
            from .registry import profile
            from .environment import verify
            approved=profile(request['project_id'],self.registry)
            manifest=request['manifest']
            for key in ('project_id','profile_id','profile_revision','test'):
                if manifest.get(key)!=request.get(key):
                    raise ValueError('manifest request mismatch: '+key)
            if any(f['path'].split('/')[0] in {'_tower_remote_test_controller_v2','_tower_remote_test_controller_v2.py'} for f in manifest.get('files',[])):
                raise ValueError('source collides with fixed controller namespace')
            environment=verify(approved)
            git_mode=manifest.get('transport')=='git'
            if git_mode and approved.get('transport')!='git':
                raise ValueError('project not approved for git transport')
            if not git_mode:
                cached=storage.receive(self.store.state,owned,request,approved)
            control=self.store.guard(self.store.result(rid))
            if control:
                outcome={'code':control,'ran':False}
            else:
                if git_mode:
                    from .git_receive import receive
                    source=receive(self.store.state,owned,request,rid)
                else:
                    source=storage.copy_run(self.store.state,cached,rid)
                outcome=execution.execute(self.store,record,source,approved,emit=emit)
            outcome['environment']=environment
            self._attachments(rid,request,outcome)
        except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
            outcome=self._execution_failure(rid,exc)
        finally:
            self.store.phase(rid,'cleaning',ran=outcome.get('ran',False))
            cleanup_state={}
            paths=[owned,Path(str(owned)+'.part'),
                self.store.state/'incoming'/('unpack-'+rid),
                   self.store.state/'incoming'/('corrupt-'+rid)]
            if outcome.get('descendants_confirmed') is not False:
                paths.append(run)
            storage.cleanup(self.store.state,paths,cleanup_state)
            if outcome.get('descendants_confirmed') is False:
                cleanup_state['cleanup_pending'].append(str(run))
            outcome.update(cleanup_state)
            if manifest_transport(request)=='git':
                from .git_receive import prune
                prune(self.store.state,request['project_id'])
        code=outcome.pop('code','runner_error')
        outcome.pop('ok',None)
        self._source_summary(request,outcome)
        outcome.update({k:request[k] for k in ('identity_digest','content_digest','archive_digest')})
        return public(self.store.complete(rid,code,**outcome))

    def _execution_failure(self,rid,error):
        with self.store.lock():
            persisted=self.store.load()['records'][rid]
        return {'code':getattr(error,'code','runner_error' if persisted['ran'] is not False else 'identity_mismatch'),
                'ran':persisted['ran'],'reason':str(error)}

    def _source_summary(self,request,outcome):
        manifest=request['manifest']
        outcome.update(project_id=request['project_id'],profile_id=request['profile_id'],
            profile_revision=request['profile_revision'],test=request['test'],
            file_count=len(manifest.get('files',[])),
            total_bytes=sum(f['size'] for f in manifest.get('files',[])),
            source={k:manifest.get(k) for k in ('repo_root','common_dir','head','dirty_counts')})
    def _attachments(self,rid,request,outcome):
        from .attachments import write
        folder=self.store.state/'results'/rid
        try:
            outcome['attachments']={'manifest':write(folder,'manifest',request['manifest'])}
        except ValueError as exc:
            outcome.update(code='report_invalid',reason=str(exc)); return
        log=self.store.state/'runs'/rid/'output.log'
        if log.exists():
            if log.stat().st_size>10*1024*1024:
                outcome.update(code='report_invalid',reason='log exceeds 10 MiB')
            else:
                try:
                    outcome['attachments']['log']=write(folder,'log',
                        {'encoding':'base64','data':base64.b64encode(log.read_bytes()).decode('ascii')})
                except ValueError as exc:
                    outcome.update(code='report_invalid',reason=str(exc))
        report=outcome.pop('report',None)
        if report is not None:
            try:
                outcome['attachments']['report']=write(folder,'report',report)
            except ValueError as exc:
                outcome.update(code='report_invalid',reason=str(exc))

    def result(self,request_id):
        result=self.store.result(request_id)
        self.retry_cleanup()
        return public(result)

    def attachment(self,request_id,name,page):
        record=self.store.result(request_id)
        if not record.get('terminal') or name not in record.get('attachments',{}):
            raise ValueError('attachment unavailable')
        from .attachments import read_page
        return read_page(self.store.state/'results'/request_id,name,page)

    def status(self,git_heads=False):
        """git_heads 要起 git 子进程，只给远程 status；GUI 每秒刷新不带。"""
        with self.store.lock():
            value=self.store.load();self.store.recover(value)
            record=value['records'].get(value['slot'])
        current=policy.read(self.root)
        alive=policy.gui_alive(current,boot=self.store.boot,tick=self.store.tick())
        blocked=value.get('unconfirmed_descendants_boot')==self.store.boot
        return {**current,'descendants_unconfirmed':blocked,
                'recovery_hint':('正在复核已拥有的命名Job及后代；访问拒绝或旧无名Job需核权限或正常重启Windows，根PID消失不足以确认停止。' if blocked else ''),
                'enabled':current['enabled'] and alive,'gui_alive':alive,'remote_ready':alive and not blocked,
                'schema_version':2,'protocol':2,
                'tool_version':os.environ.get('TOWER_REMOTE_TEST_TOOL_VERSION','development-uninstalled'),
                'controller_file':str(Path(__file__).resolve()),
                'active':public(record) if record else None,'boot_id':self.store.boot,
                'max_parallel':1,'memory_mb':2048,**({'git_heads':self._git_heads()} if git_heads else {})}

    def _git_heads(self):
        from .git_receive import heads
        try:
            return heads(self.store.state)
        except OSError:
            return {}

    def remote_enable(self,grant_age,host,sha):
        return policy.apply_remote_enable(self.root,grant_age=grant_age,host=host,sha=sha,
                                          boot=self.store.boot,tick=self.store.tick())

    def stop(self,*,reason='',wait=5):
        before=self.status()['active']
        value=policy.update(self.root,stop=True)  # release policy before admission
        with self.store.lock():
            index=self.store.load();rid=index['slot']
            if rid and index['records'][rid]['phase']=='reserved':
                self.store.finish(index,rid,'cancelled')
        end=time.monotonic()+max(0,min(wait,5))
        while self.status()['active'] and time.monotonic()<end:
            time.sleep(.1)
        active=self.status()['active']; released=False
        try:
            with FileLock(self.root/'worker.lock',blocking=False):
                released=True
        except OSError:
            pass
        with self.store.lock():
            confirmed=self.store.load().get('unconfirmed_descendants_boot')!=self.store.boot
        stopped=active is None and released and confirmed
        result={'stopped':stopped,'code':'stopped' if stopped else 'stop_requested',
                'active':active,'was_active':before,'stop_generation':value['stop_generation'],
                'reason':reason,'enabled':False}
        policy.write_action(self.root/'actions.jsonl',{'action':'stop','at':time.time(),**result})
        self.retry_cleanup()
        return result

    def retry_cleanup(self):
        # 有界批次；持锁只确认归属/发布，磁盘删除不占 admission 事务。
        with self.store.lock():
            index=self.store.load()
            terminal=[(rid,r) for rid,r in index['records'].items()
                      if r['terminal'] and r.get('descendants_confirmed') is not False and not r.get('cleanup_done',False)]
            start=index.get('cleanup_cursor',0) % max(1,len(terminal))
            batch=(terminal[start:]+terminal[:start])[:20]
            if len(terminal)>20 and batch:
                index['cleanup_cursor']=start+len(batch)
                self.store.save(index)
        self.retry_pruned_cleanup()
        for rid,record in batch:
            paths=[self.store.state/'runs'/rid,self.store.state/'incoming'/('unpack-'+rid),
                   self.store.state/'incoming'/('corrupt-'+rid)]
            if record.get('upload_path'):
                paths.extend([Path(record['upload_path']),Path(record['upload_path']+'.part')])
            if record.get('manifest_ref'):
                from .request_store import input_path
                paths.append(input_path(self.store.state,record))
            status={}
            storage.cleanup(self.store.state,paths,status)
            with self.store.lock():
                index=self.store.load()
                if rid in index['records']:
                    record=index['records'][rid]
                    changes={'cleanup_pending':status['cleanup_pending'],'cleanup_done':not status['cleanup_pending']}
                    if any(record.get(key)!=value for key,value in changes.items()):
                        record.update(changes)
                        self.store.save(index)

    def retry_pruned_cleanup(self):
        with self.store.lock():
            pending=self.store.load().get('cleanup_pending',[])[:20]
        if not pending:
            return
        status={}
        storage.cleanup(self.store.state,pending,status)
        with self.store.lock():
            index=self.store.load()
            remaining=list(dict.fromkeys(
                [path for path in index.get('cleanup_pending',[]) if path not in pending]+status['cleanup_pending']))
            if remaining!=index.get('cleanup_pending',[]):
                index['cleanup_pending']=remaining
                self.store.save(index)
