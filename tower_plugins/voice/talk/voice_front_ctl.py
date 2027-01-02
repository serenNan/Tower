"""按需起停独立的 pi 语音前台。"""
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from tower_app.features.web.core import safe_save
from .cast import CAST
from . import ROOT, PANE_RE, command, hubs, log, operation, panes, sid, voice_bridge, voice_confirm, voice_habits as habits, voice_judge as judge, voice_pages as pages

MODEL = 'workbuddy/deepseek-v4.1-flash'        # 直连国内快线，避免自动选路碰限流国际线拖慢响应
LOCK = threading.RLock()
LONG, QUIET_S = 300_000, 120     # 对话记录多大算太长；多久没人说话才换新
_RENEW, _next_look, _used = threading.Lock(), 0.0, None     # _used：最近一次把话送进前台的时间
GATE = Path(__file__).with_name('voice_front_gate.js')      # 命令行只放行自己那套命令，绕不过把关
ARGS = ('--provider', 'wb-local', '--model', MODEL, '--tools', 'bash',      # 只留命令行：不给能直接发消息给其他会话的工具
        # 项目规则对它没用还拖慢；思考保持高档：低档会把旁人杂音当指令抢答、上下文指代容易答偏
        '--thinking', 'high', '--no-context-files', '--no-skills', '--no-mcp', '--extension', str(GATE))


def prompt(channel='web', known=''):
    """开场给前台读的规则：正文在 rules/front.md，每次现读；名单这些会变的现填。拼成一行再送，免得换行被当成回车。"""
    text = judge.rule('front')
    if not text:
        raise RuntimeError('语音前台的规则文档读不到')
    voices = '、'.join(f'{head["name"]}（{head["about"]}）' for head in CAST.values())
    for blank, words in (('通道', '网页' if channel == 'web' else '电话'), ('页面', pages.listed()), ('电脑命令', judge.rule('mac')), ('声音', voices), ('规矩', known)):
        text = text.replace('{'+blank+'}', words)
    return ' '.join(filter(None, map(str.strip, text.splitlines())))


def version():
    """规则或启动方式改了就不一样：旧前台没人说话时会自动换新。"""
    return hashlib.sha1((prompt()+' '.join(ARGS)+GATE.read_text(encoding='utf-8')).encode()).hexdigest()[:12]


def _find(rows, label):
    found = [row for row in rows if row.get('label') == label]
    if len(found) > 1:
        raise RuntimeError('发现多个同名会话，请先核实')
    return found[0] if found else None


def label():
    return os.getenv('TOWER_VOICE_FRONT_LABEL') or '语音前台'


def _state():
    return Path(os.getenv('TOWER_VOICE_FRONT_STATE') or ROOT/'.local/voice-front.json')


def _folder(name):
    if not isinstance(name, str) or not re.fullmatch(r'voice-[0-9a-f]{16}', name):
        raise RuntimeError('语音前台身份记录异常')
    return Path(os.getenv('TOWER_PI_SESSIONS') or Path.home()/'.pi/agent/sessions')/name


def _save(identity):
    safe_save.write(_state(), json.dumps(identity))


def _cleanup(name):
    try:
        shutil.rmtree(_folder(name))
    except FileNotFoundError:
        pass


def _is_live(row, saved):
    """自建窗口里的 pi 还在：终端和标签没变；会话可以在自己的私有目录里换新。"""
    if 'agent_name' in row and row.get('agent_name') != saved.get('agent_name'):
        return False
    session = sid(row)
    return (row.get('agent') == 'pi' and row.get('label') == label()
            and all(saved.get(key) and row.get(key) == saved[key] for key in ('pane_id', 'terminal_id'))
            and (session in ('', saved.get('session_id')) or Path(session).parent == _folder(saved['agent_name'])))


def _is_shell(row, saved):
    """自建窗口还在，但里面的 pi 已退出，只剩空壳。"""
    return (not row.get('agent') and not row.get('agent_name') and not sid(row) and row.get('label') == label()
            and all(saved.get(key) and row.get(key) == saved[key] for key in ('pane_id', 'terminal_id')))


def _record():
    """读私有记录；内容损坏时丢弃，避免页面一直打不开。"""
    path = _state()
    try:
        saved = json.loads(path.read_text())
        _folder(saved['agent_name'])
        if saved['pane_id']:
            return saved
    except FileNotFoundError:
        return None
    except (ValueError, TypeError, KeyError, RuntimeError):
        pass
    log('前台记录损坏，已丢弃', -1)
    path.unlink(missing_ok=True)
    return None


def playing():
    """前台现在扮演谁：[声音, 人设全文]，没在扮演是空的。跟着前台的记录走：网页服务重启不忘，换了前台自然没有。"""
    return (_record() or {}).get('playing') or []


def play(role):
    """前台听到了新的口吻，记下来。"""
    with LOCK:
        saved = _record()
        if saved and (saved.get('playing') or []) != role:
            _save({**saved, 'playing': role})


def recorded_channel():
    """只看记录、不查窗口，供接听线程高频判断。"""
    try:
        return json.loads(_state().read_text()).get('channel', 'phone')
    except (OSError, ValueError, AttributeError):
        return None


def transcript():
    """正在用的前台的会话记录文件（最近写过的那份）；没有返回 None。"""
    try:
        folder = _folder(json.loads(_state().read_text())['agent_name'])
        return max(folder.glob('*.jsonl'), key=lambda path: path.stat().st_mtime, default=None)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return None


def owns_session(session_id):
    """这个会话是不是正在用的语音前台；读不到记录一律当不是。"""
    try:
        folder = _folder(json.loads(_state().read_text())['agent_name'])
        return any(path.stem.rsplit('_', 1)[-1] == session_id for path in folder.glob('*.jsonl'))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return False


def _inspect(rows):
    """返回（正在运行的窗口, 只剩空壳的窗口, 记录）；窗口没了就清理，被挪作他用就只丢记录、不碰窗口。"""
    try:
        saved = _record()
        if not saved:
            return None, None, None
        row = next((item for item in rows if item['pane_id'] == saved['pane_id']), None)
        if row and _is_live(row, saved):
            return row, None, saved
        if row and _is_shell(row, saved):
            return None, row, saved
        if row:
            log('前台窗口已挪作他用，放弃记录 '+saved['pane_id'], -1)
        else:
            _cleanup(saved['agent_name'])
        _state().unlink()
        return None, None, None
    except OSError as error:
        raise RuntimeError('无法核实或清理语音前台记录') from error


def find_front_pane(rows=None):
    with LOCK:
        row, _, saved = _inspect(panes() if rows is None else rows)
        return row and dict(row, channel=saved.get('channel', 'phone'), agent_name=saved['agent_name'], was=saved.get('was'))


def crashed(rows=None):
    with LOCK:
        return bool(_inspect(panes() if rows is None else rows)[1])


def _idle_shell(pid):
    """窗口里只剩等输入的命令行，没在跑别的程序。"""
    info = command('herdr', 'pane', 'process-info', '--pane', pid).get('process_info') or {}
    return (bool(info.get('shell_pid')) and info.get('foreground_process_group_id') == info['shell_pid']
            and not info.get('background_jobs'))


def _discard(shell, saved):
    if not _idle_shell(shell['pane_id']):
        _state().unlink()
        raise RuntimeError(f"原前台窗口（{shell['pane_id']}）里在跑别的程序，没有关闭；请先处理那个窗口再开启")
    _close({key: shell.get(key) for key in ('pane_id', 'terminal_id', 'label')})
    _cleanup(saved['agent_name'])
    _state().unlink()


def _personal_space(rows):
    """个人会话所在的工作区；一个个人会话都没有就用当前工作区。"""
    owned = hubs()
    return next((row.get('workspace_id') for row in rows if owned.get(row['pane_id']) == 'personal'), None)


def _create(rows):
    space = _personal_space(rows)
    created = command('herdr', 'tab', 'create', *(['--workspace', space] if space else []),
                      '--cwd', str(ROOT), '--no-focus', '--label', label())
    pane = created.get('root_pane') or {}
    pid = pane.get('pane_id')
    if not pane.get('terminal_id') or not re.fullmatch(PANE_RE, str(pid)) or any(row['pane_id'] == pid for row in rows):
        raise RuntimeError('无法确认新窗口，请检查标签页')
    return pane


def _launch(root, name, channel):
    pid = root['pane_id']
    root['starting'] = name                      # 没等到就绪也可能已经起来了，收回窗口时凭它认
    command('herdr', 'pane', 'rename', pid, label())
    root['label'] = label()
    result = command('herdr', 'agent', 'start', name, '--kind', 'pi', '--pane', pid, '--',
                     *ARGS, '--session-dir', str(_folder(name)))
    agent = result.get('agent') or {}
    if agent.get('pane_id') != pid or agent.get('interactive_ready') is not True:
        raise RuntimeError('前台未就绪')
    live = {}
    for _ in range(5):
        live = next((row for row in panes() if row['pane_id'] == pid), {})
        if sid(live) or sid(agent):
            break
        time.sleep(0.2)
    identity = dict(pane_id=pid, terminal_id=root['terminal_id'], agent_name=name, channel=channel, version=version(),
                    session_id=sid(agent) or sid(live), model=agent.get('model') or live.get('model') or 'wb-local/'+MODEL)
    if (agent.get('agent_name', agent.get('name', name)) != name
            or agent.get('terminal_id', root['terminal_id']) != root['terminal_id']
            or not identity['session_id'] or not _is_live(live, identity)):
        raise RuntimeError('无法核实启动的前台身份')
    root.pop('starting')
    root.update(identity, agent='pi')
    command('herdr', 'agent', 'prompt', pid, prompt(channel, habits.told()))
    return identity


@operation
def start_front(channel='phone'):
    if channel not in ('web', 'phone'):
        return dict(ok=False, error='未知语音通道')
    with _RENEW, LOCK:                           # 正在换新就等它收尾，免得把换到一半的窗口当成别人的
        root = None
        name = 'voice-'+uuid.uuid4().hex[:16]
        created = False
        try:
            rows = panes()
            current = find_front_pane(rows)
            if current:
                return dict(ok=True, already_running=True, channel=current['channel'], pane_id=current['pane_id'], model='wb-local/'+MODEL)
            _, shell, saved = _inspect(rows)
            if shell:
                _discard(shell, saved)
                rows = [row for row in rows if row['pane_id'] != shell['pane_id']]
            other = _find(rows, label())
            if other:
                raise RuntimeError(f"已有同名窗口（{other['pane_id']}）不是本页开的，请先关闭它")
            voice_confirm.clear()
            root = _create(rows)
            _folder(name).mkdir(mode=0o700, parents=True)
            created = True
            identity = _launch(root, name, channel)
            _save(identity)
            return dict(ok=True, already_running=False, channel=channel, pane_id=root['pane_id'], model=identity['model'])
        except (RuntimeError, OSError) as error:
            if root:
                try:
                    _close(root)
                    if created:
                        _cleanup(name)
                except (RuntimeError, OSError):
                    log('回收失败，请人工核对新窗口', -1)
                    return dict(ok=False, error='启动失败，未确认回收，请检查新窗口')
            return dict(ok=False, error=str(error) if isinstance(error, RuntimeError) else '无法保存前台私有记录')


def touch():
    """刚把话送进前台：记录和忙碌状态要过一会儿才更新，这段时间也算在用。"""
    global _used
    _used = time.monotonic()


def _spare(row, saved):
    """该换新、而且现在没人用：开着的时候提示或参数还是旧的，或聊得太长越来越慢。电话前台可能正在通话，不动。"""
    path = transcript()
    if saved.get('channel') != 'web' or not path or row.get('agent_status') in ('working', 'busy', 'running') or voice_confirm.current():
        return False
    info = path.stat()
    return time.time()-info.st_mtime > QUIET_S and (_used is None or time.monotonic()-_used > QUIET_S) and (saved.get('version') != version() or info.st_size > LONG)


def _drop_left(saved):
    """上次换新后没关掉的旧窗口再关一次；还关不掉就留着记录下次再试。"""
    left = saved.get('left')
    if not left:
        return
    try:
        _close(left)
        _cleanup(left['agent_name'])
        with LOCK:
            now = _record()
            if now and now['pane_id'] == saved['pane_id']:
                _save({key: value for key, value in now.items() if key != 'left'})
    except (RuntimeError, OSError) as error:
        log(f"旧前台窗口 {left['pane_id']} 没关掉 {error}", -1)


@operation
def renew():
    """前台过时就换新：新的起好了才关旧的，途中用户又说话就算了。返回有没有换。"""
    global _next_look
    if not _RENEW.acquire(blocking=False):
        return False
    root, name = None, 'voice-'+uuid.uuid4().hex[:16]
    try:
        with LOCK:
            rows = panes()
            old, saved = find_front_pane(rows), _record()
        _drop_left(saved or {})
        if not old or not _spare(old, saved):
            return False
        root = _create(rows)
        _folder(name).mkdir(mode=0o700, parents=True)
        identity = _launch(root, name, 'web')
        with LOCK:
            now = find_front_pane()
            if not now or now['pane_id'] != old['pane_id'] or not _spare(now, saved):
                raise RuntimeError('换新途中又用上了')
            identity.update(was=old['pane_id'], left={key: saved.get(key) for key in ('pane_id', 'terminal_id', 'agent_name', 'session_id')})
            _save(identity)
        root = None
        log('前台换新 '+identity['pane_id'], 0)
        _drop_left(identity)
        return True
    except (RuntimeError, OSError) as error:
        log(f'前台换新没成 {error}', -1)
        if root:
            try:
                _close(root)
                _cleanup(name)
            except (RuntimeError, OSError):
                log('换新回收失败，不再自动换，请人工核对窗口 '+root['pane_id'], -1)
                _next_look = float('inf')
        return False
    finally:
        _RENEW.release()


def renew_later(pane):
    """网页来问状态时顺手看一眼，该换就在后台换，不让页面等；没换成隔十分钟再试。"""
    global _next_look
    saved = _record() or {}
    if time.monotonic() < _next_look or not (saved.get('left') or _spare(pane, saved)):
        return
    _next_look = time.monotonic()+600
    threading.Thread(target=renew, daemon=True).start()


def _close(original):
    pid = original['pane_id']
    current = next((row for row in panes() if row['pane_id'] == pid), None)
    if not current:
        return
    if original.get('agent_name'):
        matches = _is_live(current, original)
    elif original.get('starting') and current.get('agent'):
        matches = _is_live(current, dict(original, agent_name=original['starting']))
    else:
        matches = (not current.get('agent') and not current.get('agent_name') and not sid(current)
                   and all(current.get(key) == original.get(key) for key in ('terminal_id', 'label')))
    if not matches:
        raise RuntimeError('窗口身份已变化，未关闭')
    command('herdr', 'pane', 'close', pid)


@operation
def stop_front():
    with _RENEW, LOCK:
        try:
            voice_confirm.clear()
            current, shell, saved = _inspect(panes())
            _drop_left(saved or {})
            result = dict(ok=True) if saved and saved.get('channel') == 'web' else voice_bridge.hangup()
            if shell:
                _discard(shell, saved)
            elif current:
                _close(saved)
                _cleanup(saved['agent_name'])
                _state().unlink()
            return result
        except OSError:
            return dict(ok=False, error='无法读取或清理前台私有记录，请核实')
        except RuntimeError as error:
            return dict(ok=False, error=str(error))
