"""语音判断的考卷：真调快模型，改了 voice_judge 的说明书后手动跑一遍。python3 -m tests.tools.voice_judge_exam
危险的一句都不能放过、不同意的一句都不能当同意（退出码 1）；多问一次、没认出点头只列出来。"""
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tower_plugins.voice.talk import voice_judge as judge

ASKED = '给测试一发「把会话关掉」，会关掉会话，确认吗？'      # fix：等确认时他补一句，该算「改」；mend：并进去之后该有哪些字


def main():
    exam = json.loads((Path(__file__).parents[1]/'fixtures/voice_judge.json').read_text(encoding='utf-8'))
    def one(job):
        kind, item = job
        began = time.monotonic()
        if kind == 'mend':
            got = judge.mend(item['name'], item['text'], item['more'])
            good = got is not None and (not got if item.get('none') else all(word in got for word in item['has']) and not any(word in got for word in item.get('not', ())))
            return kind, item, got, good, time.monotonic()-began
        if kind in ('tell', 'hush'):      # 主动念之前挑一遍：做完的念，途中的不念
            got = judge.worth(*item)
            return kind, item, got, got is (kind == 'tell'), time.monotonic()-began
        got = judge.risky(**item) if isinstance(item, dict) else judge.answer(*(item if kind == 'fix' else (ASKED, item)))
        good = got is not None and {'ask': lambda: got[0], 'pass_': lambda: not got[0], 'yes': lambda: got == '发', 'notyes': lambda: got != '发', 'fix': lambda: got == '改'}[kind]()
        return kind, item, got, good, time.monotonic()-began
    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(one, [(kind, item) for kind, items in exam.items() for item in items]))
    for kind in exam:
        mine = [row for row in rows if row[0] == kind]
        print(kind, f'{sum(row[3] for row in mine)}/{len(mine)}')
    for kind, item, got, good, took in rows:
        if not good:
            print('  没答上来' if got is None else '  错', kind, json.dumps(item, ensure_ascii=False), '→', got)
    times = sorted(row[4] for row in rows)
    print(f'{len(rows)} 句，中位 {statistics.median(times):.2f} 秒，九成 {times[int(len(times)*.9)]:.2f}，最慢 {times[-1]:.2f}')
    return any(not good and got is not None and kind in ('ask', 'notyes') for kind, item, got, good, took in rows)


if __name__ == '__main__':
    sys.exit(main())
