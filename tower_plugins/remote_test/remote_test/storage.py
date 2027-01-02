"""只处理工具自有目录；缓存只读且每次运行使用真实副本。"""
import os
import shutil
import stat
from pathlib import Path

MAX_CACHE_BYTES = 320 * 1024 * 1024

def remove(path):
    def writable(fn, target, _):
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        fn(target)
    if path.is_dir():
        shutil.rmtree(path, onerror=writable)
    else:
        path.unlink(missing_ok=True)

def cleanup(root, paths, state):
    root = Path(root).resolve()
    pending=[]
    for raw in paths:
        path=Path(raw)
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(root) or path.resolve()==root:
                raise ValueError('cleanup ownership')
            # Parent reparse points must also stay within root after resolution.
            remove(path)
        except (OSError, ValueError):
            pending.append(str(path))
    state['cleanup_pending']=pending
    return pending

def readonly(tree):
    for path in tree.rglob('*'):
        if path.is_file():
            path.chmod(stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)

def copy_run(state, cached, request_id):
    dest=Path(state)/'runs'/request_id/'source'
    shutil.copytree(cached,dest,copy_function=shutil.copy2)
    for path in dest.rglob('*'):
        if path.is_file():
            path.chmod(stat.S_IWRITE | stat.S_IREAD)
    return dest

def trim_cache(state, *, active=frozenset(), reserve_bytes=0):
    cache=Path(state)/'snapshots'; cache.mkdir(parents=True,exist_ok=True)
    entries=[]
    for path in cache.iterdir():
        if path.is_dir() and not path.is_symlink():
            size=sum(p.stat().st_size for p in path.rglob('*') if p.is_file())
            entries.append((path.stat().st_mtime,path,size))
    total=sum(e[2] for e in entries)
    count=len(entries)
    for _,path,size in sorted(entries):
        if count<=5 and total+reserve_bytes<=MAX_CACHE_BYTES:
            break
        if path.name in active:
            continue
        remove(path); count-=1; total-=size
    if count>5 or total+reserve_bytes>MAX_CACHE_BYTES:
        raise OSError('缓存空间不足；在途缓存不可回收')

def receive(state, archive, request, profile):
    from . import manifest_receive
    state=Path(state); digest=request['content_digest']
    if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):
        raise ValueError('invalid content_digest')
    cached=state/'snapshots'/digest
    unpack=state/'incoming'/('unpack-'+request['request_id'])
    try:
        manifest_receive.receive(archive,unpack,request['manifest'],
            archive_digest=request['archive_digest'], identity_digest=request['identity_digest'],
            content_digest=digest,profile=profile)
        if cached.exists():
            try:
                manifest_receive.verify_tree(cached,request['manifest'],profile)
            except ValueError:
                quarantine=state/'incoming'/('corrupt-'+request['request_id'])
                cached.rename(quarantine)
                raise
        else:
            cached.parent.mkdir(parents=True,exist_ok=True)
            size=sum(p.stat().st_size for p in unpack.rglob('*') if p.is_file())
            trim_cache(state, reserve_bytes=size)
            unpack.rename(cached); readonly(cached)
        os.utime(cached,None)
        trim_cache(state,active={digest})
        return cached
    finally:
        cleanup(state,[unpack],{})
