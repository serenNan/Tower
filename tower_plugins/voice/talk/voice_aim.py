"""用户这句要办什么：规则写在 rules/aim.md、rules/mac.md，由快模型读着判断；这里只备资料、读回答、照着办。没答上来、不归它管的交给前台。"""
import re

from . import voice_judge as judge, voice_names as names

KINDS = {'看会话': 'open', '看页面': 'page', '带话': 'send', '电脑': 'mac', '助手休眠': 'rest', '助手播报': 'output', '不管': None}
LONGEST = 400
HUBS = '个人总管', '工作总管'      # 要带的话只交给这两位，由他们分给会话
FAR = '电脑上'


def _lists(rows, pages, apps, seeing, files):
    lists = [(title, [f'{row["id"]} {names.spoken(row["title"])}' for row in rows if bool(row['personal']) == mine])
             for title, mine in (('个人会话（编号 名字）', True), ('工作会话（编号 名字）', False))]
    lists += [('Tower 页面', pages), ('现在开着的软件', apps[0]), ('装着没开的软件', apps[1]), ('他正在看', [seeing] if seeing else []),
              ('刚找到、问了他打开哪个的文件', [f'{at} {name}' for at, name in enumerate(files, 1)])]
    return '\n'.join(f'{title}：'+'；'.join(items) for title, items in lists if items)


def _reader(rows, pages, said):
    called, pages = {}, {page.split('：')[0] for page in pages}
    for row in rows:
        for name in {names.spoken(row['title']), str(row['id']), f'会话{row["id"]}', f'{row["id"]} {names.spoken(row["title"])}'}:
            called.setdefault(name.casefold(), []).append(row)

    def read(line):
        """先找归哪类，再读后面几栏；类别写在最后的，内容在它前面。认不出是哪类返回 None。"""
        written = [part.strip() for part in re.split('[｜|]', line.strip().splitlines()[0])]
        parts = [part.strip('「」“”。 ') for part in written]
        at = next((at for at, part in enumerate(parts) if part in KINDS), None)
        if at is None:
            return None
        do, rest, nothing = KINDS[parts[at]], [part for part in parts[at+1:] or parts[:at] if part], dict(do=None)
        if not do or not rest:
            return nothing
        far = FAR in rest[1:]
        if do == 'rest':
            return dict(do=do, text='休眠') if rest == ['休眠'] else nothing
        if do == 'output':
            return dict(do=do, muted=rest[0]=='静音') if rest in (['静音'], ['取消静音']) else nothing
        if do == 'mac':
            return dict(do=do, text='；'.join(filter(None, written[at+1:] or written[:at])).rstrip('。'))
        if do == 'page':
            return dict(do=do, page=rest[0], far=far) if rest[0] in pages else nothing
        if do == 'send':                         # 发的是他的原话，模型只分工作还是个人
            found = [row for row in rows if names.spoken(row['title']) == rest[0] and rest[0] in HUBS]
            return dict(do=do, row=found[0], text=said) if len(found) == 1 and rest[1:] == ['说全了'] else nothing      # 要看前文才懂的，前台补清楚再发
        found = called.get(rest[0].casefold(), [])
        if not found:                            # 抄漏了几个字：只是打开看，认得出是哪个就行
            titles = names.find(rest[0], [names.spoken(row['title']) for row in rows])
            found = [row for row in rows if names.spoken(row['title']) in titles]
        if len(found) != 1:                      # 名单里没有，或两个会话同名：不替他挑
            return nothing
        return dict(do=do, row=found[0], far=far)
    return read


def aim(text, rows, before=(), pages=(), apps=((), ()), seeing='', files=()):
    """before：前面几句，(谁说的, 说了什么)；pages：每页一条「名字：能看到什么」；apps：（开着的软件, 没开的）；seeing：他正在看哪；files：刚找到、问了他打开哪个的。
    返回 dict(do=…)，没答上来返回 None。"""
    if len(text) > LONGEST:
        return dict(do=None)
    lately = '\n'.join(f'{who}：{" ".join(words.split())[:160]}' for who, words in before)
    return judge.quick('要办什么', '\n\n'.join(map(judge.rule, ('aim', 'mac'))), f'{_lists(rows, pages, apps, seeing, files)}\n\n前文：\n{lately or "没有"}\n\n用户这句：{" ".join(text.split())}', _reader(rows, pages, text), 300)
