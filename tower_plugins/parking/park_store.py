"""会话停放存档：.local/parking/<uuid>/handover.md 一份文档，元信息用标准库 JSON 块内嵌。

记录目录里永远只有 handover.md；阶段/回执等作业文件放独立的 parking-jobs 目录，
免得记录目录混进日志或临时文件。元信息用 JSON 而不是 TOML：项目没有 TOML 写库，
tomllib 只读，自造 writer 等于自己发明格式。
"""
import functools
import json
import os
import re
import uuid
from pathlib import Path

from tower_app.features.web.core import safe_save

META_OPEN = '<!-- session-parking-meta\n'
META_CLOSE = '\n-->'
DOC_NAME = 'handover.md'
MAX_DOC_BYTES = 1024 * 1024
UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
# 必填键：缺哪个就在报错里点名，恢复侧才不会拿着半份元信息去起会话
REQUIRED = {
    '': ('schema', 'id', 'created', 'stage', 'generation', 'task', 'origin', 'evidence'),
    'task': ('id', 'hub', 'space', 'title'),
    'origin': ('pane', 'session', 'runtime', 'model', 'effort', 'role', 'cwd', 'transcript'),
    'evidence': ('captured_at',),
}


@functools.lru_cache(maxsize=1)
def repo_root():
    """仓库根：与 mirror_docs.main_repo 同源（本文件在 tower_app/features/sessions/parking 下，往上四级）。"""
    return Path(str(Path(__file__).resolve().parents[2]).split('/.claude/worktrees/')[0])


def _root_of(name, default):
    got = Path(os.environ.get(name) or default)
    if got.exists() and got.is_symlink():
        raise ValueError(f'停放根目录是符号链接，拒绝使用: {got}')
    return got


def root():
    """记录根目录：$TOWER_PARKING_ROOT 或 <仓库根>/.local/parking。"""
    return _root_of('TOWER_PARKING_ROOT', repo_root() / '.local' / 'parking')


def jobs_root():
    """作业文件根目录：与记录目录分离。"""
    return _root_of('TOWER_PARKING_JOBS', repo_root() / '.local' / 'parking-jobs')


def new_id():
    return str(uuid.uuid4())


def record_dir(park_id):
    if not UUID_RE.match(str(park_id or '')):
        raise ValueError(f'停放标识不合法: {park_id!r}')
    d = root() / str(park_id)
    if d.is_symlink():
        raise ValueError(f'停放目录是符号链接，拒绝使用: {d}')
    return d


def job_path(park_id):
    if not UUID_RE.match(str(park_id or '')):
        raise ValueError(f'停放标识不合法: {park_id!r}')
    return jobs_root() / f'{park_id}.json'


def _check_meta(m):
    if not isinstance(m, dict):
        raise ValueError('元信息不是 JSON 对象')
    for section, keys in REQUIRED.items():
        scope = m if not section else m.get(section)
        if section and not isinstance(scope, dict):
            raise ValueError(f'元信息缺段: {section}')
        for k in keys:
            value = scope.get(k)
            if section == 'task' and k == 'id' and scope.get('numberless') is True and value is None:
                continue
            if value is None or (isinstance(value, str) and not value.strip()):
                raise ValueError(f'元信息缺必填键: {section + "." if section else ""}{k}')
    if m['schema'] != 1:
        raise ValueError(f'元信息 schema 不支持: {m["schema"]!r}')
    if not UUID_RE.match(str(m['id'])):
        raise ValueError(f'元信息 id 不是合法 uuid: {m["id"]!r}')
    if not m['task'].get('numberless') and not isinstance(m['task'].get('id'), (int, str)):
        raise ValueError('元信息缺必填键: task.id')
    return m


def render(meta_block, body):
    """元信息 + 正文 -> 整份文档文本；首行标题带原编号与 uuid6，便于人眼对号。"""
    m = _check_meta(dict(meta_block))
    task = m['task']
    number = f"原#{task['id']} " if task.get("id") is not None else ""
    title = f"# {number}{task.get('title') or ''} · 停放 {m['id'][:6]}"
    return f'{title}\n\n{META_OPEN}{json.dumps(m, ensure_ascii=False, indent=2, sort_keys=True)}{META_CLOSE}\n\n{body.strip()}\n'


def split(text):
    """文档文本 -> (元信息, 正文)。

    边界用 JSON 自己的结束位置定，不字符串找 '-->'：标题或模型名里带 '-->' 时
    （JSON 字符串里合法）按字符找会截断元信息。JSON 解析不出来就是坏档。
    """
    if META_OPEN not in text:
        raise ValueError('文档里没有元信息块（session-parking-meta）')
    head, rest = text.split(META_OPEN, 1)
    try:
        m, end = json.JSONDecoder().raw_decode(rest)
    except ValueError as e:
        raise ValueError(f'元信息不是合法 JSON: {e}') from None
    tail = rest[end:].lstrip(' \t\r\n')
    if not tail.startswith('-->'):
        raise ValueError('元信息块没有闭合（-->）')
    body = tail[len('-->'):]
    return _check_meta(m), body.lstrip('\n')


def write(meta_block, body):
    """原子写文档；目录里只留 handover.md，其他文件一个都不碰但会先核对。"""
    m = _check_meta(dict(meta_block))
    d = record_dir(m['id'])
    d.mkdir(parents=True, exist_ok=True)
    extra = [p.name for p in d.iterdir() if p.name != DOC_NAME]
    if extra:
        raise ValueError(f'停放目录里只能有一份 handover.md，发现多余文件: {", ".join(sorted(extra))}')
    text = render(m, body)
    safe_save.write(d / DOC_NAME, text)
    return d / DOC_NAME


def load(park_id):
    """-> (元信息, 正文, 文档路径)；目录名与元信息 id 必须一致、目录里只能有一份文档。"""
    d = record_dir(park_id)
    if not d.is_dir():
        raise ValueError(f'没有这条停放记录: {park_id}')
    files = sorted(p.name for p in d.iterdir())
    if files != [DOC_NAME]:
        raise ValueError(f'停放目录里只能有一份 handover.md，实际: {", ".join(files) or "空"}')
    m, body = _read(d / DOC_NAME)
    return m, body, d / DOC_NAME


def _read(doc):
    """只读这一份文档 -> (元信息, 正文)；不管目录里还有没有别的文件（正在写入时会有临时文件）。"""
    park_id = doc.parent.name
    if doc.is_symlink():
        raise ValueError(f'handover.md 是符号链接，拒绝读取: {doc}')
    size = doc.stat().st_size  # 先看大小再读：坏档不该把整页拖死
    if size > MAX_DOC_BYTES:
        raise ValueError(f'停放文档太大（{size} 字节，上限 {MAX_DOC_BYTES}），拒绝读取')
    text = doc.read_text(encoding='utf-8')
    m, body = split(text)
    if m['id'] != str(park_id):
        raise ValueError(f'元信息 id 与目录名不一致: {m["id"]} ≠ {park_id}')
    return m, body


def list_all():
    """全部记录 -> [元信息 + path]；坏档单独出一行 error，不让整页挂掉。"""
    try:
        dirs = sorted(p for p in root().iterdir() if p.is_dir())
    except OSError:
        return []
    out = []
    for d in dirs:
        if not UUID_RE.match(d.name):
            continue
        try:
            m, _, path = load(d.name)
            out.append(dict(m, path=str(path)))
        except (ValueError, OSError) as e:
            out.append({'id': d.name, 'path': str(d / DOC_NAME), 'error': str(e)})
    return out


def list_of(pane):
    """只要这个会话的记录。每开一个会话都会问，所以别的存档只看文件有没有变，不重读。"""
    try:
        docs = [d / DOC_NAME for d in root().iterdir() if UUID_RE.match(d.name)]
    except OSError:
        return []
    out = []
    for doc in docs:
        try:
            if _pane_of(doc) != pane:
                continue
            out.append(dict(_read(doc)[0], path=str(doc)))
        except (ValueError, OSError):
            continue  # 坏档认不出是谁的，由 list_all 的页面去报
    return out


_PANES = {}  # 文档路径 -> (文件签名, 会话)；文件没变就不重读


def _pane_of(doc):
    st = doc.lstat()
    sig = (st.st_ino, st.st_size, st.st_mtime_ns)
    known = _PANES.get(doc)
    if known and known[0] == sig:
        return known[1]
    pane = str((_read(doc)[0].get('origin') or {}).get('pane') or '')
    _PANES[doc] = (sig, pane)
    return pane


def set_stage(park_id, stage, **fields):
    """改元信息里的阶段（文档内 + 作业文件同步），返回新元信息。"""
    m, body, path = load(park_id)
    job = read_job(park_id)  # 先读：作业文件损坏时在写任何东西之前就抛 ValueError
    m['stage'] = stage
    m.update(fields)
    write(m, body)
    job.update({'stage': stage, **fields, 'updated': m.get('updated') or m['created']})
    write_job(park_id, job)
    return m, path


def read_job(park_id):
    """不存在 -> {}；损坏（读不了/不是 JSON 对象）-> ValueError，不当成没跑过。"""
    try:
        if job_path(park_id).is_symlink():
            raise ValueError('作业文件是符号链接')
        with open(job_path(park_id), encoding='utf-8') as f:
            got = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f'作业文件损坏: {e}') from e
    if not isinstance(got, dict):
        raise ValueError('作业文件损坏: 不是 JSON 对象')
    return got


def write_job(park_id, job):
    p = job_path(park_id)
    safe_save.write(p, json.dumps(job, ensure_ascii=False, indent=2, sort_keys=True), sync=True)
    return p


def remove(park_id):
    """删除已登记意图的受控文件；锁由删除编排持有，独立 .lock 永远保留。"""
    from tower_plugins.parking.park_delete import validate_paths
    validate_paths(park_id)
    directory = record_dir(park_id)
    # 正文先清，handover 最后清；中断时 job 的 deleting 足以续做。
    job_path(park_id).with_suffix('.body.md').unlink(missing_ok=True)
    (directory / DOC_NAME).unlink(missing_ok=True)
    if directory.exists():
        directory.rmdir()
    job_path(park_id).unlink(missing_ok=True)
