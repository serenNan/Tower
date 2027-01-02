"""Run against an isolated build only: python3 .../verify_agent.py <Tower executable>."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tower_plugins.browser import agent
from tower_plugins.messages.service import MessageService
from tower_app.tower_mcp import create_server
from tests.agent_message_fakes import FakeTransport


def check_activity_host():
    mac = Path(__file__).resolve().parents[1] / 'Sources/Mac'
    host = '\n'.join(path.read_text() for path in mac.glob('*.swift'))
    for obsolete in ('BrowserActivityCard', 'pendingActivity', 'installBrowserActivityCard'):
        assert obsolete not in host, f'legacy browser activity UI: {obsolete}'
    assert 'globalThis.towerActivityUpdate(payload)' in host
    assert 'BrowserActivityScript.source' in host
    bridge = (mac / 'BrowserActivityBridge.swift').read_text()
    control = (mac / 'BrowserAgentControl.swift').read_text()
    for key in ('userId', 'replyId', 'sendId'):
        assert f'"{key}"' in bridge and f'"{key}"' in control, f'missing round-trip anchor: {key}'
    fixture = (mac / 'BrowserAgentCheck.swift').read_text()
    assert 'controller.prepareBrowserForOpen =' in fixture, 'isolated restore can open account picker'
    for checkpoint in ('restored', 'reloaded', 'released'):
        assert f'agentPhase("{checkpoint}")' in fixture, f'missing checkpoint: {checkpoint}'
    print('PASS inline activity host without native banner or cross-session routing', flush=True)


def denied(callback):
    try:
        response = callback()
    except PermissionError:
        return
    assert response.get('ok') is False, response


def check_navigation(service, phases, refs, call, phase):
    target, second, mirror, changed, slow = (phases / 'targets').read_text().splitlines()
    def send(action, url=None):
        payload = dict(pane='test:cx', sid=service.session_id, action=action, ref='', text='')
        if url is not None:
            payload['url'] = url
        started = time.monotonic()
        result = agent.exchange(payload)
        print(f'TIME {action} ok={result.get("ok")} wall={time.monotonic()-started:.3f}s', flush=True)
        return result

    for invalid in [mirror, 'file:///tmp/', 'javascript:alert(1)', 'https://user:pass@example.org/',
                    'http://localhost:8792/', 'http://2130706433', 'http://0x7f.1/', 'http://[::1]/']:
        denied(lambda: send('navigate', invalid))
    denied(lambda: send('forward'))
    before = refs()
    previous = before['确认']
    assert '已确认：组合验证' in before
    for action, url, marker in [('navigate', second, '导航第二页'), ('back', None, '已确认：组合验证'),
                                ('forward', None, '导航第二页'), ('new_tab', target, '待确认')]:
        result = send(action, url) if url else call(action)
        assert result.get('ok') and '127.0.0.1' in result.get('url', ''), (action, result)
        if action == 'navigate':
            denied(lambda: call('click', previous))
        document = refs()
        if action == 'back':
            assert set(document) == set(before), 'history did not restore original page controls'
            print('PASS history restores original controls and confirmed state', flush=True)
        assert marker in document, (action, marker)
    phase('navigation-done')
    phase('blank-ready')
    result = send('navigate', target)
    assert result.get('ok') and '待确认' in refs(), result
    phase('blank-done')
    phase('changed-ready')
    denied(lambda: send('navigate', changed))
    phase('changed-done')
    phase('slow-ready')
    denied(lambda: send('navigate', slow))
    phase('slow-done')
    phase('background-nav-ready')
    result = send('navigate', second)
    assert result.get('ok') and '导航第二页' in refs(), result
    phase('background-nav-done')
    phase('original-ready')
    print('PASS native navigation, actual document, history, new tab, blank tab and stale reference', flush=True)


def check(service, process, phases):
    server = create_server(service, lambda: None, lambda: None)
    started = last_phase = time.monotonic()

    def call(action, ref='', text='', next_ref=''):
        arguments = dict(action=action, ref=ref, text=text)
        if next_ref:
            arguments['next_ref'] = next_ref
        before = time.monotonic()
        result = json.loads(asyncio.run(server.call_tool('browser_control', arguments))[0].text)
        print(f'TIME {action} ok={result.get("ok")} wall={time.monotonic()-before:.3f}s', flush=True)
        return result

    def refs():
        result = call('snapshot')
        assert result.get('ok'), result
        assert 'private-test' not in json.dumps(result), result
        return {item['name']: item['ref'] for item in result['items']}

    def phase(name):
        nonlocal last_phase
        print(f'STAGE python waiting for {name}', flush=True)
        deadline = time.monotonic() + 20
        native = phases / 'native'
        while time.monotonic() < deadline and process.poll() is None:
            if native.exists() and native.read_text() == name:
                temporary = phases / 'python.tmp'
                temporary.write_text(name)
                temporary.replace(phases / 'python')
                now = time.monotonic()
                print(f'TIME phase={name} wall={now-last_phase:.3f}s total={now-started:.3f}s', flush=True)
                last_phase = now
                return
            time.sleep(.025)
        previous = native.read_text() if native.exists() else 'none'
        raise AssertionError(f'native phase missing: {name}; last={previous}; exit={process.poll()}')

    deadline = time.monotonic() + 35
    while time.monotonic() < deadline and process.poll() is None:
        try:
            agent._connect('test:cx', service.session_id, 1).close()
            controls = refs()
            break
        except PermissionError:
            time.sleep(.1)
    else:
        raise AssertionError('native grant missing')
    # App 那头这时会假装锁一下 Mac，看聊天卡片藏不藏；锁着的一瞬读取会被拒，等它做完再读。
    phase('fill-ready')
    fields = {item['name']: item for item in call('snapshot')['items'] if item['role'] == 'textbox'}
    assert all(fields[name].get('sensitive') and 'value' not in fields[name] for name in ('密码', '输入')), fields
    assert fields['输入名称']['value'] == '初始名称' and fields['备注']['value'] == '普通备注', fields
    controls = {name: item['ref'] for name, item in fields.items()} | refs()
    wrong = dict(pane='other', sid=service.session_id, action='snapshot', ref='', text='')
    client = agent._connect('test:cx', service.session_id, 5)
    with patch.object(agent, '_connect', return_value=client):
        denied(lambda: agent.exchange(wrong))
    result = call('fill', controls['输入名称'], '塔台验证')
    assert result['ok'], result
    stale, controls = controls, refs()
    denied(lambda: call('click', stale['确认']))
    result = call('click', controls['确认'])
    assert result['ok'], result
    result = refs()
    assert '已确认：塔台验证' in result, result
    print('PASS identity, sensitive field exclusion, fill, stale reference, click, readback', flush=True)
    phase('background-ready')
    result = call('release')
    assert result['ok'], result
    phase('restored')
    phase('reloaded')
    phase('released')
    controls = refs()
    denied(lambda: call('click', controls['确认']))
    # 停用后再操作，聊天里马上会冒出「允许」卡片；先让 App 那头看清原来的卡片没了（它随后会等一秒）。
    time.sleep(.4)
    denied(lambda: agent.request(service, 'snapshot'))
    phase('overlay-ready')
    controls = refs()
    denied(lambda: call('click', controls['确认']))
    denied(lambda: agent.request(service, 'snapshot'))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if agent.request(service, 'snapshot').get('ok'):
            break
        time.sleep(.1)
    else:
        raise AssertionError('manual resume missing')
    for reason in ('tab change', 'reload'):
        controls = refs()
        denied(lambda: call('fill', controls['输入名称'], reason))
        phase('tab-ready' if reason == 'tab change' else 'reload-ready')
    check_combined(call, refs, phase, service, phases)
    controls = refs()
    denied(lambda: call('click', controls['确认']))
    replacement = dict(pane='test:cx', sid=service.session_id + '-replacement', action='snapshot', ref='', text='')
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        try:
            blocked = agent.exchange(replacement)
            assert blocked['ok'] is False and '换了会话' in blocked['error'], blocked
            break
        except PermissionError:
            time.sleep(.05)
    else:
        raise AssertionError('replacement identity not observed')
    result = process.wait(timeout=10)
    assert result == 0, result
    now = time.monotonic()
    print(f'TIME phase=exit wall={now-last_phase:.3f}s total={now-started:.3f}s', flush=True)
    print('PASS release and native lifecycle')


def check_combined(call, refs, phase, service, phases):
    controls = refs()
    result = call('fill_click', controls['输入名称'], '组合验证', controls['确认'])
    assert result.get('ok') and 'private-test' not in json.dumps(result), result
    fresh = {item['name']: item['ref'] for item in result['items']}
    assert '已确认：组合验证' in fresh and '确认' in fresh, fresh
    assert fresh['确认'].split(':')[0] != controls['确认'].split(':')[0], fresh
    denied(lambda: call('fill_click', controls['输入名称'], '旧引用', controls['确认']))
    controls = refs()
    changed = call('fill_click', controls['输入名称'], '改变提交目标', controls['确认'])
    assert changed.get('ok') is False and '已填写' in changed['error'], changed
    controls = refs()
    assert '已确认：组合验证' in controls, controls
    phase('combined-revoke')
    stopped = call('fill_click', controls['输入名称'], '中途收回', controls['确认'])
    assert stopped.get('ok') is False and '已填写' in stopped['error'], stopped
    denied(lambda: agent.request(service, 'snapshot'))
    phase('paused-ready')
    target = (phases / 'targets').read_text().splitlines()[0]
    denied(lambda: agent.exchange(dict(pane='test:cx', sid=service.session_id, action='navigate',
                                       ref='', text='', url=target)))
    phase('paused-checked')
    phase('navigation-ready')
    check_navigation(service, phases, refs, call, phase)
    phase('identity-ready')
    print('PASS combined readback, stale pair, changed destination and revoke', flush=True)


def stream_log(path, finished):
    with path.open('rb') as source:
        while True:
            done = finished.wait(.1)
            data = source.read()
            if data:
                sys.stdout.buffer.write(data)
                sys.stdout.buffer.flush()
            if done:
                return


def run_native(executable, env, service, phases):
    log = phases / 'native.log'
    with log.open('wb') as output:
        child = subprocess.Popen([executable, '--verify-chromium-agent', service.session_id], env=env,
                                 stdout=output, stderr=subprocess.STDOUT)
        finished = threading.Event()
        reader = threading.Thread(target=stream_log, args=(log, finished), daemon=True)
        reader.start()
        try:
            check(service, child, phases)
        finally:
            try:
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        print('FAIL native termination timed out; stopping isolated child', flush=True)
                        child.kill()
                        child.wait(timeout=5)
            finally:
                finished.set()
                reader.join(timeout=2)
                print(f'STAGE native exit={child.poll()}', flush=True)
    return log.read_text(errors='replace')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    check_activity_host()
    if sys.argv[1] == '--activity-host':
        sys.exit(0)
    sid = str(uuid.uuid4())
    transport = FakeTransport()
    transport.snapshot = lambda: [dict(pane='test:cx', session_id=sid, runtime='codex')]
    with tempfile.TemporaryDirectory(dir='/tmp') as directory, patch.object(agent, 'host_pane_id', return_value='test:cx'):
        env = dict(os.environ, TMPDIR=directory + '/', TOWER_AGENT_PHASES=directory)
        env.pop('TOWER_CHROMIUM_REAL_KEYCHAIN', None)
        evidence = run_native(sys.argv[1], env, MessageService(sid, None, transport), Path(directory))
        assert 'PASS inline activity isolation, rebinding and restore' in evidence, evidence
        assert 'PASS full reload keeps result on original reply' in evidence, evidence
        assert 'PASS inline result, stale action and revoke' in evidence, evidence
