"""一键接管的存储层：作业文件、交接文档、日志、独立 flock、原子写。

为什么单独一份而不复用停车场的 park_store：接管的作业形状不同（没有父子审批/释放编号，
只有「谁接管谁」的锚点），且接管的日志与锁必须能独立清理。锁永远用独立 `.lock` 文件，
不锁作业 JSON（作业文件用 tmp + os.replace 换 inode，锁在 JSON 自身上会锁到被替换的旧 inode）。
路径常量一律在调用时读环境变量：测试与多份代码可以各跑各的目录。
"""
import errno
import fcntl
import json
import os
import re
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from tower_app.features.web.core import safe_save

UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
DOC_NAME = 'handover.md'
BODY_NAME = 'body.md'
MAX_DOC_BYTES = 1024 * 1024
MAX_BODY_BYTES = 65536
SCHEMA = 1
# 状态机：正向推进只能走这条链；failed / close_failed 是终态出口（可原地重试）。
CREATED, AWAITING_DOC = 'created', 'awaiting_doc'
LAUNCHING, AWAITING_ACK = 'launching', 'awaiting_ack'
MIGRATING, CLOSING, DONE = 'migrating', 'closing', 'done'
FAILED, CLOSE_FAILED = 'failed', 'close_failed'
STAGES = (CREATED, AWAITING_DOC, LAUNCHING, AWAITING_ACK, MIGRATING, CLOSING, DONE)
TERMINAL = (DONE, FAILED, CLOSE_FAILED)
# 中间态：执行者死在半路会停在这几个状态，可以原地续跑（不新建作业、不重换代次）。
MIDWAY = (LAUNCHING, AWAITING_ACK, MIGRATING, CLOSING)
# 心跳多久没更新就当后台执行者已经死了（比最长的一次回执等待更长，不会误判在跑的作业）。
STALE_SECONDS = 900

_LOCAL = threading.local()


def repo_root():
    """仓库根：本文件在 tower_app/features/sessions/handover 下，往上四级。"""
    return Path(str(Path(__file__).resolve().parents[2]).split('/.claude/worktrees/')[0])


def _root_of(name, default):
    got = Path(os.environ.get(name) or default)
    if got.exists() and got.is_symlink():
        raise ValueError(f'接管根目录是符号链接，拒绝使用: {got}')
    return got


def jobs_root():
    """作业文件根目录：$TOWER_HANDOVER_JOBS_DIR 或 <仓库根>/.local/handover-jobs。"""
    return _root_of('TOWER_HANDOVER_JOBS_DIR', repo_root() / '.local' / 'handover-jobs')


def root():
    """交接文档根目录：$TOWER_HANDOVER_DIR 或 <仓库根>/.local/handover。"""
    return _root_of('TOWER_HANDOVER_DIR', repo_root() / '.local' / 'handover')


def log_path():
    """日志：$TOWER_HANDOVER_LOG 或 <仓库根>/.local/handover.log。"""
    return Path(os.environ.get('TOWER_HANDOVER_LOG') or repo_root() / '.local' / 'handover.log')


def _check_id(handover_id):
    if not UUID_RE.match(str(handover_id or '')):
        raise ValueError(f'接管标识不合法: {handover_id!r}')
    return str(handover_id)


def record_dir(handover_id):
    d = root() / _check_id(handover_id)
    if d.is_symlink():
        raise ValueError(f'接管目录是符号链接，拒绝使用: {d}')
    return d


def job_path(handover_id):
    return jobs_root() / f'{_check_id(handover_id)}.json'


def body_path(handover_id):
    return record_dir(handover_id) / BODY_NAME


def doc_path(handover_id):
    return record_dir(handover_id) / DOC_NAME


def new_id():
    return str(uuid.uuid4())


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S')


def log(event, **fields):
    """一行日志：时间、运行号、事件、关键输入。绝不写令牌，不写用户消息全文。"""
    row = {'at': now(), 'event': str(event)}
    for k, v in fields.items():
        if v is None or v == '':
            continue
        row[str(k)] = str(v)[:200]
    try:
        p = log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError:
        pass  # 日志写不了不能反过来毁掉接管本身


def _atomic_bytes(path, raw):
    safe_save.write(path, raw, sync=True)
    return path


def read_job(handover_id):
    """不存在 -> {}；损坏 -> ValueError（不当成「没跑过」，否则会重复关窗）。"""
    p = job_path(handover_id)
    if p.is_symlink():
        raise ValueError('接管作业文件是符号链接')
    try:
        with open(p, encoding='utf-8') as f:
            got = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ValueError(f'接管作业文件损坏: {exc}') from exc
    if not isinstance(got, dict):
        raise ValueError('接管作业文件损坏: 不是 JSON 对象')
    return got


def write_job(handover_id, job):
    if not isinstance(job, dict):
        raise ValueError('作业内容必须是 JSON 对象')
    return _atomic_bytes(job_path(handover_id), json.dumps(job, ensure_ascii=False, indent=2,
                                                          sort_keys=True).encode('utf-8'))


def update_job(handover_id, patch=None, **fields):
    """读改写作业文件；state 只能往前推（或落终态出口），不悄悄倒回。"""
    job = read_job(handover_id)
    job.update(patch or {})
    job.update(fields)
    target = str(job.get('state') or '')
    if target and target not in STAGES + TERMINAL:
        raise ValueError(f'接管状态不认识: {target!r}')
    job['updated'] = now()
    write_job(handover_id, job)
    return job


def write_body(handover_id, text):
    """交接正文：UTF-8、非空、≤64KB；写到记录目录下的 body.md。"""
    raw = str(text or '')
    if not raw.strip():
        raise ValueError('交接正文不能为空')
    data = raw.encode('utf-8')
    if len(data) > MAX_BODY_BYTES:
        raise ValueError(f'交接正文超过 {MAX_BODY_BYTES // 1024}KB')
    return _atomic_bytes(body_path(handover_id), data)


def read_body(handover_id):
    p = body_path(handover_id)
    if p.is_symlink() or not p.is_file():
        return ''
    try:
        if p.stat().st_size > MAX_BODY_BYTES:
            return ''
        return p.read_text(encoding='utf-8')
    except (OSError, ValueError):
        return ''


def write_doc(handover_id, meta, body):
    """把元信息 + 正文合成 handover.md（新会话读这一份）。"""
    if not isinstance(meta, dict) or not meta.get('id'):
        raise ValueError('文档缺少元信息')
    body = str(body or '').strip()
    if not body:
        raise ValueError('交接文档正文不能为空')
    text = (f'# 会话接管 {meta["id"][:6]} · 原 {meta.get("old_pane") or ""}\n\n'
            f'<!-- session-handover-meta\n'
            f'{json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True)}\n'
            f'-->\n\n{body}\n')
    data = text.encode('utf-8')
    if len(data) > MAX_DOC_BYTES:
        raise ValueError(f'交接文档超过 {MAX_DOC_BYTES // 1024}KB')
    return _atomic_bytes(doc_path(handover_id), data)


def read_doc(handover_id):
    p = doc_path(handover_id)
    if p.is_symlink() or not p.is_file():
        return ''
    try:
        if p.stat().st_size > MAX_DOC_BYTES:
            return ''
        return p.read_text(encoding='utf-8')
    except (OSError, ValueError):
        return ''


def active_job_for(pane_id):
    """同一条会话上还没到终态的作业；有就挡住重复发起（连点会建多个作业互相覆盖迁移）。"""
    want = str(pane_id or '')
    if not want:
        return None
    for job in list_jobs():
        if str(job.get('old_pane') or '') != want:
            continue
        if str(job.get('state') or '') not in STAGES or str(job.get('state') or '') in TERMINAL:
            continue  # 终态（done/failed/close_failed）与坏档都不挡重试
        return job
    return None


def _pid_alive(pid):
    """信号 0 只查存在，不发信号；没权限说明进程在（别的用户起的）。"""
    try:
        os.kill(int(pid), 0)
        return True
    except (ProcessLookupError, OverflowError, ValueError, TypeError):
        return False
    except PermissionError:
        return True


def _age_seconds(stamp, now_text=None):
    """作业里写的时间（本机本地时间串）-> 距现在的秒数；读不懂返回 None。"""
    try:
        got = time.mktime(time.strptime(str(stamp or ''), '%Y-%m-%dT%H:%M:%S'))
        base = time.mktime(time.strptime(str(now_text or now()), '%Y-%m-%dT%H:%M:%S'))
    except (ValueError, TypeError, OverflowError):
        return None
    return base - got


def worker_alive(job, now_text=None):
    """后台执行者还活着吗：心跳过期一律当死了（pid 会被复用，光看 pid 会永久锁死）。"""
    worker = (job or {}).get('worker') or {}
    beat = worker.get('beat') or worker.get('at')
    age = _age_seconds(beat, now_text)
    if age is None or age >= STALE_SECONDS:
        return False
    pid = worker.get('pid')
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    return _pid_alive(pid)


def recoverable(job, now_text=None):
    """这条作业是不是「停住了但没人管」——只有这种才允许原地续跑或解锁，也只有这种进 stuck。

    中间态照旧看心跳；另外把「废弃的等正文」也算上：旧会话发起后没交正文就退出，这条作业
    再等也不会有结果，必须能在 `stuck` 里被发现，否则只剩手改作业文件一条路。
    """
    job = job or {}
    state = str(job.get('state') or '')
    if state == AWAITING_DOC:
        return abandoned_awaiting_doc(job, now_text)
    if state not in MIDWAY:
        return False
    return not worker_alive(job, now_text)


def heartbeat(handover_id, pid=None, **fields):
    """执行者心跳：worker.beat 刷新到此刻、pid 记本次执行者。长等待里也要定期打。"""
    job = read_job(handover_id)
    worker = dict(job.get('worker') or {})
    worker['pid'] = int(pid or os.getpid())
    worker.setdefault('at', now())
    worker['beat'] = now()
    job.update(fields)
    job['worker'] = worker
    job['updated'] = now()
    write_job(handover_id, job)
    return job


def revive(handover_id, holder=0):
    """把没人管的中间态作业交回给新的后台执行者：心跳清零、原因清空、从最近的能动阶段续跑。

    不动代次、不动正文哈希、不动已迁移标记：续跑认的是同一次接管（旧代次仍然对得上）。
    holder 是当前进程 pid：先占住心跳再放锁去拉子进程，连点两次时第二下会看到「执行者还在跑」。
    人工解锁过的作业已经作废：续跑不许把它救回来（否则等于复活一条已宣布无效的接管）。
    """
    job = read_job(handover_id)
    if not job:
        raise ValueError(f'接管作业不存在：{handover_id}')
    if job.get('unlocked'):
        raise ValueError('这条接管已经人工解锁作废，不能续跑；要接管请重新发起')
    state = str(job.get('state') or '')
    if state not in MIDWAY + (FAILED, CLOSE_FAILED):
        raise ValueError(f'接管作业 {state or "无状态"} 不在可续跑状态')
    if state in MIDWAY and worker_alive(job):
        raise ValueError('这条接管的执行者还在跑，不重复拉起')
    resumed = int(job.get('resumed') or 0) + 1
    worker = {'pid': int(holder), 'at': now(), 'beat': now()} if holder else {}
    return update_job(handover_id, state=state if state in MIDWAY else LAUNCHING,
                      reason='', worker=worker, resumed=resumed, resumed_at=now())


# 窗口实况的四种结论（发提示、迁移、关窗、解锁共用一套判断，不许各写一份）：
# live    窗口在、里面跑的**正是登记的那条会话**；
# gone    读得到 pane 列表、里面确实没这个窗口号（窗口真的没了）；
# other   窗口还在，但里面是**另一条会话**（窗口号被复用）；
# unknown 读不到实况，或窗口在但会话身份读不出来、作业也没登记会话 id。
LIVE, GONE, OTHER, UNKNOWN = 'live', 'gone', 'other', 'unknown'


def _live_row(rows, pane):
    """pane 列表里找这个窗口号那一行（找不到返回 None）。"""
    return next((row for row in rows if row.get('pane_id') == pane), None)


def side_state(job, side):
    """按作业登记的窗口读实况：{'where': live/gone/other/unknown, 'pane', 'want', 'got',
    'readable', 'live'}。**唯一**的窗口身份判据，runner 与解锁都走这里。

    readable=False 只有一种情况：herdr 问不到。那时既不判 gone 也不判 other——读不清
    不等于不在、更不等于换了人，一律 unknown，让调用方按「认不出」处理（宁可停下等人看）。
    """
    from tower_app.features.sessions import session_live as park_live
    job = job or {}
    pane = str(job.get(f'{side}_pane') or '')
    want = str(job.get(f'{side}_session') or '')
    blank = {'pane': pane, 'want': want, 'got': '', 'readable': True, 'live': {}}
    if not pane:
        return {**blank, 'where': UNKNOWN}
    try:
        rows = park_live.panes(pane.split(':', 1)[0])
    except (RuntimeError, OSError, ValueError):
        return {**blank, 'where': UNKNOWN, 'readable': False}
    row = _live_row(rows, pane)
    if row is None:
        return {**blank, 'where': GONE}
    got = park_live.row_session(row)
    live = {'runtime': row.get('agent') or '', 'cwd': row.get('cwd') or '',
            'session': got, 'status': row.get('agent_status') or ''}
    if not got or not want:
        # 窗口在却读不出身份，或作业根本没登记会话 id：都认不出是谁，绝不当成「已确认」。
        return {**blank, 'where': UNKNOWN, 'got': got, 'live': live}
    return {**blank, 'where': LIVE if got == want else OTHER, 'got': got, 'live': live}


def new_session_state(job):
    """那次接管起的新会话还在不在场：'live' / 'gone' / 'unknown'（读不到实况）。

    现场遗留作业是 'gone'：窗口早没了，那条新会话不会再来回执，留着只会在按钮上永久 409。
    读不到实况时一律 'unknown'，解锁按拒处理——宁可让人再来一次，也不能把活着的接管解掉。
    窗口还在但里面是**另一条会话**（窗口号被复用）也算 'gone'：那次起的新会话确实不在了，
    留着的只是个空壳窗口，解锁不会伤到活着的接管。
    """
    job = job or {}
    if not str(job.get('new_pane') or ''):
        return GONE
    where = side_state(job, 'new')['where']
    return GONE if where == OTHER else where


def _awaiting_doc_gate(job, now_text=None):
    """「等正文僵尸」那半边与窗口无关的判据：形状对 -> 空串，否则说清为什么不判。

    零进展且登记了会话身份：正文/新窗/成功迁移步骤/活着的执行者都没有。
    没登记 `old_session` 或 `old_pane` 就判不出「窗口里换没换人」，一律按「还不能定」处理。
    """
    job = job or {}
    if str(job.get('state') or '') != AWAITING_DOC or job.get('unlocked'):
        return '这条接管不是在等正文，或已经作废过了'
    if job.get('doc') or str(job.get('new_pane') or '') or str(job.get('new_session') or ''):
        return '这条接管已有正文、新窗、迁移进展或执行者还活着，不能作废'
    if not str(job.get('old_session') or '') or not str(job.get('old_pane') or ''):
        return '这条接管没登记旧窗口的会话身份，判不了窗口里还是不是它，不能作废'
    if has_progress(job) or worker_alive(job, now_text):
        return '这条接管已有正文、新窗、迁移进展或执行者还活着，不能作废'
    return ''


def _awaiting_doc_untouched(job, now_text=None):
    """`_awaiting_doc_gate` 的布尔形式（形状与零进展都对）。"""
    return not _awaiting_doc_gate(job, now_text)


def supersede_verdict(job, now_text=None):
    """**一次**窗口实况快照定下这件事该怎么办：`{'ok','why','mode','live'}`。

    拒绝理由、作废走法、重发要对齐的会话 id 全部取自同一份 `side_state(job, 'old')` 快照。
    分两次读（先判拒、再取走法）会出现「判拒时窗口还是 `other`，紧跟着落 `unlocked` 时
    已经变回 `live`」的空隙：照第二份读数写就等于把一条还活着、可能正在交正文的接管作废。
    所以锁内只许读一次，判拒、定 mode、取 sid 都用它。

    - `other`：窗口里已是另一条会话 -> `mode='resend'`，`live` 是那条会话的 id；
    - `gone`：窗口真的没了 -> `mode='pick'`，只作废，让人重新选会话；
    - `live` / `unknown`：不 ok，`why` 说清是「还在等正文」还是「读不清实况」。
    """
    why = _awaiting_doc_gate(job, now_text)
    if why:
        return {'ok': False, 'why': why, 'mode': '', 'live': ''}
    got = side_state(job, 'old')
    where = got['where']
    if where == OTHER:
        return {'ok': True, 'why': '', 'mode': 'resend',
                'live': str((got.get('live') or {}).get('session') or '')}
    if where == GONE:
        return {'ok': True, 'why': '', 'mode': 'pick', 'live': ''}
    if where == LIVE:
        return {'ok': False, 'why': '旧会话还在窗口里等交正文，不能作废', 'mode': '', 'live': ''}
    return {'ok': False, 'why': '读不到窗口实况，判不了这次接管还在不在，先别作废',
            'mode': '', 'live': ''}


def abandoned_awaiting_doc(job, now_text=None):
    """这条作业是不是「旧会话发起后、交正文前就退出了」，再也不会有人来交正文。

    这种作业停在 `awaiting_doc`：没有正文、没起过新窗、一步没迁、后台执行者从来没被拉起过。
    它挡死按钮、又不进 stuck（stuck 只看中间态），现场唯一的出路是有人手改作业文件。

    判据只认**旧端窗口的硬证据**，且要求读到的是可信完整的 pane 列表（`unknown` 一律不算）：
    - `gone`：列表读得到、里面确实没这个窗口号；
    - `other`：窗口号还在，但里面已是**另一条会话**（登记的那条旧会话确实不在了）。
    `live`（旧会话还在、正等它交正文）与 `unknown`（读不清/没登记会话 id）一律保持等待：
    绝不凭作业年龄、也绝不凭「读失败」认定一条接管作废。
    """
    return supersede_verdict(job, now_text)['ok']


def supersede_refusal(job, now_text=None):
    """这条「等正文」作业为什么不能就地作废（空串表示可以）。判据与 `supersede_verdict` 同一份。"""
    return supersede_verdict(job, now_text)['why']


def supersede_awaiting_doc(handover_id):
    """把一条「再也等不到正文」的作业作废（写 `unlocked`），返回 (作业, mode, 窗内会话)。

    mode 来自锁内那一次快照（见 `supersede_verdict`）：
    - `resend`：旧端 `other`（窗口里已是另一条会话）→ 作废后可以就地新建重发，但只许在
      窗内那条会话（第三个返回值）与调用方当场核到的会话**逐字相同**时重发；
    - `pick`：旧端 `gone` → 只作废，必须让人重新选会话，绝不替他挑一个窗口重发。

    核准必须在作业 `operation` 内重读（与 `unlock` 同一纪律）：拿锁前的读数可能已经过期，
    照旧读数写 `unlocked` 会把一条正在被别的执行者推进的作业宣布作废。锁内快照若已变回
    `live`/`unknown`，`supersede_verdict` 直接拒，一个字都不写。
    已作废的作业重入是幂等空操作；不满足判据就抛 `ValueError`（调用方回 409 让人看）。
    """
    with operation(handover_id):
        job = read_job(handover_id)
        if not job:
            raise ValueError(f'接管作业不存在：{handover_id}')
        if job.get('unlocked'):
            mode = 'resend' if str(job.get('new_pane') or '') else 'pick'
            live = ''
        else:
            verdict = supersede_verdict(job)
            if not verdict['ok']:
                raise ValueError(verdict['why'])
            mode, live = verdict['mode'], verdict['live']
            job = update_job(handover_id, state=FAILED, worker={}, unlocked=now(),
                             reason='旧会话发起后没交正文就退出了：这次接管作废（%s）'
                                    % ('可直接重发' if mode == 'resend' else '请重新选择会话'))
    log('supersede.awaiting_doc', run=handover_id, mode=mode)
    return job, mode, live


def unlock_refusal(job):
    """这条作业为什么不允许解锁（空串表示可以）。CLI 列表与解锁本身共用同一判据。

    注意 failed 是**可解锁**的：失败但一步没迁、新会话也没了（`new_pane` 还留着）的作业，
    按钮会一直拿它去续跑一个已经不在的窗口，必须能被明确作废。
    停在 `awaiting_doc` 的废弃作业（旧会话发起后没交正文就退出）同样可解锁：它没有新窗，
    `new_session_state` 会读成「没登记 → gone」，那不算证据，因此这里单独判旧端。
    """
    job = job or {}
    state = str(job.get('state') or '')
    if job.get('unlocked'):
        return '这条接管已经人工解锁作废，不用再解锁'
    if state == DONE:
        return '这条接管已经完成，不用解锁'
    if state == CLOSE_FAILED:
        return '这条接管已经迁移完成、只差关掉旧窗口，请用续跑（resume）而不是解锁'
    if any((v or {}).get('ok') for v in dict(job.get('migrated') or {}).values()):
        return '这条接管已经迁移了一部分，请用续跑（resume）而不是解锁'
    if state == AWAITING_DOC:
        if abandoned_awaiting_doc(job):
            return ''
        return '这条接管还在等旧会话提交正文（旧会话仍在窗口里，或读不到窗口实况），先别解锁'
    where = new_session_state(job)
    if where == LIVE:
        return '这条接管起的新会话还在窗口里，请用续跑（resume）而不是解锁'
    if where == UNKNOWN:
        return '判不了这条接管起的新会话还在不在（读不到 herdr 实况，或窗口在但身份读不出），先别解锁'
    if worker_alive(job):
        return '这条接管的执行者还在跑，不解锁'
    return ''


def unlock(handover_id):
    """人工解锁：只放行「没迁过任何一步、执行者死了、新会话也不在场」的僵尸作业。

    这类作业没有任何可续跑的东西（正文在、新会话没了），留着只会一直挡重试。
    迁移过半必须走续跑（否则半截迁移晾在原地）；新会话还在窗口里等提示的也必须续跑
    （解锁后重新发起会起第二条新会话）。
    **核准与写入必须在作业 operation 内重读**：拿锁前的判断可能已经过期（别的执行者刚推进了
    作业），照着旧读数写 unlocked 会把一条正在迁移的作业宣布作废。
    """
    with operation(handover_id):
        job = read_job(handover_id)
        if not job:
            raise ValueError(f'接管作业不存在：{handover_id}')
        if job.get('unlocked'):
            log('unlock.again', run=handover_id)
            return job  # 已经作废过：重复解锁是幂等空操作，不改写作废时刻
        why = unlock_refusal(job)
        if why:
            raise ValueError(why)
        got = update_job(handover_id, state=FAILED, worker={}, unlocked=now(),
                         reason='人工解锁：未迁移、新会话已不在场，可重新发起')
    log('unlock', run=handover_id)
    return got


def abandon_refusal(job):
    """用户说「不换了」时能不能停：一步没迁、执行者没在跑；空串表示可以。
    和 unlock 不同：这是用户当面放弃，新会话还在窗口里也放行（窗口留给人处理）。"""
    job = job or {}
    if job.get('unlocked'):
        return '这次已经取消了'
    if str(job.get('state') or '') not in (AWAITING_DOC, FAILED) + MIDWAY:
        return '这次已经换完了，不能取消'
    if any((v or {}).get('ok') for v in dict(job.get('migrated') or {}).values()):
        return '已经换了一部分，请点重试把它做完'
    if worker_alive(job) and str(job.get('state') or '') != FAILED:
        return '新会话正在启动，这会儿不能取消'
    return ''


def abandon(handover_id):
    """用户取消：作废这条作业（之后旧会话再交正文会被拒），旧会话不动。"""
    with operation(handover_id):
        job = read_job(handover_id)
        if not job:
            raise ValueError(f'接管作业不存在：{handover_id}')
        if why := abandon_refusal(job):
            raise ValueError(why)
        got = update_job(handover_id, state=FAILED, worker={}, unlocked=now(), reason='已取消')
    log('abandon', run=handover_id)
    return got


@contextmanager
def pane_operation(pane_id):
    """按 pane 串行：连点两下 POST 只会有一个建作业或续跑，另一个等前一个做完再判。

    锁是独立 `<pane>.lock` 文件（作业 JSON 会被 os.replace 换 inode，不能锁它）；
    不同 pane 各锁各的，互不排队。
    """
    name = ''.join(ch for ch in str(pane_id or '') if ch.isalnum() or ch in '_-')
    if not name:
        raise ValueError(f'pane 号不合法: {pane_id!r}')
    path = jobs_root() / f'pane-{name}.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError('接管 pane 锁是符号链接')
    with open(path, 'a+', encoding='utf-8') as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def has_progress(job):
    """这条作业已经动过现场了吗：起了新会话，或迁移过至少一步。

    动过就不能再新建作业重放一次（会起第二条新会话、把迁移覆盖一遍），只能原地续跑。
    人工解锁过的作业是「这次作废」：它不算还能续跑的现场，重新发起走新作业。
    """
    job = job or {}
    if job.get('unlocked'):
        return False
    if str(job.get('new_pane') or '') or str(job.get('new_session') or ''):
        return True
    return any((step or {}).get('ok') for step in dict(job.get('migrated') or {}).values())


def reusable_for(pane_id):
    """这条会话上「停下来了但已经动过现场」的作业（最近建的优先）；没有返回 None。"""
    want = str(pane_id or '')
    if not want:
        return None
    hits = [job for job in list_jobs()
            if str(job.get('old_pane') or '') == want
            and str(job.get('state') or '') in (FAILED, CLOSE_FAILED) and has_progress(job)]
    return max(hits, key=lambda job: str(job.get('created') or '')) if hits else None


def list_jobs():
    """全部作业（新建在前）；坏档给一行 error，不让列表整体失败。"""
    try:
        files = sorted(jobs_root().glob('*.json'), reverse=True)
    except OSError:
        return []
    out = []
    for p in files:
        if not UUID_RE.match(p.stem):
            continue
        try:
            out.append(read_job(p.stem))
        except (OSError, ValueError) as exc:
            out.append({'id': p.stem, 'state': 'broken', 'reason': str(exc)})
    return out


def acquire(handover_id, blocking=False, reentrant=False):
    """作业独立 flock；同线程可重入。返回 None 表示别的执行者正持有。"""
    job_path(handover_id)  # 先校验 uuid，不能让锁文件路径越界
    if getattr(_LOCAL, 'pid', None) != os.getpid():
        _LOCAL.pid, _LOCAL.held = os.getpid(), {}
    held = getattr(_LOCAL, 'held', None)
    if held is None:
        held = _LOCAL.held = {}
    if handover_id in held:
        if not reentrant and not held[handover_id][2]:
            return None
        held[handover_id][1] += 1
        return handover_id, held[handover_id][0]
    path = jobs_root() / f'{handover_id}.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError('接管作业锁是符号链接')
    fh = open(path, 'a+', encoding='utf-8')
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    except OSError as exc:
        fh.close()
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return None
        raise
    held[handover_id] = [fh, 1, 0]
    return handover_id, fh


def release_lock(token):
    if token is None:
        return
    handover_id, fh = token
    held = _LOCAL.held
    held[handover_id][1] -= 1
    if held[handover_id][1]:
        return
    del held[handover_id]
    fcntl.flock(fh, fcntl.LOCK_UN)
    fh.close()


class BusyError(ValueError):
    """作业锁已被别的执行者持有（不是文档坏了）。"""


@contextmanager
def operation(handover_id):
    token = acquire(handover_id, reentrant=True)
    if token is None:
        raise BusyError('这条接管正在被处理')
    _LOCAL.held[handover_id][2] += 1
    try:
        yield
    finally:
        _LOCAL.held[handover_id][2] -= 1
        release_lock(token)
