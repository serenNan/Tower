"""只在疑似孤儿/未确认终止时复核Job；稳定状态查询无写入。"""
from . import lifetime
from .locking import FileLock
from .winjob_evidence import recover_named


def _confirmed(record,boot):
    if record['boot_id']!=boot:
        return True,{}
    proof=record.get('descendant_proof',{})
    if (proof.get('complete') is True and proof.get('after_terminate') is True and
            all(lifetime.identity_gone(member) for member in proof.get('members',[]))):
        return True,proof
    named=recover_named(record)
    return named['confirmed'],named.get('proof',{})


def reconcile(store,value):
    pending=[r for r in value['records'].values() if r.get('descendants_confirmed') is False]
    changed=False
    for record in pending:
        confirmed,proof=_confirmed(record,store.boot)
        if confirmed:
            record.update(descendants_confirmed=True,cleanup_done=False)
            changed=True
        elif proof and proof!=record.get('descendant_proof'):
            record['descendant_proof']=proof;changed=True
    if not any(r.get('descendants_confirmed') is False for r in value['records'].values()):
        watermark=value.get('unconfirmed_descendants_boot')
        if watermark and (pending or watermark!=store.boot):
            value.pop('unconfirmed_descendants_boot');changed=True
    if changed:
        store.save(value)


def recover(store,value):
    reconcile(store,value)
    rid=value['slot']
    if not rid:
        return
    record=value['records'][rid];phase=record['phase']
    if record['boot_id']!=store.boot:
        store.finish(value,rid,'reservation_expired' if phase=='reserved' else 'runner_error',
                     reason='orphan_reclaimed',descendants_confirmed=True)
        return
    if phase=='reserved':
        control='reservation_expired' if store.tick()>record['reserved_until'] else store.guard(record)
        if control:
            store.finish(value,rid,control)
        return
    try:
        with FileLock(store.root/'worker.lock',blocking=False):
            identity=lifetime.process_identity(record.get('owner_pid'))
            confirmed,proof=(True,{}) if record['ran'] is False else _confirmed(record,store.boot)
            store.finish(value,rid,'runner_error',reason='orphan_reclaimed',
                owner_identity_matches=identity is not None and identity==record.get('owner_created'),
                descendants_confirmed=confirmed,descendant_proof=proof)
    except OSError:
        pass
