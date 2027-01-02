"""传文件、连做、换短词、停用后就地允许的真内核步骤；由 verify_agent_input.py 调用，用它的试验台。"""
import json
import os
from pathlib import Path
import re
import shutil
import time
from unittest.mock import patch

from tower_plugins.messages.service import MessageService
from tower_plugins.browser import agent
from verify_agent_input import bad, colors, find, good, read, until

SPOT = 'JSON.stringify((r => [r.x + r.width / 2, r.y + r.height / 2])(document.getElementById("{}").getBoundingClientRect()))'


def made(bench, *names):
    paths = []
    for name in names:
        path = bench.folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(name.split('.')[0] + '内容')
        paths.append(str(path.resolve()))
    return paths


def got(bench):
    return bench.tell('eval', text='document.getElementById("got").textContent')['value']


def press_by_hand(bench, element):
    """用户自己点网页上的按钮：走系统事件队列，和真人点的一样。"""
    x, y = json.loads(bench.tell('eval', text=SPOT.format(element))['value'])
    asked = bench.tell('state')['panels']
    bench.tell('tap', x=x, y=y, posted=True)
    opened = until(lambda: bench.tell('state')['panels'] == asked + 1, 5)
    bench.tell('show', pane='test:a')
    assert opened, ('用户自己点上传按钮没有照常弹系统面板', asked, bench.tell('state'))


def check_upload(bench, call, base):
    """传得进网页、网页的限制照办、点错按钮说清楚；会话 AI 的点击不弹面板，用户自己点的照常弹。"""
    good(call('navigate', url=base + 'more'))
    bill, mark, note = made(bench, '提单.pdf', '唛头.png', '备忘.txt')
    panels = bench.tell('state')['panels']

    def upload(name, *files):
        return call('upload', find(read(call), name, 'button')['ref'], files=list(files))
    result = good(upload('附件', bill), uploaded=['提单.pdf'])
    assert until(lambda: got(bench) == '收到 提单.pdf=提单内容'), (got(bench), result)
    good(upload('上传单证', bill, mark), uploaded=['提单.pdf', '唛头.png'])
    assert until(lambda: got(bench) == '收到 提单.pdf=提单内容，唛头.png=唛头内容'), got(bench)
    before = got(bench)
    bad(upload('附件', bill, mark), '只收一个')
    bad(upload('上传单证', note), '.pdf')
    bad(upload('上传图片', bill), '.png')
    bad(upload('上传文件夹', bill), '文件夹')
    bench.tell('accounts', path=note)  # 用户选定的账号文件，叫什么名字都不传
    bad(upload('附件', note), '账号密码文件')
    time.sleep(.5)
    assert got(bench) == before, ('不该交给网页的交了', got(bench))
    good(upload('上传图片', mark), uploaded=['唛头.png'])
    bad(upload('不是上传', bill), '没有要文件')
    press_by_hand(bench, 'many')  # 登记的文件已经作废，用户自己点照常弹框
    time.sleep(.5)
    assert got(bench) == '点了别的按钮', got(bench)
    panels += 1
    # 会话 AI 自己点上传按钮：不弹框，提示改用 upload。
    for action, extra in (('click', {}), ('press', dict(text='Enter'))):
        result = good(call(action, find(read(call), '上传单证', 'button')['ref'], **extra))
        assert '改用 upload' in result.get('note', ''), result
    good(call('click', find(read(call), '稍后选文件', 'button')['ref']))
    time.sleep(2)
    assert '改用 upload' in read(call).get('note', ''), '晚一点才要文件的也要提示'
    bad(call('click', find(read(call), '附件', 'button')['ref']), 'upload')
    assert bench.tell('state')['panels'] == panels, '会话 AI 的点击弹了系统面板'
    press_by_hand(bench, 'many')  # 会话 AI 刚操作完，用户紧接着自己点
    hidden = made(bench, '.secret/提单.pdf')
    try:
        raise AssertionError(('隐藏目录里的不该传', upload('附件', *hidden)))
    except ValueError as error:
        assert '不传' in str(error), error
    shutil.rmtree(bench.folder / '.secret')
    print('PASS 传文件：单个、多个、类型和数量限制、文件夹、不是上传按钮、AI 点击不弹框、用户点击照常、隐藏文件和账号文件拒绝', flush=True)


def check_shorts(call, base):
    """打全名搜不到就换短词，仍只认和全名对得上的那一项。"""
    good(call('navigate', url=base + 'more'))
    box = lambda: find(read(call), '起运港')['ref']
    for wanted in ('Shanghai (Shanghai), China CY', 'Busan, Korea CY', 'Rotterdam Maasvlakte II'):
        good(call('select', box(), wanted), selected=wanted)
    started = time.monotonic()
    result = bad(call('select', box(), 'Shanghai (Shanghai), China XX'), '「Shanghai」')
    assert 'Shanghai (Shanghai), China CY' in result['options'], result
    assert time.monotonic() - started < 20, '换短词超过了时限'
    result = bad(call('select', box(), 'Shanghai (Shanghai), China'), '没有唯一匹配')
    assert {'Shanghai (Shanghai), China CY', 'Shanghai (Shanghai), China SD'} <= set(result['options']), result
    assert 'selected' not in result, result
    # 候选一个一个冒出来：后面那个才对得上的，选得中；还没出齐时只有一个对得上的，不能抢着点。
    good(call('select', box(), 'Ningbo (Zhejiang), China S'), selected='Ningbo (Zhejiang), China SD')
    result = bad(call('select', box(), 'Ningbo (Zhejiang), China'), '没有唯一匹配')
    assert {'Ningbo (Zhejiang), China CY', 'Ningbo (Zhejiang), China SD'} <= set(result['options']), result
    # 列表已经开着、第二个还没冒出来时去选，也一样。
    good(call('fill', box(), 'ningbo'))
    page, end = read(call), time.monotonic() + 5
    while not any(item['name'] == 'Ningbo (Zhejiang), China CY' for item in page['items']):
        assert time.monotonic() < end, '候选没有出来'
        page = read(call)
    result = bad(call('select', find(page, '起运港')['ref'], 'Ningbo (Zhejiang), China'), '没有唯一匹配')
    assert {'Ningbo (Zhejiang), China CY', 'Ningbo (Zhejiang), China SD'} <= set(result['options']), result
    # 网页每重打一遍就卡住：三个短词试不完也要在时限内如实交回来，不能拖到被当成网页没有响应。
    bad(call('select', box(), 'Port Klang (Westport), Malaysia'), '换短词「Port Klang」')
    print('PASS 选港口：全名搜不到换短词（括号前、逗号前、第一个词），相近的不乱选，说明试过什么', flush=True)


def check_unseen(bench, base):
    """会话 AI 开的网页从没露过面（后台会话开的、用户中途收起右侧以后开的）：交还控制后也停画，不白占处理器；再用时照常工作。"""
    front, call = bench.session('test:a'), bench.session('test:b')

    def seen(call):
        # 读一次会把网页叫醒，看张数看不出中间停没停；看两张之间最长隔了多久。
        return int(re.search(r'最长停了 (\d+)', next(i['name'] for i in read(call)['items'] if '画了' in i['name']))[1])
    good(call('navigate', url=base + 'pulse'))
    bench.tell('panel', value=0)
    good(front('navigate', url=base))
    assert bench.tell('state')['browserVisible'], '会话 AI 开始操作时右侧没有自动展开'
    # 做到一半用户把右侧收了：在后面接着做，不再弹开。
    bench.tell('panel', value=0)
    time.sleep(1)  # 等收起的动画走完；没走完就开，网页会先露一下脸，不是这里要查的「从没露过面」。
    good(front('new_tab', url=base + 'pulse'))
    for each in (call, front):
        assert any(item['name'] == '打开时 visible' for item in read(each)['items'])
    assert good(front('fill', find(read(front), '备注')['ref'], '收着填的'))['value'] == '收着填的'
    time.sleep(17)
    for each in (call, front):
        assert seen(each) < 5000, ('控制期间网页停过', seen(each))
    assert not bench.tell('state')['browserVisible'], '用户中途收起的右侧又弹开了'
    for each in (call, front):
        good(each('release'))
    time.sleep(8)
    slept = [until(lambda: seen(each) > 6000) for each in (call, front)]
    assert all(slept), ('交还以后还在一直画：后台会话、右侧收着', slept, seen(call), seen(front))
    assert bench.tell('state')['browserVisible'], '归还以后再开始，右侧没有照常自动展开'
    good(front('release'))
    drawn = 'document.getElementById("n").textContent'
    before = bench.tell('eval', text=drawn)['value']
    assert until(lambda: bench.tell('eval', text=drawn)['value'] != before), '右侧展开后没有接着画'
    # 收起过的会话在用户看别的会话时开始了新一轮：切回来以后，它再做一步就照常展开。
    bench.tell('panel', value=0)
    bench.tell('show', pane='test:b')
    good(front('tabs'))
    bench.tell('show', pane='test:a')
    good(front('tabs'))
    assert bench.tell('state')['browserVisible'], '在后台开始的新一轮，切回来再做一步也没有展开'
    # 只列过标签也算开始了。
    bench.tell('panel', value=0)
    good(front('snapshot'))
    assert not bench.tell('state')['browserVisible'], '列过标签以后收起，下一步又弹开了'
    good(front('release'))
    bench.tell('panel', value=1)
    assert good(call('fill', find(read(call), '备注')['ref'], '后台填的'))['value'] == '后台填的'
    good(call('click', find(read(call), '点我')['ref']))
    assert find(read(call), '点到了')
    shot = colors(good(call('screenshot'))['path'])
    assert shot.get((2, 0, 0), 0) > 3000, ('后台截到的不是现在的网页', shot)
    # 停过以后再打开网址，网页自己的脚本一开始就照常跑。
    good(call('release'))
    good(call('navigate', url=base + 'pulse'))
    assert any(item['name'] == '打开时 visible' for item in read(call)['items']), read(call)['items']
    good(call('release'))
    print('PASS 没露过面的网页（后台会话、用户中途收起右侧）：交还后停画，再用照常；中途收起不再弹开，下一轮照常展开', flush=True)


def check_steps(bench, call, base):
    """一串做完和逐步做结果一样；跳转、失败就停。"""
    good(call('navigate', url=base + 'more'))
    service = MessageService(None, None, bench.transport)

    def timed(**arguments):
        with patch.object(agent, 'host_pane_id', return_value='test:a'):
            start = time.monotonic()
            return agent.request(service, **arguments), time.monotonic() - start

    def plan(text):
        page = read(call)
        refs = [find(page, '栏' + name, 'textbox')['ref'] for name in '一二三四五']
        return [dict(action='fill', ref=ref, text=f'{text}{index}') for index, ref in enumerate(refs)] + [dict(action='snapshot')]
    single, separate = plan('逐步'), 0.0
    for step in single:
        result, took = timed(**step)
        good(result)
        separate += took
    result, together = timed(action='steps', steps=plan('一串'))
    good(result, done=6, left=0)
    assert [row['value'] for row in result['results'][:5]] == [f'一串{index}' for index in range(5)], result
    assert find(result['last'], '栏五', 'textbox')['value'] == '一串4', result['last']
    print(f'TIME 填 5 个框再读取：逐步 {len(single)} 次调用 {separate:.2f}s，steps 1 次调用 {together:.2f}s', flush=True)
    page = read(call)
    first, link = find(page, '栏一', 'textbox')['ref'], find(page, '离开本页', 'link')['ref']
    result = call('steps', steps=[dict(action='fill', ref=first, text='甲'), dict(action='click', ref='000000:1'),
                                  dict(action='fill', ref=first, text='不该写')])
    bad(result, '第 2 步')
    assert (result['done'], result['left']) == (1, 1), result
    page = read(call)
    first, link = find(page, '栏一', 'textbox')['ref'], find(page, '离开本页', 'link')['ref']
    assert find(page, '栏一', 'textbox')['value'] == '甲', page
    result = call('steps', steps=[dict(action='click', ref=link), dict(action='fill', ref=first, text='不该写')])
    bad(result, '页面已跳转')
    assert (result['done'], result['left']) == (1, 1) and result['last']['navigated'], result
    print('PASS 连做：顺序执行、最后一步给完整结果、遇错即停、跳转就停', flush=True)


def check_consent(bench, call, base):
    """停用后说清什么时候怎么停的；就地「允许」只认真人点击。"""
    good(call('navigate', url=base + 'more'))
    stopped = lambda words: bad(call('snapshot'), words)['error']

    def asking():
        state = bench.tell('state')
        return state['consent']

    bench.tell('takeover')
    assert asking() == '', '会话 AI 没再来过就不提示'
    error = stopped('右上角')
    assert re.search(r'用户 \d\d:\d\d 点了右上角', error) and '「允许」' in error, error
    assert re.fullmatch(r'会话 AI 想继续操作网页，你 \d\d:\d\d 收回了控制\|允许\|不用', asking()), asking()
    if keep := os.environ.get('TOWER_SHOTS'):  # 给人看的截图
        for appearance, name in ((1, 'dark'), (0, 'light')):
            bench.tell('system', value=appearance)
            bench.tell('film', path=str(Path(keep) / f'consent-{name}'))
    bench.tell('allow')
    assert asking() == '' and bench.tell('state')['button'] != '允许 AI', bench.tell('state')
    read(call)
    bench.tell('stop')  # 用户点网页上的「收回控制」
    assert re.search(r'用户 \d\d:\d\d 点了网页上的「收回控制」', stopped('网页上的')), '原因不对'
    assert asking().endswith('|允许|不用'), asking()
    # 网页脚本、主网页的脚本都碰不到卡片用的通道。
    probe = 'typeof window.webkit?.messageHandlers?.towerActivity'
    assert bench.tell('forge', text=probe)['value'] == 'undefined', '网页脚本能碰到卡片通道'
    bench.tell('chat', text='deny')
    assert until(lambda: asking() == ''), asking()
    bad(call('release'), '已停用')  # 归还不是想继续，不再问
    assert asking() == '', asking()
    stopped('网页上的')  # 不用：保持停用；会话 AI 再来，提示重新出现
    assert asking().endswith('|允许|不用'), asking()
    bench.tell('deny')
    assert asking() == '' and bench.tell('state')['button'] == '允许 AI', bench.tell('state')
    bad(call('tabs'), '已停用')
    bench.tell('chat', text='allow')
    assert until(lambda: asking() == ''), asking()
    read(call)
    print('PASS 停用说明与允许：时间和方式、网页上方与聊天卡片的允许和不用、脚本碰不到', flush=True)
