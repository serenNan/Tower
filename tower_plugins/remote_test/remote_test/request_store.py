"""大输入按请求落盘；热索引只保存受限header和内部引用。"""
import hashlib
import json
import re
from pathlib import Path
from . import policy

MANIFEST_LIMIT=16*1024*1024
INDEX_LIMIT=8*1024*1024
HEADER_LIMIT=64*1024

def canonical(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')

def bounded_json(path,limit,label):
    path=Path(path)
    if path.is_symlink() or path.stat().st_size>limit:
        raise ValueError(label+' too large or linked; offline review required')
    def read():
        with path.open('rb') as stream:
            return stream.read(limit+1)
    raw=policy.sharing_retry(read)
    if len(raw)>limit:
        raise ValueError(label+' too large; offline review required')
    return json.loads(raw)

def input_path(state,record):
    rid=record['request_id'];token=record['token']
    if (not re.fullmatch(r'\d{1,16}-[0-9a-f-]{32,36}',rid) or
            not re.fullmatch(r'[0-9a-f]{48}',token)):
        raise ValueError('invalid input metadata owner')
    return Path(state)/'incoming'/f'{rid}-{token}.manifest.json'

def externalize(state,record,request):
    header={k:v for k,v in request.items() if k!='manifest'}
    if len(canonical(header))>HEADER_LIMIT:
        raise ValueError('request header too large')
    if 'manifest' not in request:
        record['request']=header
        return
    raw=canonical(request['manifest'])
    if len(raw)>MANIFEST_LIMIT:
        raise ValueError('manifest too large')
    if hashlib.sha256(raw).hexdigest()!=request['identity_digest']:
        raise ValueError('input manifest identity mismatch')
    path=input_path(state,record)
    policy.write_json(path,request['manifest'])
    record.update(request=header,manifest_ref=path.name)

def load_request(state,record):
    request=dict(record['request'])
    if record.get('manifest_ref'):
        path=input_path(state,record)
        if record['manifest_ref']!=path.name:
            raise ValueError('input metadata reference mismatch')
        value=bounded_json(path,MANIFEST_LIMIT,'manifest')
        if hashlib.sha256(canonical(value)).hexdigest()!=request['identity_digest']:
            raise ValueError('input manifest identity mismatch')
        request['manifest']=value
    return request

def migrate(state,value):
    changed=False
    for record in value['records'].values():
        request=record.get('request',{})
        if 'manifest' in request:
            if record['terminal']:
                record.pop('request')
            else:
                externalize(state,record,request)
            changed=True
    return changed
