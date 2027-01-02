"""拿真话考语音规则：改了 voice/rules/ 就跑一遍，看新的听懂了没、别的改坏了没。会真问模型，约一分钟，不在平常的测试里跑。

用法：python3 tests/tools/voice_exam.py [只考带这几个字的]
考题在 tests/fixtures/voice_exam.jsonl，一行一句：say 他说的，want 该怎么办（写法照规则文档，看会话写编号，带话写哪位总管或管家；几种都行就写几种），before 前几句，seeing 他正看着哪，files 刚找到的文件。
带 window、names 的考挑按钮（rules/press.md）：names 是窗口里有的，want 写「按钮 问/不问」，挑框只写框名，都不是写「没有」。
"""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT/'skills/central-hub/scripts')]
from tower_plugins.voice.talk.mac import press, screen  # noqa: E402
from tower_plugins.voice.talk import voice_aim as aim, voice_judge as judge, voice_names as names, voice_pages as pages  # noqa: E402

MINE = dict(B='语音助手', C='abc-论文', D='语音前台控制电脑', E='Tower 整体界面完善', F='理财页总金额加密码', G='手机灵动岛优化', H='论文完善', I='微信小程序开发',
            L='会话页面外观完善', A='语音球体外观优化', M='接单分析', P='Tower 公网中继服务', O='语音助手声音训练', Z='个人总管')
WORK = {'1': '卯方示 · 现舱表同步与阳明', '2': '乙方 · 问题单修复', '3': '货代规则修复', '4': '工作总管'}
ROWS = [dict(id=number, title=f'#{number} {title}', personal=mine) for mine, some in ((True, MINE), (False, WORK)) for number, title in some.items()]
APPS = (['Ghostty', 'Clash Verge', 'UU远程', 'Tailscale', '微信', 'QQ', 'Claude', 'Visual Studio Code', '访达', '飞书', 'Google Chrome', 'Tower', '哔哩哔哩'],
        ['WPS Office', '系统设置', '日历', '邮件', '备忘录', 'QQ音乐', '企业微信', '腾讯会议', 'Microsoft Edge', 'Telegram', '钉钉', '网易云音乐', 'Codex', '预览', '照片', 'App Store'])
PAGES = [f'{called.split("、")[0]}：{what}' for _, called, what in pages.LINE.findall(judge.rule('pages'))]
KINDS = {do: name for name, do in aim.KINDS.items()}


def answer(case):
    began = time.monotonic()
    if 'names' in case:
        got = press._pick(screen.Window(0, 0, case['window']), '他要'+case['say'], case['names'])
        said = '没答上来' if not got else '没有' if got[0] is None else case['names'][got[0]]+('' if case['say'].startswith('填') else ' 问' if got[1] else ' 不问')
        return said, '', time.monotonic()-began
    got = aim.aim(case['say'], ROWS, case.get('before', ()), PAGES, APPS, case.get('seeing', ''), case.get('files', ()))
    if got is None:
        return '没答上来', '', time.monotonic()-began
    helper = got['do'] == 'send' and names.spoken(got['row']['title']) == aim.HUBS[0] and judge.helper(got['text'])
    where = helper or names.spoken(got['row']['title']) if got['do'] == 'send' else got['row']['id'] if 'row' in got else got.get('page') or got.get('text') or ''
    if got['do'] == 'output':
        where = '静音' if got['muted'] else '取消静音'
    return ' '.join(filter(None, [KINDS[got['do']], where, '电脑上' if got.get('far') else ''])), got.get('text', '') if 'row' in got else '', time.monotonic()-began


def same(got, want):
    plain = lambda text: re.sub(r'\s', '', text).casefold()
    return any(plain(got) == plain(one) for one in (want if isinstance(want, list) else [want]))


def main(only=''):
    cases = [json.loads(line) for line in (ROOT/'tests/fixtures/voice_exam.jsonl').read_text(encoding='utf-8').splitlines() if only in line]
    with ThreadPoolExecutor(5) as pool:          # 再多就被限流，考出来的是没答上来
        got = list(pool.map(answer, cases))
    wrong = [(case, said, words) for case, (said, words, _) in zip(cases, got) if not same(said, case['want'])]
    for case, said, words in wrong:
        print(f'✗ {case["say"]}\n    该是 {case["want"]}\n    答成 {said} {words}')
    took = sorted(second for *_, second in got)
    print(f'{len(cases)} 句，对 {len(cases)-len(wrong)}；一句中位 {took[len(took)//2]:.1f} 秒，九成在 {took[int(len(took)*.9)]:.1f} 秒内')
    return len(wrong)


if __name__ == '__main__':
    sys.exit(min(main(*sys.argv[1:2]), 1))
