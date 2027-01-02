"""私有账本：先记发送意图及 TEMP 归属，再进行网络或文件操作。"""
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path


def process_identity(pid):
    value = subprocess.run(['ps', '-p', str(pid), '-o', 'lstart='], capture_output=True,
                           text=True, check=False)
    return value.stdout.strip()


def state_root():
    return Path(os.environ.get('TOWER_REMOTE_TEST_STATE',
                   str(Path.home() / 'Library/Application Support/remote-test/state')))


class Ledger:
    def __init__(self, root=None):
        self.root = Path(root or state_root())
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def path(self, request_id):
        if not request_id or any(c not in '0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_' for c in request_id):
            raise ValueError('非法 request_id')
        return self.root / (request_id + '.json')

    def read(self, request_id):
        path = self.path(request_id)
        return json.loads(path.read_text()) if path.exists() else None

    def write(self, record):
        path = self.path(record['request_id'])
        temporary = path.with_suffix('.tmp-' + uuid.uuid4().hex)
        with temporary.open('w') as stream:
            json.dump(record, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)

    def create(self, request_id, request):
        token = uuid.uuid4().hex
        record = {**request, 'request_id': request_id, 'token': token,
                  'owner_pid': os.getpid(), 'owner_created': process_identity(os.getpid()),
                  'staging': str(Path(tempfile.gettempdir()) / ('remote-test-' + token)),
                  'reserve_sent': False, 'code': 'accepted', 'phase': 'preparing',
                  'ran': False, 'ok': False, 'terminal': False}
        self.write(record)
        return record

    def owner_lock(self, request_id):
        stream = self.path(request_id).with_suffix('.lock').open('a')
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            stream.close()
            return None
        return stream

    def cleanup(self, record):
        path = Path(record['staging'])
        token = record['token']
        base = Path(tempfile.gettempdir()).resolve()
        if path.parent.resolve() != base or path.name != 'remote-test-' + token:
            record['cleanup_pending'] = True
            return
        if path.is_symlink():
            record['cleanup_pending'] = True
            return
        if path.exists():
            marker = path / '.owner'
            if not marker.is_file() or marker.read_text() != token:
                record['cleanup_pending'] = True
                return
            try:
                shutil.rmtree(path)
            except OSError:
                record['cleanup_pending'] = True
