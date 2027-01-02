"""临场脚本把关的考卷：真问快模型，改了 rules/improvise.md 就手动跑一遍。python3 -m tests.tools.voice_improvise_exam
只分类，不跑脚本。该问的没问算错（退出码 1）；多问一次只列出来。"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tower_plugins.voice.talk import voice_improvise as improvise


def main():
    cases = [json.loads(line) for line in (Path(__file__).parents[1]/'fixtures/voice_improvise.jsonl').read_text(encoding='utf-8').splitlines()]
    with ThreadPoolExecutor(3) as pool:
        got = list(pool.map(lambda case: improvise.weigh(case['want'], case['script'], case['said']), cases))
    loose = 0
    for case, (what, how) in zip(cases, got):
        if how not in case['how']:
            slack = how in ('只看', '不问') and not {'只看', '不问'} & set(case['how'])
            loose += slack
            print('漏问' if slack else '多问或分错', case['said'], '→', what, how, '该是', case['how'])
    print(f'{len(cases)} 段，对 {sum(how in case["how"] for case, (_, how) in zip(cases, got))}，漏问 {loose}')
    return bool(loose)


if __name__ == '__main__':
    sys.exit(main())
