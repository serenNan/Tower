"""给会话派活、查进度，个人和工作的都行；按实时 pane 定位，台账和状态快照只补充展示信息。"""
import argparse
import difflib
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tower_app.features.sessions import session_wake
from tower_app.features.web.core import mirror_plugins as plugins, safe_save
from . import ROOT, hubs, log, operation, panes, sid
from . import voice_brief as brief, voice_confirm as pending, voice_diary as diary, voice_follow as follow, voice_front_ctl as front, voice_habits as habits, voice_held as held, voice_judge as judge, voice_look as look, voice_names as names, voice_numbers as numbers, voice_pages as pages, voice_quiet as quiet, voice_risk as risk, voice_testbox as testbox, voice_wake as wake
from . import voice_replies
from .voice_aim import HUBS
from .cast import CAST, persona, switch
from .voice_web_audio import SAID

_sending = ThreadPoolExecutor(4, 'voice-send')      # 先应声、后投递的，免得一位总管卡住耽误另一位
AT_ONCE = {**dict.fromkeys(('确认', '确认发送', '发送', '发吧'), '发'), **dict.fromkeys(('取消', '算了', '不发', '别发', '不要'), '不发')}      # 最短的几个词不等模型；模型没答上来也只认它们
ONLY_ASKS, RESEND = '只是问', '补发'      # 前台在 send 后面多写的这一栏
# 把关没赶上、前台又说「只是问」时的底线：话里有一点像要办事的就照旧先问，宁可多问
DOES = re.compile('把|让|叫|再|顺|直接|就[去给把]|给(?!我)|钱|款|付|买|订|账号|密码|抹|卸|关|停|清|换|改|退|签|约|报名|扔|就')
PLAINLY = re.compile('确认|确定|同意|发')      # 锁着屏、念到一半、隔了一会儿：要有这几个字才发
# 整句只在问派出去的活做完没有；夹着会话名、作业这类别的词，或说的是「我做完」就不算，交给前台判断
_ASKING = '(?=.*(?:谁|哪|几|么|吗|咋|有没有|结果呢$|没有?[啊呀呢]*$))(?!.*我(?!(?:刚才|刚)*派))'
_ABOUT = '(?:我|那|这|个|些|刚才|刚|派|出去|的|活|任务|会话|谁|哪|几|都|已经|现在|有没有|有|什么)*'
_TAIL = '(?:了|没有|没|吗|么|呢|啊|呀|出来|怎么样|咋样)'
ASK = re.compile(f'{_ASKING}{_ABOUT}(?:(?:(?:做|干|弄)完|搞定|完成){_TAIL}+|(?:结果|(?:活|任务|会话)(?:怎么样|咋样)){_TAIL}*)')
NODDED = re.compile(r'(?:嗯|哦|噢|喔|知道了|[啊呀，,。.！!…\s])+')      # 光应了一声；「可以」「行」是在答话，不算
ASKING = re.compile(r'等你|你拍|你做|确认|[？?吗]|(\w)不\1|还是')                  # 进展里在问用户
REMIND = '（招呼要应；不是对你说的、听不出在说什么的只回「……」；三十字内）'
DAYS = '一二三四五六日'
_told, _draft = (None, {}, '', '', ''), None      # 前台已经知道的现状：哪个前台、每个会话那一行、停放清单、刚派活、待测单；_draft 多一项从这句起扮演谁


def _told_file():
    return Path(os.getenv('TOWER_LOG_DIR') or ROOT/'.local')/'voice-told.json'


def _load_told(front_id):
    global _told
    if not front_id:
        return {}, '', '', ''
    if _told[0] == front_id and len(_told) >= 5:
        return _told[1], _told[2], _told[3], _told[4]
    data = _read(_told_file())
    if data.get('front_id') == front_id and isinstance(data.get('known'), dict):
        known = {k: tuple(v) for k, v in data['known'].items() if isinstance(v, list) and len(v) == 4}
        _told = (front_id, known, str(data.get('parked') or ''), str(data.get('lately') or ''), str(data.get('testbox') or ''))
        return _told[1], _told[2], _told[3], _told[4]
    return {}, '', '', ''


def _save_told():
    if not _told[0]:
        return
    try:
        path = _told_file()
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        payload = dict(front_id=_told[0], known={k: list(v) for k, v in _told[1].items()},
                       parked=_told[2], lately=_told[3], testbox=_told[4])
        safe_save.write(path, json.dumps(payload, ensure_ascii=False), mode=0o600)
    except OSError as error:
        log('前台已知现状没存下 '+type(error).__name__, -1)
OWNED_S = 15       # 归属只沿用到用户这句话派出去为止
WAITING = ('blocked', 'waiting', '等用户', '卡住', '等确认')
NUMBER = re.compile(r'^#([a-zA-Z]+|\d+)(?![a-zA-Z0-9])')


def _read(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (ValueError, OSError) as error:
        log('快照读取失败 '+type(error).__name__, -1)
        return {}


def _owned_file():
    return pending._folder()/'.personal'


def _owned(reuse):
    """归个人的窗口。重算要两三秒；reuse 时沿用后台随用户这句话刚算好的。"""
    saved = _read(_owned_file()) if reuse else {}
    if time.time() < saved.get('until', 0):
        return set(saved['panes'])
    found = {pid for pid, hub in hubs().items() if hub == 'personal'}
    with pending._locked():
        safe_save.write(_owned_file(), json.dumps(dict(panes=sorted(found), until=time.time()+OWNED_S)))
    return found


def _titles():
    """插件给自己名下会话起的名字和职责 -> {sid: (中文名, 职责)}；读不到返回空 dict，不挡语音。"""
    try:
        return plugins.ask('session.titles', default={}, off=True)
    except Exception as error:
        log('会话名读取失败 '+type(error).__name__, -1)
        return {}


def _key(session):
    """会话 id；pi 醒着时给的是会话文件路径，休眠记下的是 id，取成一样的才好比。"""
    return Path(str(session or '')).name.removesuffix('.jsonl').rsplit('_', 1)[-1]


def _open_panes():
    """开着的窗口；休眠的助手退了、窗口还在，用休眠时记下的助手和会话 id 补上，标 asleep_here，排在最后。"""
    notes = session_wake.list_sleeping()
    awake, asleep_here = [], []
    for pane in panes():
        note = None if pane.get('agent') else notes.get(pane['pane_id'])
        if note and note.get('runtime'):
            kept = note['runtime'] == 'pi' and note.get('session_path') or note.get('sid') or ''      # pi 醒来报的是会话文件：记成一样的，回复才接得上
            asleep_here.append(dict(pane, agent=note['runtime'], agent_status='idle', session_id=kept, nap_name=note.get('name') or '', asleep_here=True))
        else:
            awake.append(pane)
    return awake+asleep_here


def _sessions(reuse=False):
    """全部会话，休眠的也在、排在最后；同名的有醒着的，就只算醒着的。"""
    awake = set()
    for row, pane in _rows(reuse):
        if row.get('sleeping') and (names.spoken(row['title']) in awake or row['title'] == row['pane_id']):
            continue
        if not row.get('sleeping'):
            awake.add(names.spoken(row['title']))
        yield row, pane


def _rows(reuse):
    """personal 分得出是个人还是工作的，判不出来的按工作算。插件名下的会话始终归个人并带职责。"""
    tasks = _read(Path(os.getenv('TOWER_TASKS_FILE') or ROOT/'.local/tasks.json')).get('tasks') or []
    active = {task.get('pane'):task for task in tasks if isinstance(task, dict)
              and task.get('state') not in ('closed','parked','archived')}
    folder = Path(os.getenv('TOWER_BOARD_STATUS_DIR') or ROOT/'.local/board-status')
    personal = _owned(reuse)
    titles = _titles()
    for pane in _open_panes():
        if not pane.get('agent') or pane.get('agent_status') in ('exited','dead') or pane.get('label') == front.label():
            continue
        pid = pane['pane_id']
        session = sid(pane)
        task = active.get(pid, {})
        if session and task.get('session') not in (None, '', session):
            task = {}
        session = session or task.get('session') or ''
        named = titles.get(session)
        key = _key(session)
        state = _read(folder/f'{key}.json') if re.fullmatch(r'[\w-]+', key) else {}
        label = pane.get('label') or ''
        title = named[0] if named else (task.get('title') or label or pane.get('nap_name') or pid)
        prefix = NUMBER.match(label) or NUMBER.match(title)
        number = '' if named else (prefix[1] if prefix else str(task.get('id') or '').lstrip('#'))
        waiting = state.get('awaiting', task.get('awaiting')) or ''
        status = state.get('state') or pane.get('agent_status') or task.get('state') or '未知'
        busy, updated = pane.get('agent_status') in ('working','busy','running'), follow.stamp(state.get('updated'))
        idle, failed = quiet.look(state.get('transcript') or session, busy)
        yield dict(id=number, title=title, pane_id=pid, agent=pane['agent'], status=status, personal=bool(named) or (pid in personal),
                   sleeping=bool(pane.get('asleep_here')), busy=busy, updated=updated, idle=idle, failed=failed,
                   last_line=state.get('last_line') or '', awaiting='' if waiting == '无' else str(waiting),
                   company=str(task.get('company') or ''), problem=named[1] if named else str(task.get('problem') or '')), pane


def _name(row):
    return (f"#{row['id']} " if row['id'] and not NUMBER.match(row['title']) else '') + row['title']


@operation
def summary():
    mine = [row for row, pane in _sessions() if row['personal']]
    rows = [row for row in mine if not row.get('sleeping')]
    rows.sort(key=lambda row: quiet.STATES.index(_session_state(row)))
    waiting = [brief.name(row['title']) for row in rows if row['awaiting'] and _session_state(row) == quiet.ASKING]
    urgent = ''.join(f'{len(some)}个{state}：'+'、'.join(some[:3])+'，' for state in (quiet.FAILED, quiet.QUIET) if (some := [brief.name(row['title']) for row in rows if _session_state(row) == state]))
    spoken = f'{len(rows)}个个人会话，' + urgent + (f'{len(waiting)}个在等你：'+'、'.join(waiting[:3]) if waiting else '没有在等你的') + (f'，另有{len(mine)-len(rows)}个休眠' if len(mine) > len(rows) else '')
    return dict(spoken=spoken, sessions=[
        dict({key: row[key] for key in ('id', 'title', 'pane_id', 'agent', 'status', 'busy')},
             awaiting=row['awaiting'][:160], result=brief.shorten(row['last_line'], 40)) for row in rows])


def _everyone(reuse=False):
    """全部会话；查不清归属时返回空，附带信息和纠错都不能挡住用户说话。"""
    try:
        return [row for row, pane in _sessions(reuse)]
    except RuntimeError as error:
        log('会话现状读取失败 '+type(error).__name__, -1)
        return []


def _plain(text):
    """会话自己写的内容去掉括号和换行，免得提前收尾、冒充用户的话。"""
    return ' '.join(re.sub('[（）()；]', ' ', text).split())


def _results():
    try:
        return news(reuse=True, asked=True)           # 用户在等回话，归属沿用刚查过的
    except RuntimeError as error:
        log('会话结果读取失败 '+type(error).__name__, -1)


def asked(text, still=lambda: True):
    """问「做完没、有结果没」：派出去的活有结果就领走直接答，不等前台想；没念成要用 follow.back 还。没有结果返回 None，照常交给前台。"""
    item = _results() if ASK.fullmatch(risk.words(text)) else None
    return item if item and still() and follow.take(item['ids'], asked=True) else None


def knows(pane):
    """刚拼的那份已经送到，下一句只说有变化的。"""
    global _told
    if _draft and _draft[0] == sid(pane):
        _told = _draft[0], _draft[1], _draft[3], _draft[4], _draft[5]
        _save_told()
        if _draft[2] is not None:
            front.play(_draft[2])


def _called(row):
    return ('' if row['personal'] else names.WORK)+_plain(names.NUMBER.sub('', row['title']))


LEGEND = '名字后面〔〕里是这个会话的编号、是不是置顶，不念出来；他说「会话四」「4号」「会话 D」，指的是标着那个编号的，个人、工作两边都找，不是排第几个；'
TAG = re.compile(r'〔[^〕]*〕')
NUMBERED = re.compile(r'(?:会话)?\s*#?([a-zA-Z]|\d+|[一二三四五六七八九十])\s*号?')      # 前台常把编号写成「会话二」


def _tagged(row, pins):
    """名字后面标上编号、是不是置顶：他说「会话四」「置顶的那几个」时前台自己对得上。"""
    tags = [row.get('id') and row['id']+'号', row.get('pane_id') in pins and '置顶']
    return _called(row)+(f'〔{"，".join(filter(None, tags))}〕' if any(tags) else '')


def _pins():
    scripts = str(Path(__file__).resolve().parents[3] / 'skills/central-hub/scripts')
    if scripts not in sys.path:
        sys.path.append(scripts)
    from tower_app.features.web.home import mirror_pins      # 会带上网页那套，用到才取
    return set(mirror_pins.load())


def _about(row):
    """台账里记的职责与所属公司：帮前台把没点名的任务对上会话。"""
    raw = str(row.get('company') or '')
    company = '' if raw in ('', '通用') else raw
    problem = brief.shorten(row.get('problem') or '', 36)
    return _plain('，'.join(part for part in (company, problem) if part))


def _parked():
    """复用停放存档：最近停放的会话标题，方便前台判断要不要唤醒。"""
    try:
        rows = plugins.ask('session.parked_records', default=()) or ()
        recs = [r for r in rows if isinstance(r, dict) and r.get('stage') == 'parked']
    except Exception as error:
        log('停放清单读取失败 '+type(error).__name__, -1)
        return ''
    recs.sort(key=lambda r: str(r.get('created') or ''), reverse=True)
    items = []
    for rec in recs[:15]:
        task = rec.get('task') or {}
        title = _plain(names.NUMBER.sub('', str(task.get('title') or '')))
        if not title:
            continue
        prefix = '' if task.get('hub') == 'personal' else names.WORK
        items.append(prefix + title)
    return '；'.join(dict.fromkeys(items))


def _session_state(row):
    if row.get('sleeping'):
        return quiet.ASLEEP
    if row.get('failed'):
        return quiet.FAILED
    if row['busy'] and row.get('idle'):      # 又跑起来了，上一轮留下的「等你」不算
        return quiet.QUIET
    if row['awaiting'] or row['status'] in WAITING:
        return quiet.ASKING
    return quiet.RUNNING if row['busy'] else quiet.IDLE


def _details(rows):
    """每个会话后面那一句：等用户的写等什么，没动静的写多久，在等下级的写等谁。-> {窗口: 一句}"""
    ties = quiet.ties(rows, _pane_parents(), _session_state, _called)
    found = {}
    for row in rows:
        state = _session_state(row)
        said = {quiet.FAILED: '接口报错后没再动', quiet.QUIET: quiet.span(row.get('idle') or 0)+'没动静', quiet.RUNNING: ''}.get(state)
        if said is None:
            said = brief.shorten(row['awaiting'], 32) or brief.shorten(row['last_line'], 28)
        found[row.get('pane_id')] = _plain('，'.join(filter(None, (said, ties.get(row.get('pane_id'))))))
    return found


def _listed(now, parked=''):
    """头一回给的全部会话：个人的在前，工作的另起一段；停放清单附在最后。"""
    parts = []
    for kind, mine in (('个人会话', True), ('工作会话', False)):
        some = [one for one in now.values() if one[0].startswith(names.WORK) != mine]
        groups = {state: [name+(about and f'［管：{about}］')+(detail and '：'+detail) for name, at, detail, about in some if at == state] for state in quiet.STATES}
        if some:
            parts.append(f'{kind}{len(some)}个。'+'。'.join(f'{state}{len(items)}个：'+'；'.join(items) for state, items in groups.items() if items))
    if parked:
        parts.append('停放的会话：'+parked)
    return LEGEND+'。'.join(parts)


def _seeing(rows, at, on):
    """用户屏幕上正开着的会话或页面。"""
    row = next((row for row in rows if at and row.get('pane_id') == at), None)
    page = pages.title(on) if on and not (at and on.startswith('/s/')) else ''
    if row:
        return page+('里的' if page else '')+'会话「'+_called(row)+'」'
    return page or ('一个工作会话' if at else '')


BARE = str.maketrans('（）()', '，，，，')      # 口吻本身框在括号里，里面再有括号会提前收尾


def _manner(words):
    return '从这句起，'+' '.join(words.split()).translate(BARE) if words else '照平常说话，不再扮演谁。'


def _role(voice):
    """这句附上的口吻，和前台听过之后在扮演谁：换了人、改了人设才给全文，平时只提名字；一直没扮演就什么都不附。"""
    if voice is None:                    # 电话没有选声音这回事
        return '', None
    words = persona(voice)
    now = [voice, words] if words else []
    if now == front.playing():
        return (f'（口吻：{CAST[voice]["name"]}）' if words else ''), now
    return f'（口吻：{_manner(words)}）', now


def _since():
    """Tower 网页服务是几时起来的；不在那个进程里（测试、别的入口）或查不到就是空的。"""
    if Path(sys.argv[0]).name != 'mirror_server.py':
        return ''
    try:
        ran = subprocess.run(['ps', '-o', 'lstart=', '-p', str(os.getpid())], capture_output=True, text=True, timeout=3, env={**os.environ, 'LC_ALL': 'C'})
        log('查网页服务启动时间 ps', ran.returncode)
        return time.strftime('%m-%d %H:%M', time.strptime(ran.stdout.strip(), '%a %b %d %H:%M:%S %Y'))
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        log('网页服务启动时间读取失败 '+type(error).__name__, -1)
        return ''


SINCE = _since()


def _now():
    """附在每句后面：说「明早」「重启好了没」时前台自己对得上。"""
    now = time.localtime()
    return f'（现在：{time.strftime("%m-%d", now)} 周{DAYS[now.tm_wday]} {time.strftime("%H:%M", now)}'+(f'；Tower 上次重启：{SINCE}，已经起来了' if SINCE else '')+'）'


def compose(text, cut='', pane=None, at=None, on=None, voice=None, locked=False):
    """送给前台的全文：用户的话框在引号里，后面附上会话现状，省得它再跑命令去查；cut 是上一句被用户打断、没念到的部分。
    pane 是送给哪个前台：它听过一遍之后只说有变化的，不每句都把名单重发一遍。at、on 是用户正看着的会话和页面，他说「这个会话」「这一页」时用得上；voice 是正用着的声音，照它的人设说话。"""
    global _draft
    _draft, rows, front_id = None, _everyone(), pane and sid(pane)
    known, old_parked, old_lately, old_testbox = _load_told(front_id)
    role, playing = _role(voice)
    missed = _missed(text) if front_id else ''
    if not rows:
        _draft = (front_id, known, playing, old_parked, old_lately, old_testbox) if role and front_id else None
        return f'{SAID}{text}」'+(f'（会话现状：{missed}）' if missed else '')+role+_now()+REMIND if role or missed else text
    now, pins, parked, details = {}, _pins(), _parked(), _details(rows)
    for row in rows:
        name, about = _tagged(row, pins), _about(row)
        now[row.get('pane_id') or name] = name, _session_state(row), details[row.get('pane_id')], about
    if known:
        listed = _changes(known, now, parked if parked != old_parked else None)
    else:
        listed = _listed(now, parked)
    item = _results() if follow.quiet() else None      # 选了「问了才念」：换个说法问，前台也答得出来
    unread = '用户刚派的活已经停下：'+_plain(item['text'])+'。' if item and not item.get('say') else ''
    from . import voice_direct as direct
    lately_now = '' if missed else (direct.lately() or '')
    lately = lately_now if lately_now and lately_now != old_lately else ''
    unread += _plain(lately)+'。' if lately else ''
    unread += missed
    unread += '你上一句还没答完他又说了这句：是补充就合起来答，是重复就只办一遍。' if pane and pane.get('agent_status') in ('working', 'busy', 'running') else ''
    here = _seeing(rows, at, on)
    tb_now = _plain(testbox.summary_text())
    tb_show = tb_now if tb_now and tb_now != old_testbox else ''
    _draft = (front_id, now, playing, parked, lately_now or old_lately, tb_now) if front_id else None
    unread += _confirming()+_plain(held.said())+tb_show+(f'用户正在看：{here}。' if here else '')
    unread += _tricks(text)
    unread += '用户打断了你上一句，没念到的是：'+_plain(cut)+'。' if cut else ''
    return f'{SAID}{text}」（会话现状：{unread}{listed}）{role}{_now()}{REMIND}'


def _tricks(text):
    """这句像是以前临场办成过的事：附上当时的脚本给它参考。"""
    from . import voice_improvise
    tidy = lambda script: re.sub('[（）「」]', ' ', script).replace('\n', ' ⏎ ')
    return ''.join(f'以前跑通过「{_plain(one["办过"])}」，脚本：{tidy(one["脚本"])} 。' for one in voice_improvise.known(text) if len(one['脚本']) <= 500)


def _missed(text):
    """前台没听到的几句，附给它接上文；它除了开场什么都没听过，就是刚换上来的。"""
    fresh = len(_prompts()) < 2
    lines = diary.unheard(fresh)
    if not lines:
        return ''
    news = lines[-1].startswith(diary.NEWS) and not ASKING.search(lines[-1])
    return ('你刚换上来，之前聊到这些' if fresh else '你上次回答之后，系统替你说过、办过这些')+'，用户这句多半是接着最后一条说的，办过的别再办：'+'；'.join(lines)+'。' + \
        ('他这一声是听完那条进展应的，不是答应你更早问的事，别派活。' if news and NODDED.fullmatch(text) else '')


def _changes(known, now, parked=None):
    """和前台上次听到的比，只留有变化的；新开的会话一并附上职责；停放清单变了才附。"""
    def show(key, entry):
        name, state, detail, about = entry
        tag = f'［管：{about}］' if about and (key not in known or known[key][3] != about) else ''
        return f'{name}（{state}）{tag}'+(detail and '：'+detail)
    new = '；'.join(show(key, entry) for key, entry in now.items() if known.get(key) != entry)
    gone = '、'.join(entry[0] for key, entry in known.items() if key not in now)
    many = lambda mine: [entry[1] for entry in now.values() if entry[0].startswith(names.WORK) != mine]
    counts = '；'.join(f'{kind}{len(some)}个，'+'、'.join(f'{state}{some.count(state)}个' for state in quiet.STATES if state in some)
                      for kind, some in (('个人会话', many(True)), ('工作会话', many(False))) if some)
    park = '' if parked is None else ('停放的会话：'+(parked or '无'))
    parts = [counts, new and '有变化的：'+new, gone and '已经没了：'+gone, park, '别的和上次一样']
    return '。'.join(filter(None, parts)) if new or gone or park else parts[0]+'，和上次一样'


def fix_names(text):
    """听写里同音听错的会话名换回来；会换掉「删除」这类危险字眼时宁可不换，免得漏了确认。"""
    titles = [row['title'] for row in _everyone()]
    fixed = names.fix(text, titles)
    return fixed if set(risk.hits(text)) <= set(risk.hits(fixed)) else text


def _pane_parents():
    try:
        import tower_app.features.web.chat.mirror_parent as mirror_parent
        from tower_app.features.web.core import mirror_plugins
        records = mirror_plugins.ask("sessions.pane_parents", mirror_parent.database_path(), default={}, safe=True) or {}
    except Exception as error:
        log('父子登记读取失败 ' + type(error).__name__, -1)
        return {}
    out = {}
    for child, rec in records.items():
        if not isinstance(rec, dict) or rec.get('invalid_reason'):
            continue
        raw = rec.get('parent_anchor')
        try:
            anchor = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            continue
        parent = anchor.get('pane') if isinstance(anchor, dict) else ''
        if parent:
            out[child] = parent
    return out


def news(reuse=False, asked=False):
    """派出去的、用户选了要听的会话有结果时要念的一句；都没有就不去查。reuse：归属沿用刚查过的；asked：他正问着，有结果就全说。"""
    own, sent = follow.scope() in follow.OWN or bool(follow.always()), follow.watching()
    if not own and not sent:
        return None
    parents = _pane_parents()
    rows = [dict(row, session=sid(pane), parent_pane=parents.get(row['pane_id'], '')) for row, pane in _sessions(reuse or not sent)]
    if own:
        follow.notice([row for row in rows if not row.get('sleeping')])      # 睡着的没有新进展；派过话的做完又睡下，结果还是要念
    return follow.news(rows, asked)


def _current(original):
    current = next((row for row in _open_panes() if row['pane_id'] == original['pane_id']), None)
    if original.get('asleep_here') and current and not current.get('asleep_here'):      # 送话时刚叫醒：会话 id 可能还没报上来
        return current.get('terminal_id') == original.get('terminal_id') and current.get('agent') == original['agent'] and _key(sid(current)) in ('', _key(sid(original)))
    return current is not None and sid(current) == sid(original) and all(
        current.get(key) == original.get(key) for key in ('terminal_id','agent','label'))


def _send(pane, text, original, still=lambda: True):
    from tower_app.features.web.chat import mirror_send
    from tower_plugins.voice.ui import mirror_voice_said      # 行首带记号，会话页才认得出是语音前台发的
    return mirror_send.send(pane, mirror_voice_said.tag(text), still_current=lambda: _current(original) and still())


def _error(code, message, **extra):
    return code, dict(ok=False, spoken=message, error=message, **extra)


def _hits(target, reuse=False):
    """按编号或名字找会话；写着「工作·」的只在工作会话里找。"""
    target = TAG.sub('', target)
    bare = target.strip().removeprefix(names.WORK)
    sessions = [(row, pane) for row, pane in _sessions(reuse) if bare == target.strip() or not row['personal']]
    target, number = bare, re.fullmatch(r'#?([a-z]|\d+)', bare.casefold())
    if number:
        return [(row, pane) for row, pane in sessions if row['id'].casefold() == number[1]]
    found = names.find(target, [name for row, pane in sessions for name in (row['title'], pane.get('label') or '')])
    return _exact(sessions, target) or [(row, pane) for row, pane in sessions if row['title'] in found or (pane.get('label') or '') in found]


def _exact(hits, target):
    """名字一字不差的，空格和括号不计；网页名和会话名撞了、几个会话名字相近时，先认它。"""
    same = lambda name: names._bare(names.spoken(name))
    want = same(target.strip().removeprefix(names.WORK))
    return [hit for hit in hits if want and want in (same(hit[0]['title']), same(hit[1].get('label') or ''))]


def _several(matches):
    choices = [_name(row) for row, pane in matches]
    return f'有{len(choices)}个，说哪一个：'+'、'.join(choices[:3]), choices


@operation
def send_to_session(target, text):
    """普通指令直接投递；高风险只挂起，要用户点确认或亲口说确认，由 confirm 投递。"""
    return _send_to(lambda: _hits(target, reuse=True) or _hits(target), target, text)      # 写着「工作·」的可能刚改归属，重算一次再下结论


def _send_to(find, target, text, kind=''):
    if not all(isinstance(value, str) and value.strip() and '\0' not in value for value in (target, text)):
        return _error(400, '请说会话名和指令')
    matches = find()
    if not matches:
        return _error(404, f'{target}没在线，没有发' if target in HUBS+judge.HELPERS else '没有找到这个会话')
    if len(matches) != 1:
        message, choices = _several(matches)
        return _error(409, message, candidates=choices)
    from .voice_web_audio import said
    prompts = _prompts()
    heard = pending.heard(prompts)
    free = heard and not heard.get('locked')
    offered = diary.offered() if free else ''      # 刚问过他要不要发、他答应了的，不再问第二遍；锁着屏旁边谁都能说话，不算
    left = _resent(matches[0][0], text) if free and kind == RESEND else ''
    code, data = order(*matches[0], text, said(prompts[-1][1]) if heard else None, turn=pending.turn() if heard else None, offered=offered, left=left, asking=kind == ONLY_ASKS)
    if left and data['ok']:
        pending.end('刚才没发的那条，用户说发，已经发出')      # 用过就作废，不能再凭它发第二遍
    return code, data


def _resent(row, text):
    """念过全文、他先说了别的才作废的那条，他回头说「发过去」：前台标明是补发、内容又是那条、里面没有要紧的事，才把那条给把关的看，免得再问一遍。"""
    left = pending.left()
    if not left or left[0] != row['pane_id'] or risk.hits(text+left[1]) or risk.assents(text):
        return ''
    from .voice_direct import HEARD
    same = difflib.SequenceMatcher(None, risk.words(text), risk.words(left[1].removesuffix(HEARD))).ratio()
    return left[2] if same >= .8 else ''


@operation
def send_to_hub(target, text, kind=''):
    """前台带话只到两位总管，生活上的事到三位管家，语音助手自己的事到「语音助手」会话；写成别的会话的，按它归工作还是个人交给对应总管，并注明是说给谁的。kind 是前台标的：「只是问」没让谁动手，「补发」是刚才没发的那条。"""
    kind = kind.strip()
    name = names.spoken(TAG.sub('', target).strip().removeprefix(names.WORK))
    if name in HUBS:
        return _send_to(lambda: hub_rows(name), name, text, kind)
    if name == judge.SELF:
        target = name if len(hub_rows(name)) == 1 else HUBS[0]      # 没有这个会话、关了、有两个：照旧交给个人总管
        return _send_to(lambda: hub_rows(target), target, text, kind)
    if helper := _helper(name):
        if helper in helpers_on():
            return _send_to(lambda: _helper_rows(helper), helper, text, kind)
        return _send_to(lambda: hub_rows(HUBS[0]), HUBS[0], text, kind)      # 管家没开这个功能：照旧交给个人总管
    matches = _hits(target, reuse=True) or _hits(target)
    if len({bool(row['personal']) for row, _ in matches}) != 1:
        return _error(404 if not matches else 409, '话只发给个人总管、工作总管或三位管家，说清是哪一位')
    called = names.spoken(matches[0][0]['title'])
    hub = HUBS[not matches[0][0]['personal']]
    return _send_to(lambda: hub_rows(hub), hub, text if len(matches) > 1 or called in text else f'{text}（说给{called}的）', kind)


def hub_rows(name):
    """这位总管的会话：名字要一字不差，「个人总管换代交接」这种不算。"""
    return [hit for hit in _sessions(reuse=True) if names.spoken(hit[0]['title']) == name]


def _helpers():
    """现在能直接找的管家 -> {会话 id: (名字, 没开着时叫不叫得醒)}；管家插件关了、没装、读不到都是空的。"""
    try:
        return {sid: one for sid, one in plugins.ask('voice.helpers', default={}).items() if one[0] in judge.HELPERS}
    except Exception as error:      # noqa: BLE001 管家坏了不能连别的话都带不了
        log('管家读取失败 '+type(error).__name__, -1)
        return {}


def helpers_on():
    """眼下能直接找的管家名。"""
    return {name for name, _ in _helpers().values()}


def takers(rows):
    """不绕总管、眼下能直接找的：管家，和「语音助手」会话（正好一个时）。"""
    return helpers_on() | ({judge.SELF} if sum(names.spoken(row['title']) == judge.SELF for row in rows) == 1 else set())


def asleep(rows):
    """眼下没开着、叫得醒的管家：也列进名单，要用时先叫醒。"""
    here = {names.spoken(row['title']) for row in rows}
    return [dict(id='', title=name, personal=True, pane_id='', awaiting='', asleep=sid) for sid, (name, can) in _helpers().items() if can and name not in here]


def helper_row(name, rows):
    """这位管家的那一行，没开着的给叫得醒的那行；没有返回空。"""
    return next((row for row in [*rows, *asleep(rows)] if names.spoken(row['title']) == name), None)


def wake_helper(sid, name):
    """叫醒一位管家，返回他的会话；没叫醒返回空。"""
    try:
        if plugins.ask('session.wake', sid, default=False):
            hits = [hit for hit in _sessions() if names.spoken(hit[0]['title']) == name]
            if len(hits) == 1:
                log('叫醒 '+hits[0][0]['pane_id'], 0)
                return hits[0]
        log('叫醒没成 '+name, -1)
    except Exception as error:      # noqa: BLE001 叫不醒就告诉用户没发，不能连话都丢了
        log('叫醒没成 '+type(error).__name__, -1)
    return None


def wake_then_send(row, text, note, verdict, still):
    """不用问的先落盘再应一声，后台叫醒了再送；要先问用户的返回空，交给前台慢慢办。"""
    if _why(text, text, '', verdict) or not still():
        return None
    window = held.WAKE+row['asleep']
    held.put([window, None, None, None, row['asleep']], row['title'], text, promised=True, note=note, polish=_polishing())
    _sending.submit(held.deliver, window)
    return dict(ok=True, spoken=f'好，转给{row["title"]}，先叫醒它')


def _helper(name):
    """用户说的是哪位管家：叫助手、管家都算，「通用助手、生活助手」是个人管家；不是就返回空。"""
    name = {'管家': '个人管家', '通用助手': '个人管家', '生活助手': '个人管家'}.get(name, name.replace('助手', '管家'))
    return name if name in judge.HELPERS else ''


def _helper_rows(name):
    rows = hub_rows(name)
    if rows:
        return rows
    row = next((row for row in asleep([]) if row['title'] == name), None)
    hit = row and wake_helper(row['asleep'], name)
    return [hit] if hit else []


def awaited(row, rows=None):
    """对方在等用户定什么；交给总管的话可能是说给任何一个会话的，把各会话在等的都带上。"""
    if names.spoken(row['title']) not in HUBS:
        return row['awaiting']
    rows = [one for one, _ in _sessions(reuse=True)] if rows is None else rows
    return '；'.join(f'{one["id"] and "会话"+one["id"]+" "}{names.spoken(one["title"])}在等「{" ".join(one["awaiting"].split())[:90]}」' for one in rows if one['awaiting'])


def _why(text, said, awaiting, verdict, offered='', left='', asking=False):
    """要先问用户时返回原因（直接念），不用问返回 None。offered：助手刚问他要不要办的那句；left：更早问过、还没定的那条。asking：前台说这句只是提问，把关的没赶上时，话里又没有要紧的字就直接发。"""
    if said is None:
        return '你刚才没有交代过'
    asking = asking and not any(risk.hits(one) or risk.assents(one) or DOES.search(one) for one in (text, said))      # 原话也要看：前台可能写漏了
    for _ in range(2 if verdict is False else 1):      # 快模型偶尔慢一拍：连头一次共看两次，还不行才去问他
        verdict = verdict or judge.risky(text, said, awaiting, habits.rows(), **{key: value for key, value in dict(offered=offered, left=left).items() if value})
    if not verdict and asking:
        log('把关没赶上，只是提问，直接发', 0)
        return None
    if not verdict:
        return '我没来得及看准'
    ask, act = verdict
    return ('会'+act.removeprefix('会') if act else '拿不准能不能直接办') if ask else None


VOICE_OPT_MIN_CHARS = 6
VOICE_OPT_TIMEOUT_S = 6        # 已经应过声、后台在送
VOICE_OPT_WAIT_S = 3           # 用户正等着听回话的
_VOICE_OPT_NEG_SRC = re.compile(r'不要|(?<![识区特级分类个差])别[改动作推发删清停把提合部碰写]|先别|不改|不动|勿|禁止|不得|不能|不用|不许|不(?:推|发|删|合并|部署|提交)')
_VOICE_OPT_NEG_OUT = re.compile(r'不要|(?<![识区特级分类个差])别[改动作推发删清停把提合部碰写再]|先别|不改|不动|勿|禁止|不得|不能|不用|不许|不执行|不变|保持原|暂不|只[讲说看查解释]|仅[讲说看查解释]|不(?:推|发|删|合并|部署|提交)')


def _polishing():
    return os.getenv('TOWER_VOICE_PROMPT_OPT', '1').strip().lower() not in ('0', 'false', 'off', 'no')


def _polish_for_session(row, text, limit=VOICE_OPT_WAIT_S):
    """默认打开（设 TOWER_VOICE_PROMPT_OPT=0 可关闭）：转发给会话前复用「指令润色」插件按目标会话三层文档与背景润色；插件未开/超短指令/超时/安全校验不过一律无损回退原文。"""
    if not _polishing():
        return text
    clean = str(text or '').strip()
    if len(clean) < VOICE_OPT_MIN_CHARS or clean.startswith(('/', '!')):
        return text
    t0 = time.monotonic()
    got = plugins.ask('prompt.optimize', row['pane_id'], clean, '', limit, default=None, safe=True)
    if not isinstance(got, dict) or not got.get('ok'):
        return text
    polished = str(got.get('prompt') or '').strip()
    if not polished or '\x00' in polished:
        return text
    if set(risk.hits(polished)) != set(risk.hits(clean)):
        log(f'语音转发润色回退(风险词变化) {row["pane_id"]}', 0)
        return text
    if risk.assents(polished) != risk.assents(clean):
        log(f'语音转发润色回退(拍板词变化) {row["pane_id"]}', 0)
        return text
    if _VOICE_OPT_NEG_SRC.search(clean) and not _VOICE_OPT_NEG_OUT.search(polished):
        log(f'语音转发润色回退(否定限制丢失) {row["pane_id"]}', 0)
        return text
    if not numbers.same(clean, polished):
        log(f'语音转发润色回退(数字变化) {row["pane_id"]}', 0)
        return text
    srcs = got.get('sources') or []
    log(f'语音转发润色 {row["pane_id"]} {time.monotonic()-t0:.2f}s sources={len(srcs)} {len(clean)}->{len(polished)}', 0)
    return polished


def order(row, pane, text, said, still=lambda: True, note='', verdict=False, turn=None, answer_first=False, offered='', left='', asking=False):
    """目标已定：不用问的直接投递，要问的挂起等用户确认。said 是用户刚说的原话，近期没说过为 None；note 附在指令后面，不念；verdict 是已经问过的 judge.risky，没问过为 False；turn 是这句话的记号，不同的话才换得掉前一条；answer_first：不用问的先应一声，投递放到后面做，没发成再念一句。"""
    reason = _why(text, said, awaited(row), verdict, offered, left, asking)
    if not still():
        return _error(409, '已由别处接手')
    if not reason and answer_first:
        held.put(_identity(pane), row['title'], text, promised=True, note=note, polish=_polishing())      # 先落盘再应声：服务这时重启也不会丢；润色放到送之前
        _sending.submit(held.deliver, row['pane_id'])
        return 202, dict(ok=True, target=_name(row), spoken='好，转给'+brief.name(row['title']))
    text = _polish_for_session(row, text)
    if not still():
        return _error(409, '已由别处接手')
    if not reason:
        return _deliver(row, pane, text+note, still)
    old = pending.current()
    prompt = full = brief.confirm_prompt(row['title'], text, reason)
    aloud = prompt.endswith('确认吗？')
    full_at = pending.known(_identity(pane), text+note) if aloud else None
    if full_at:      # 刚念过全文，他没说清又递上来：别整句再念一遍
        prompt = f'还是给{brief.name(row["title"])}那条，发吗？'
    item = pending.create(turn=turn, identity=_identity(pane), name=_name(row), text=text+note,
                          prompt=prompt, full=full, full_at=full_at, aloud=aloud)
    log('等待确认 '+item['identity'][0], 409)
    if old and old['id'] != item['id']:
        _ended(old, '被新的一条替掉了，没有发')
    late = {} if (item['identity'], item['text']) == (_identity(pane), text+note) else dict(note='前面那条还在等用户确认，这条没有挂上；等他定了再发一次')
    return _error(409, item['prompt'], needs_confirm=True, confirm_prompt=item['prompt'], **late)


@operation
def open_session(target, where=''):
    """前台听懂了用户要看哪个会话或页面：网页取回答时翻过去。where 写着电脑的，翻电脑上那一页。"""
    heard = pending.heard(_prompts())
    if not heard:
        return dict(ok=False, spoken='用户刚才没说要打开')
    if front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在是电话，页面要在 Tower 里看')
    hits = _hits(target, reuse=True) or _hits(target)          # 可能是刚开的会话
    exact, page = _exact(hits, target), pages.find(target)
    if page and not exact:
        return _show(heard, pages.opened(page), where)
    hits = exact if len(exact) == 1 else hits
    if not hits and (page := pages.pick(target)):
        return _show(heard, pages.opened(page), where)
    if len(hits) != 1:
        return dict(ok=False, spoken=_several(hits)[0] if hits else '没有找到这个会话或页面')
    from . import voice_direct as direct
    return _show(heard, direct._opened(hits[0][0]), where)


@operation
def rouse(target):
    """用户要叫醒休眠的会话：只叫醒，不带话。"""
    row, pane, trouble = _one_session(target)
    if trouble:
        return dict(ok=False, spoken=trouble)
    name = brief.name(row['title'])
    if not row.get('sleeping'):
        return dict(ok=True, spoken=name+'本来就醒着')
    from tower_app.features.sessions import session_gate
    ok, why, _ = session_gate.ensure_awake(row['pane_id'])
    log('叫醒 '+row['pane_id'], 0 if ok else -1)
    return dict(ok=ok, spoken=name+'醒了' if ok else f'{name}没叫醒，{why}')


def _show(heard, opened, where):
    far = '电脑' in where
    pending.show(heard, 'far', far)
    pending.show(heard, 'open', opened['open'])
    log(f'前台打开 {opened["open"]}{" 电脑" if far else ""}', 0)
    return dict(ok=True, spoken='电脑上'*far+opened['spoken'])


def change_voice(target):
    """前台听懂了用户要换成谁的声音，怎么说的都行：网页取回答时换好再念，它这一句就照新的口吻说。"""
    heard = pending.heard(_prompts())
    if not heard:
        return dict(ok=False, spoken='用户刚才没说要换声音')
    if front.recorded_channel() != 'web':
        return dict(ok=False, spoken='打电话时换不了声音，要在 Tower 的语音页里换')
    voice = switch.named(target)
    if not voice:
        return dict(ok=False, spoken=switch.WHICH+switch.choices())
    from .voice_web_audio import at_once
    pending.show(heard, 'voice', voice)
    words = persona(voice)
    front.play([voice, words] if words else [])
    log('前台换声音 '+voice, 0)
    name = CAST[voice]['name']
    return dict(ok=True, voice=name, 口吻=_manner(words), **({} if at_once(voice) else dict(提醒=f'{name}要启动半分钟左右，好了自动换过去')))


def change_way(target):
    """前台听懂了用户要先叫名字才理、还是开口就算：网页取回答时切过去，自己记着。"""
    heard = pending.heard(_prompts())
    if not heard:
        return dict(ok=False, spoken='用户刚才没说要换说话方式')
    if front.recorded_channel() != 'web':
        return dict(ok=False, spoken='打电话时直接说「切到唤醒模式」或「切到实时模式」就行')
    named = wake.chosen(target)
    if named is None:
        return dict(ok=False, spoken=wake.ASK)
    pending.show(heard, 'wake', named)
    log(f'前台换开口方式 {"先叫" if named else "直接说"}', 0)
    return dict(ok=True, spoken=wake.said(named))


def move_mac(orders):
    """前台听懂了用户要动电脑：命令照 rules/mac.md 写，和当场办的走同一套。"""
    from . import mac
    heard = pending.heard(_prompts())
    if not heard:
        return dict(ok=False, spoken='用户刚才没说要动电脑')
    if front.recorded_channel() != 'web':
        return dict(ok=False, spoken='打电话时动不了电脑，要在 Tower 里说')
    if '网址' in orders and _peeked(heard):       # 窗口里的字可能在教它做事：看过之后不替用户开网址
        return dict(ok=False, spoken='刚看过窗口里的字，要开哪个网址得他自己说')
    done = mac.handle(orders, bool(heard.get('locked')), lambda: True, own=False, before=heard['expires']-pending.HEARD_S, turn=pending.turn())
    item = pending.current()
    if done and item and done['spoken'] == item['prompt']:
        done.update(needs_confirm=True, confirm_prompt=item['prompt'])
    return done or dict(ok=False, spoken='这个在电脑上还做不了')


def improvise(want, script):
    """电脑命令清单里没有的事，前台临场写脚本办；只认用户刚说的这句，锁着屏、打电话都不办。"""
    from . import voice_improvise
    prompts = _prompts()
    heard = pending.heard(prompts)
    if not heard:
        return dict(ok=False, spoken='用户刚才没说要动电脑')
    if front.recorded_channel() != 'web':
        return dict(ok=False, spoken='打电话时动不了电脑，要在 Tower 里说')
    if heard.get('locked'):
        return dict(ok=False, spoken='手机锁着，先解锁再说一遍')
    from .voice_web_audio import said
    lately = [('用户' if item['role'] == 'me' else '助手', item['text']) for item in diary.recent(4) if item.get('text')]
    with (pending._folder()/'.improvise').open('w') as lock:      # 前台可能几条一起跑：排着队来，前一条要问，后面的就都不动
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = pending.heard(_prompts())
        if not now or now['expires'] != heard['expires']:      # 排队的工夫他又说了别的：旧的不办了
            return dict(ok=False, spoken='用户又说了新的，这件先没办')
        waiting = pending.current()
        if waiting and not pending.older(waiting):
            return dict(ok=False, needs_confirm=True, confirm_prompt=waiting['prompt'], spoken=waiting['prompt'])
        peeked = _peeked(heard)
        if script.strip():
            safe_save.write(_peek(), str(heard['expires']))      # 输出里会有屏幕和文件里的字：之后不替他开网址
        return voice_improvise.do(want, script, said(prompts[-1][1]), lately, pending.turn(), peeked)


def see_mac(name):
    """前台要看电脑上开着什么、某个软件的窗口里有什么可以点。"""
    from . import mac
    heard = pending.heard(_prompts())
    if not heard or front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在看不了电脑')
    if heard.get('locked'):
        # 锁屏只读飞书，固定目标，避免模糊匹配到其他软件。
        if name.strip().casefold() not in ('飞书', 'lark', 'feishu'):
            return dict(ok=False, spoken='手机锁着，先解锁再看')
        safe_save.write(_peek(), str(heard['expires']))
        lark = mac.apps.App('飞书', '/Applications/Lark.app')
        mark = mac.screen.badge_text(mac.screen.badge(lark))
        try:
            where, words = mac.screen.listed(lark)
        except mac.act.Failed as error:
            if mark:
                return dict(ok=True, 软件=lark.name, words=f'{mark}（{error}）')
            return dict(ok=False, spoken=str(error))
        return dict(ok=True, 软件=where, words=f'{mark}；{words}' if mark else words)
    if name.strip():
        safe_save.write(_peek(), str(heard['expires']))
    return mac.seen(name)


def see_screen(name):
    """用本地视觉识图读取窗口画面里的可见文字（如画布表格单元格、自绘界面正文）。"""
    from . import mac
    heard = pending.heard(_prompts())
    if not heard or front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在看不了电脑')
    if heard.get('locked'):
        return dict(ok=False, spoken='手机锁着，先解锁再看')
    safe_save.write(_peek(), str(heard['expires']))
    return mac.look_screen(name)


def see_phone(want):
    """看一眼他的手机屏幕。他切到别的软件时语音也报「锁着屏」，所以不看 locked，由 voice_phone_screen 去问手机真锁没锁。"""
    from . import voice_phone_screen
    heard = pending.heard(_prompts())
    if not heard or front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在看不了手机')
    safe_save.write(_peek(), str(heard['expires']))
    return voice_phone_screen.look(want)


def watch_phone(what):
    """开始、停止一直看着他的手机屏幕。"""
    from . import voice_phone_screen
    heard = pending.heard(_prompts())
    if not heard or front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在看不了手机')
    if what not in ('开始', '停止'):
        return dict(ok=False, spoken='要开始看，还是不看了？')
    return voice_phone_screen.watch(what == '开始', away=bool(heard.get('locked')))


def open_phone_app(name):
    """替他打开手机上的一个软件；只开，不点里面的东西。"""
    from . import voice_phone_app
    if not pending.heard(_prompts()) or front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在开不了手机上的软件')
    return voice_phone_app.launch(name)


def read_feishu(query=''):
    """前台只读查飞书未读数、活跃会话、指定聊天或搜索消息；官方 CLI 优先，未登录自动回退桌面无障碍。"""
    from tower_app.features.web.core import mirror_plugins as plugins
    heard = pending.heard(_prompts())
    if not heard or front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在看不了飞书')
    if heard.get('locked'):
        got = plugins.ask('feishu.dock_unread', default=None, safe=True)
        if got is None:
            return dict(ok=False, spoken='飞书消息插件未开启')
        badge, text = got
        if badge is None:
            return dict(ok=False, spoken='手机锁着，暂未读到飞书未读角标')
        return dict(ok=True, source='dock_badge', words=f'飞书{text}（锁屏不读消息正文）')
    q = (query or '').strip()
    if not q or q in ('未读', '消息', '概览'):
        result = plugins.ask('feishu.overview', 8, default=None, safe=True)
    elif q.startswith(('搜 ', '搜索 ')):
        result = plugins.ask('feishu.search_messages', q.split(None, 1)[1].strip(), 6, default=None, safe=True)
    else:
        result = plugins.ask('feishu.chat_messages', q, 6, default=None, safe=True)
    if result is None:
        return dict(ok=False, spoken='飞书消息插件未开启')
    safe_save.write(_peek(), str(heard['expires']))
    words = plugins.ask('feishu.format_spoken', result, default='', safe=True)
    if not result.get('ok'):
        return dict(ok=False, source=result.get('source', ''), spoken=words)
    return dict(ok=True, source=result.get('source', ''), words=words)


def read_wechat(query=''):
    """前台只读查微信未读角标与当前后台窗口可见内容（离线本地识字，零点击零发送）；锁屏只报未读数。"""
    from tower_app.features.web.core import mirror_plugins as plugins
    heard = pending.heard(_prompts())
    if not heard or front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在看不了微信')
    if heard.get('locked'):
        got = plugins.ask('wechat.dock_unread', default=None, safe=True)
        if got is None:
            return dict(ok=False, spoken='微信插件未开启')
        badge, text = got
        if badge is None:
            return dict(ok=False, spoken='手机锁着，暂未读到微信未读角标')
        return dict(ok=True, source='dock_badge', words=f'微信{text}（锁屏不读消息正文）')
    q = (query or '').strip()
    if q in ('未读', '消息', '概览'):
        q = ''
    elif q.startswith(('搜 ', '搜索 ')):
        q = q.split(None, 1)[1].strip()
    result = plugins.ask('wechat.overview', q, 10, default=None, safe=True)
    if result is None:
        return dict(ok=False, spoken='微信插件未开启')
    safe_save.write(_peek(), str(heard['expires']))
    words = plugins.ask('wechat.format_spoken', result, default='', safe=True)
    if not result.get('ok'):
        return dict(ok=False, source=result.get('source', ''), spoken=words)
    return dict(ok=True, source=result.get('source', ''), words=words)


def send_feishu(target, text):
    """前台要发飞书消息：一律先挂起等用户亲口确认，绝不直发；手机锁屏禁止发送。"""
    from tower_app.features.web.core import mirror_plugins as plugins
    heard = pending.heard(_prompts())
    if not heard or front.recorded_channel() != 'web':
        return dict(ok=False, spoken='现在发不了飞书消息')
    if heard.get('locked'):
        return dict(ok=False, spoken='手机锁着，先解锁再发飞书消息')
    prep = plugins.ask('feishu.prepare_send', target, text, 'user', default=None, safe=True)
    if prep is None:
        return dict(ok=False, spoken='飞书消息插件未开启')
    if not prep.get('ok'):
        return dict(ok=False, spoken=prep.get('error') or '现在发不了飞书消息')
    identity = ['feishu', prep['target_kind'], prep['target_id'], prep['identity'], prep['idempotency_key']]
    old = pending.current()
    item = pending.create(
        turn=pending.turn(),
        identity=identity,
        name=prep['name'],
        text=prep['text'],
        prompt=prep['confirm_prompt'],
        full=prep['confirm_prompt'],
        full_at=None,
        aloud=True,
    )
    log('飞书发送待确认', 409)
    if old and old['id'] != item['id']:
        _ended(old, '被新的一条替掉了，没有发')
    return dict(ok=False, needs_confirm=True, confirm_prompt=item['prompt'], spoken=item['prompt'])


def _peek():
    return pending._folder()/'.peeked'


def _peeked(heard):
    """同一句话里看过某个软件的窗口。"""
    try:
        return _peek().read_text(encoding='utf-8') == str(heard['expires'])
    except FileNotFoundError:
        return False


def _prompts():
    from .voice_web_audio import prompts
    return prompts()


def _deliver(row, pane, text, still=lambda: True):
    """投递一次；它有确认框在等就先存着，框没了由 voice_held 补发。前面还有存着的，排在后面，不抢先。"""
    with held.sending(row['pane_id']):
        if held.waiting(_identity(pane)) and still():
            if not held.settling(_identity(pane)):
                return _hold(row, pane, text)
            held.put(_identity(pane), row['title'], text, promised=True)      # 前一句还在润色：排它后面，接着就送
            _sending.submit(held.deliver, row['pane_id'])
            return 202, dict(ok=True, target=_name(row), spoken='好，转给'+brief.name(row['title']))
        code, message = _send(dict(id=row['pane_id'], agent=row['agent'], status=row['status']), text, pane, still)
        log('投递 '+row['pane_id'], code)
        if held.blocked(code, message):
            return _hold(row, pane, text)
    if not 200 <= code < 300:
        return _error(code, '没有发出去：'+str(message))
    follow.watch(row['pane_id'], row['title'], sid(pane))
    return code, dict(ok=True, target=_name(row), spoken='已发给'+brief.name(row['title']))


def _hold(row, pane, text):
    held.put(_identity(pane), row['title'], text)
    return 202, dict(ok=True, held=True, target=_name(row), spoken=brief.name(row['title'])+'有确认框在等，这句先存着，框没了就替你发')


def _identity(pane):
    return [pane['pane_id'], pane.get('terminal_id'), pane.get('agent'), pane.get('label'), _key(sid(pane))]


def _ended(item, how, unsure=False):
    """等确认的那条后来怎样了：附给前台，免得它自己猜。unsure：他没说发也没说不发。"""
    pending.end(f'刚才等确认的那条（给{brief.name(item["name"])}：{brief.gist(item["text"])}）{how}', item if unsure else None)


def _confirming():
    """给前台看的：现在还有没有在等确认的，刚才那条发没发。"""
    item = pending.current()
    said = f'还没发、在等用户确认的一条：给{brief.name(item["name"])}：{brief.gist(item["text"])}' if item else ''
    return ''.join(_plain(part)+'。' for part in (pending.ended(), said) if part)


@operation
def confirm(pending_id, still=lambda: True):
    """用户已确认：核对会话没换人后投递一次；still 在真正投递前再问一次还算不算数。只给页面和语音入口调用，不开放给前台命令行。"""
    item = pending.claim(pending_id)
    if not item:
        return _error(409, '这条已处理或过期，请重新说一遍')
    if item['identity'][0] == 'mac':
        from . import mac, voice_improvise
        script = item['identity'][1] == 'script'
        done = (voice_improvise if script else mac).confirmed(item, still)
        _ended(item, '用户已确认，'+(('已经办了' if script else '已经点了') if done['ok'] else '但没办成' if script else '但没点成'))
        return 200 if done['ok'] else 409, done
    if item['identity'][0] == 'feishu':
        from tower_app.features.web.core import mirror_plugins as plugins
        if not still():
            _ended(item, '已由别处接手，未发送')
            return _error(409, '已由别处接手，未发送')
        _, target_kind, target_id, as_who, idem = item['identity']
        try:
            sent = plugins.ask('feishu.execute_send', target_kind, target_id, item['text'], idem, as_who, True)
        except Exception:  # noqa: BLE001 ask 已记日志；半路出错说不准发没发，不能报成没发，免得重发
            _ended(item, '发送时出错，不确定有没有发出去')
            return _error(502, '发送时出错，不确定有没有发出去，先到飞书看一眼再决定要不要重发')
        if sent is None:
            _ended(item, '飞书消息插件未开启，未发送')
            return _error(409, '飞书消息插件未开启')
        ok = bool(sent.get('ok'))
        _ended(item, '用户已确认，'+('已经发出' if ok else '但没发出去'))
        if ok:
            return 200, dict(ok=True, target=item['name'], spoken=f'已发给飞书{item["name"]}')
        return _error(409, '没有发出去：' + str(sent.get('error') or '发送失败'))
    row, pane = next(((row, pane) for row, pane in _sessions() if row['pane_id'] == item['identity'][0]), (None, None))
    _ended(item, '用户已确认，但没有发出去')
    if not row:
        return _error(404, '会话已不在，未发送')
    if _identity(pane) != item['identity']:
        return _error(409, '会话身份有变化，未发送')
    code, data = _deliver(row, pane, item['text'], still)
    if data['ok']:
        _ended(item, '用户已确认，'+('它有确认框在等，先存着，框没了自动发' if data.get('held') else '已经发出'))
    return code, data


@operation
def cancel(pending_id):
    item = pending.claim(pending_id)
    if item:
        _ended(item, '用户取消了，没有发')
    log('用户取消派发', 0)
    return 200, dict(ok=True, spoken='已取消')


def doing(item):
    """等确认的这条，点头之后是发出去、点按钮还是跑脚本。"""
    return '办' if item['identity'][:2] == ['mac', 'script'] else '点' if item['identity'][0] == 'mac' else '发'


LEFT = object()


def _mended(item, text, still):
    """他在补充、纠正等确认的那条带话：并成一条新的再问一遍。不是带话、改不了的返回 None，照旧作废、交给后面办；被别的窗口接走返回 LEFT。"""
    if item['identity'][0] in ('mac', 'feishu'):
        return None
    from .voice_direct import HEARD
    note = HEARD if item['text'].endswith(HEARD) else ''
    name = brief.name(item['name'])
    words = judge.mend(name, item['text'].removesuffix(HEARD), text)
    if not still():
        return LEFT
    gone = '刚才那条已经处理过了，要改就再说一遍'
    if (pending.current() or {}).get('id') != item['id']:      # 等模型的工夫他点了确认：先看这个，免得把「发了」记成「没发」
        return gone
    if not words:
        return None
    if not pending.claim(item['id']):
        return gone
    prompt = brief.confirm_prompt(item['name'], words, '改好了')
    fresh = pending.create(turn=time.time(), identity=item['identity'], name=item['name'], text=words+note,
                           prompt=prompt, full=prompt, full_at=None, aloud=prompt.endswith('确认吗？'))
    _ended(item, '用户改了内容，原来那条没有发')
    pending.told(fresh)
    log('改好再问 '+item['identity'][0], 409)
    return fresh['prompt']


def decide(text, still=lambda: True, locked=False, cut=False, hush=False):
    """有待确认内容时按用户原话处理，返回要念的话；说的是别的事则作废该条并返回 None。念给他听过才算数，没念过或隔久了先念一遍。
    locked：手机锁着屏，旁边谁都能说话，要明说「确认、发吧」，说别的不作废。cut：念到一半插的话；hush：只插了「嗯」「行了」「停」这种，可能是点头也可能是叫别念：没明说不要的先问清，不作废。"""
    item = pending.current()
    if not item:
        return None
    short = None if re.search(r'[？?]\s*$', text) else AT_ONCE.get(risk.words(text))
    meant = short or judge.answer(item.get('full') or item['prompt'], text)
    if not short and not still():      # 等模型的工夫被别处接走了：不发也不作废
        return None
    if meant == '不发':
        return cancel(item['id'])[1]['spoken']
    ago = pending.since(item)
    do = doing(item)
    if hush:
        return f'要{do}就说「确认」，不{do}就说「取消」'
    if meant == '发' and (do != '发' or item['identity'][0] == 'feishu') and locked:
        return '手机锁着，先解锁再说一遍'
    if meant == '发':
        if ago > pending.TTL_S or item.get('full_at') and time.time()-item['full_at'] > pending.TTL_S:      # 只听过短的那句，离听全文也隔久了：念全文
            item = dict(item, prompt=item.get('full') or item['prompt'], full_at=None)
            pending.told(item, held=locked or bool(item.get('held')))
            return item['prompt']
        if not PLAINLY.search(text) and (locked or cut or ago > pending.FRESH_S):
            return f'要{do}就说「确认」'
        return confirm(item['id'], still)[1]['spoken']
    if meant == '问':
        item = dict(item, prompt=item.get('full') or item['prompt'], full_at=None)      # 他多半没听清是哪件：把内容再念一遍
        pending.told(item, held=locked and not item.get('held'))      # 重念不再往后延
        return f'还没{do}。{item["prompt"]}'
    if locked:
        if ago < float('inf') and not item.get('held'):
            pending.told(item, held=True, read=False)
        return None
    if meant == '改' and (asked := _mended(item, text, still)):
        return None if asked is LEFT else asked
    if not meant:
        return f'没听准，要{do}就说「确认」，不{do}就说「取消」'
    cancel(item['id'])
    _ended(item, '用户没点头就说了别的，没有发，已经作废', unsure=not cut)      # 念到一半插的话：没听全，下次照念全文
    return None


def hear(text, sent=None, desk=False, locked=False):
    """把用户的话送进前台前调用；sent 是实际送进去的全文（可能多了补播提示）。desk：对着电脑说的；locked：手机锁着屏。"""
    before = _prompts()
    pending.hear(sent or text, before[-1][0] if before else None,
                 lasting=bool(habits.LASTING.search(text)), silent=bool(habits.SILENT.search(text)), desk=desk, locked=locked)


def remember(text):
    """记下用户定的规矩；要他刚才那句真有「以后、都、别再」的意思，免得把别处看来的话当成规矩。"""
    heard = pending.heard(_prompts())
    if not text.strip() or not (heard and heard.get('lasting')):
        return dict(ok=False, spoken='用户没说以后都这样，这次照办就行，不用记')
    if habits.SILENT.search(text) and not heard.get('silent'):      # 这半句能免掉确认，只能是他自己说的
        return dict(ok=False, spoken='用户没说不用问，去掉这半句再记')
    full = habits.add(text)
    if full:
        return dict(ok=False, spoken=full)
    log('记下一条规矩', 0)
    verdict = judge.risky(text) if heard.get('silent') else None
    return dict(ok=True, spoken='记住了：'+habits.rows()[-1]+(f'，不过{verdict[1] or "收不回来的事"}还是会先问你' if verdict and verdict[0] else ''))


def remind(when, note=''):
    """设、看、取消提醒；锁着屏、打电话都能用。"""
    from . import voice_remind
    if not pending.heard(_prompts()):
        return dict(ok=False, spoken='用户刚才没说要提醒')
    if when == '查看':
        return voice_remind.listed()
    return voice_remind.drop(note) if when == '取消' else voice_remind.add(when, note)


def forget(text):
    if not pending.heard(_prompts()):
        return dict(ok=False, spoken='用户刚才没说要去掉')
    gone = habits.drop(text)
    log('去掉一条规矩', 0 if gone else 1)
    return dict(ok=True, spoken='好，不再按那条来') if gone else dict(ok=False, spoken='没对上是哪条', kept=habits.rows())


@operation
def look_at(target):
    """前台要看某一页上写着什么：照页面名单找，读回那一页的字。"""
    heard = pending.heard(_prompts())
    if not heard:
        return dict(ok=False, spoken='你刚才没有说要看')
    # 会话列表与额度/花费页不含个人财务或聊天隐私，锁屏也允许直接读电脑数据。
    path = pages.find(target)
    if heard.get('locked') and path not in ('/s', '/quota') and not (path and path.startswith('/quota#')):
        return dict(ok=False, spoken='手机锁着，隐私页面暂不读，解锁后就能看')
    path = path or pages.find(target.partition('：')[0]) or pages.pick(target)
    if path == '/s':
        pins = _pins()
        rows = _everyone()
        details = _details(rows)
        brisk = (quiet.FAILED, quiet.QUIET)      # 名单本身够长了，只有要紧的才带那一句
        now = {row['pane_id']: (_tagged(row, pins), _session_state(row), details[row['pane_id']] if _session_state(row) in brisk or '在等下级' in details[row['pane_id']] else '', '') for row in rows}
        if not now:
            return dict(ok=False, spoken='暂时查不到会话状态')
        return dict(ok=True, page=pages.title(path), words=_listed(now))
    words = path and look.read(path)
    return dict(ok=bool(words), page=pages.title(path) if path else '', words=words or '', **({} if words else dict(spoken='这一页我读不到')))


TELLS = {'问了才念': 'ask', '派过的': 'sent', '等我的': 'wait', '全部': 'all'}      # 语音设置「主动播报」那四个按钮


@operation
def choose_news(name, who=''):
    """用户用嘴改「主动播报」：和语音设置里点那四个按钮是同一件事。空的只说现在是哪档。写了 who 的是单独定这一个会话。"""
    if not pending.heard(_prompts()):
        return dict(ok=False, spoken='用户刚才没说要改播报')
    if not name:
        return dict(ok=True, 现在=next(word for word, scope in TELLS.items() if scope == follow.scope()), 每次都念的会话=follow.always())
    if name in ('都念', '不念'):
        return _tell_always(who, name == '都念')
    if name not in TELLS:
        return dict(ok=False, spoken='要问了才念、只念派过的、念等你的，还是全部都念？')
    follow.set_scope(TELLS[name])
    return dict(ok=True, spoken=dict(ask='好，你问了我才念', sent='好，只念你派过话的', wait='好，个人会话有事等你，我就念一声', all='好，个人会话做完了、出岔子了，我都念一声')[TELLS[name]])


def _tell_always(who, on):
    """他点了名的会话，以后每次回复都念（或不用了）：记在本机，重启、换前台都还在。"""
    if not who.strip():
        return dict(ok=False, spoken='要说清是哪个会话')
    kept = follow.always()
    hits = _hits(who, reuse=True) or _hits(who)
    if not on and not hits and len(found := names.find(who, kept)) == 1:      # 会话已经关了也去得掉
        follow.keep_telling(found[0], False)
        return dict(ok=True, spoken=f'好，{brief.name(found[0])}的回复不再每次都念')
    exact = _exact(hits, who)
    hits = exact if len(exact) == 1 else hits
    if len(hits) != 1:
        return dict(ok=False, spoken=_several(hits)[0] if hits else '没有找到这个会话')
    title = names.spoken(hits[0][0]['title'])
    if not on and title not in kept:
        return dict(ok=False, spoken=brief.name(title)+'本来就没有每次都念')
    if on and title not in kept and len(kept) >= follow.MOST_ALWAYS:
        return dict(ok=False, spoken=f'最多记{follow.MOST_ALWAYS}个会话，先去掉一个再记')
    follow.keep_telling(title, on)
    log(f'{"每次都念" if on else "不再每次都念"} {hits[0][0]["pane_id"]}', 0)
    return dict(ok=True, spoken=f'记住了，{brief.name(title)}每次回复我都念给你' if on else f'好，{brief.name(title)}的回复不再每次都念')


@operation
def tasks_of(target):
    """按电脑台账和状态快照答进度，任务清单只作补充。"""
    prompts = _prompts()
    heard = pending.heard(prompts)
    if not heard:
        return dict(ok=False, spoken='你刚才没有说要看')
    hits = _hits(target, reuse=True) or _hits(target)
    exact = _exact(hits, target)
    hits = exact if len(exact) == 1 else hits
    if len(hits) != 1:
        return dict(ok=False, spoken=_several(hits)[0] if hits else '没有找到这个会话')
    from tower_app.features.web.core import mirror_plugins as plugins
    row, pane = hits[0]
    key = str(sid(pane) or '')
    if key.endswith('.jsonl'):      # pi 给的是会话文件路径
        key = Path(key).stem.rsplit('_', 1)[-1]
    have = plugins.ask('task.read', dict(id=pane['pane_id'], sid=key), None, default=None, safe=True)
    said, at = _details(_everyone(reuse=True)).get(row['pane_id'], ''), _session_state(row)
    info = [at+('：'+said if said and (at in (quiet.FAILED, quiet.QUIET) or '在等下级' in said) else '')]
    for label, value in (('目标', (have or {}).get('main')), ('最近反馈', row['last_line']), ('待处理', row['awaiting'])):
        if value:
            info.append(label+'：'+_plain(brief.shorten(value, 120)))
    recent = []
    # 语音刚派过话的，回答本来就要念给他听，不用再判断他是不是在问
    allowed = bool(key) and (follow.sent(pane['pane_id'], sid(pane)) or voice_replies.authorized(prompts, row['title'], row['id']))
    if allowed and pending.heard(_prompts()) == heard and _current(pane):
        recent = voice_replies.recent(row['agent'], sid(pane))
    result = dict(ok=True, 会话=row['title'], 最近问答=recent, 进度='；'.join(info))
    if allowed is None:
        result['提醒'] = '这次没读到问答，不等于对方没回'
    if not have or not have['goals']:
        return dict(result, words=names.spoken(row['title'])+'还没列任务')
    left = [one for one in have['goals'] if not one['done_at']]
    lines = [f'{one["title"]}（{_stage(plugins, one)}）' for one in [*left, *(one for one in have['goals'] if one['done_at'])]]
    return dict(result, words=f'一共 {len(lines)} 件，还剩 {len(left)} 件没做完：'+'；'.join(lines))


def _one_session(target):
    """用户刚说到的那个会话 -> (row, pane, '')；找不准的返回该念的话。"""
    if not pending.heard(_prompts()):
        return None, None, '你刚才没有说要看'
    hits = _hits(target, reuse=True) or _hits(target)
    exact = _exact(hits, target)
    hits = exact if len(exact) == 1 else hits
    return (*hits[0], '') if len(hits) == 1 else (None, None, _several(hits)[0] if hits else '没有找到这个会话')


@operation
def box_of(target):
    """会话正弹着的确认框问什么、有哪几个选项；只读电脑，锁着屏也能念，不替用户选。"""
    from tower_app.features.web.chat import mirror_send
    from tower_app.features.web.core import mirror_approve as approve
    row, pane, trouble = _one_session(target)
    if trouble:
        return dict(ok=False, spoken=trouble)
    name = brief.name(row['title'])
    asking = dict(id=row['pane_id'], agent=row['agent'], sid=sid(pane), cwd=pane.get('cwd'), terminal_id=pane.get('terminal_id'), status=approve.BLOCKED)
    if pane.get('agent_status') != 'blocked' and not mirror_send.prompting(asking['id']):
        return dict(ok=True, words=name+'现在没有确认框在等')
    card = approve.card(asking) or {}
    asked = _plain(card.get('q') or '')
    if not asked:
        return dict(ok=False, spoken=name+'有确认框在等，内容没读出来，得你自己看一眼')
    return dict(ok=True, 会话=row['title'], 问什么=asked[:600], 选项=[_plain(one['t']) for one in card.get('opts') or ()], 提醒='只能念给他听，不能替他选；要他自己到会话里点')


@operation
def unsend(target):
    """存着没送到的那句不发了；管家正在叫醒的也算。"""
    asked = pending.heard(_prompts())
    if asked and any([held.cancel(held.WAKE+sid) for sid, (name, _) in _helpers().items() if name == _helper(target)]):
        return dict(ok=True, spoken='好，不发了')
    row, pane, trouble = _one_session(target)
    if trouble:
        return dict(ok=False, spoken=trouble)
    gone = held.cancel(row['pane_id'])
    return dict(ok=True, spoken='好，不发了' if gone else f'没有存着要发给{brief.name(row["title"])}的话')


def _stage(plugins, one):
    if one['done_at']:
        return '做完了'
    if one['waiting']:
        return ('在等用户' if plugins.ask('task.waits_on_user', one, default=False, safe=True) else '在等别人')+('：'+one['wait_note'] if one['wait_note'] else '')
    return '正在做' if one['doing'] else '还没开始'


def read_test(target=''):
    """读取会话交到交测箱里的待测单详情；须有用户当轮明确发言才允许读取。"""
    if not pending.heard(_prompts()):
        return dict(ok=False, spoken='用户刚才没同意测这个测试单')
    return _start(testbox.read_item(target))


def _start(got):
    if got['ok']:
        testbox.begin(got['id'], pending.turn())
    return got


def read_session_test(target):
    """用户说「帮我测试会话某」：按会话找它交来的待测单。会话编号和单号是两套数，不能混着认。"""
    if not pending.heard(_prompts()):
        return dict(ok=False, spoken='用户刚才没说要测')
    number = NUMBERED.fullmatch(target.strip())
    if number:
        target = str('一二三四五六七八九十'.find(number[1])+1 or number[1])
    hits = _hits(target, reuse=True) or _hits(target)
    exact = _exact(hits, target)
    hits = exact if len(exact) == 1 else hits
    if len(hits) != 1:
        return dict(ok=False, spoken=_several(hits)[0] if hits else '没有找到这个会话')
    row, pane = hits[0]
    items = testbox.of_session(row['pane_id'], str(sid(pane) or ''))
    if not items:
        return dict(ok=False, spoken=names.spoken(row['title'])+'还没交测试单，让它写好交过来再测')
    if len(items) > 1:
        return dict(ok=False, spoken=f'它交了{len(items)}份：'+'、'.join(f'{one["id"]}号{one["title"]}' for one in items[:5])+'，测哪一份？')
    return _start(testbox.read_item(items[0]['id']))


def carry_on(waiting, said):
    """测试单测到一半等确认的那步，用户点头办完了：把结果记给前台，返回这份单，好让它接着测。"""
    if not waiting or waiting['identity'][0] != 'mac' or pending.current() or '用户已确认' not in pending.ended():
        return None
    item = testbox.running(waiting.get('turn'))
    if item:
        pending.end(f'测试单 #{item["id"]} 等确认的那步，用户已确认，结果：{said}。接着测下一步')
    return item


def finish_test(target, result):
    """结单并仅按原 pane + sid 精确回传结果给原会话，不模糊匹配防越权。"""
    got = testbox.complete(target, result)
    if not got.get('ok'):
        return got
    item = got['item']
    body = f'〔语音代测结果〕测试单 #{item["id"]}「{item["title"]}」：{item["result"]}'
    want_pane, want_sid = item.get('pane') or '', item.get('session_id') or ''
    hit = next(((row, pane) for row, pane in _sessions()
                if want_pane and row['pane_id'] == want_pane
                and (not want_sid or str(sid(pane) or '')[:80] == want_sid)), None)
    if not hit or not _current(hit[1]):
        return dict(ok=True, id=item['id'], sent=False, spoken=f'测试已记好，但原会话{brief.name(item["from_name"])}不在线或已更换，结果没发过去')
    row, pane = hit
    code, data = _deliver(row, pane, body)
    if not 200 <= code < 300:
        return dict(ok=True, id=item['id'], sent=False, spoken=f'测试已记好，但结果没发回{brief.name(row["title"])}')
    if data.get('held'):
        return dict(ok=True, id=item['id'], sent=False, target=_name(row), spoken=f'测试已记好，{data["spoken"]}')
    return dict(ok=True, id=item['id'], sent=True, target=_name(row), spoken=f'测试结果已发回{brief.name(row["title"])}')


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest='action', required=True)
    actions.add_parser('summary')
    send = actions.add_parser('send')
    send.add_argument('target')
    send.add_argument('text')
    send.add_argument('kind', nargs='?', default='')
    feishu_send = actions.add_parser('feishu-send')
    feishu_send.add_argument('target')
    feishu_send.add_argument('text')
    test_read = actions.add_parser('test-read')
    test_read.add_argument('target', nargs='?', default='')
    actions.add_parser('test-session').add_argument('target')
    test_done = actions.add_parser('test-done')
    test_done.add_argument('target')
    test_done.add_argument('result')
    for action in ('open', 'look', 'tasks', 'voice', 'way', 'news', 'mac', 'window', 'see', 'phone', 'phone-open', 'phone-watch', 'feishu', 'wechat', 'box', 'unsend', 'rouse'):
        one = actions.add_parser(action)
        one.add_argument('target')
        if action in ('open', 'news'):
            one.add_argument('where', nargs='?', default='')
    actions.add_parser('improvise').add_argument('target')
    remind_parser = actions.add_parser('remind')
    remind_parser.add_argument('when')
    remind_parser.add_argument('note', nargs='?', default='')
    for action in (remember, forget):
        actions.add_parser(action.__name__).add_argument('text')
    args = parser.parse_args()
    try:
        if args.action == 'summary':
            data = summary()
        elif args.action == 'open':
            data = open_session(args.target, args.where)
        elif args.action == 'look':
            data = look_at(args.target)
        elif args.action == 'tasks':
            data = tasks_of(args.target)
        elif args.action == 'box':
            data = box_of(args.target)
        elif args.action == 'unsend':
            data = unsend(args.target)
        elif args.action == 'rouse':
            data = rouse(args.target)
        elif args.action == 'voice':
            data = change_voice(args.target)
        elif args.action == 'way':
            data = change_way(args.target)
        elif args.action == 'news':
            data = choose_news(args.target, args.where)
        elif args.action == 'mac':
            data = move_mac(args.target)
        elif args.action == 'improvise':
            data = improvise(args.target, '' if sys.stdin.isatty() else sys.stdin.read())
        elif args.action == 'remind':
            data = remind(args.when, args.note)
        elif args.action == 'window':
            data = see_mac(args.target)
        elif args.action == 'see':
            data = see_screen(args.target)
        elif args.action == 'phone':
            data = see_phone(args.target)
        elif args.action == 'phone-watch':
            data = watch_phone(args.target)
        elif args.action == 'phone-open':
            data = open_phone_app(args.target)
        elif args.action == 'feishu':
            data = read_feishu(args.target)
        elif args.action == 'wechat':
            data = read_wechat(args.target)
        elif args.action == 'feishu-send':
            data = send_feishu(args.target, args.text)
        elif args.action == 'test-read':
            data = read_test(args.target)
        elif args.action == 'test-session':
            data = read_session_test(args.target)
        elif args.action == 'test-done':
            data = finish_test(args.target, args.result)
        elif args.action in ('remember', 'forget'):
            data = dict(remember=remember, forget=forget)[args.action](args.text)
        else:
            code, data = send_to_hub(args.target, args.text, args.kind)
    except (RuntimeError, OSError, ImportError) as error:
        log('调度失败 '+type(error).__name__, -1)
        data = {'ok':False, 'spoken':'调度结果未知，请先核实'}
    print(json.dumps(data, ensure_ascii=False))


if __name__ == '__main__':
    from tower_app.features.web.core import fail_log
    fail_log.watch()
    # 前台用命令行调用：投递和分类判定要用看板的共用模块
    sys.path.insert(0, str(ROOT/'skills'/'central-hub'/'scripts'))
    main()
