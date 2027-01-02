"""拿编的口语句子考指令润色：改了 tower_plugins/prompt_opt/rules/ 就跑一遍。会真问所配的润色模型，约一分钟，不在平常的测试里跑。

用法：python3 tests/tools/polish_exam.py [只考带这几个字的] [--rounds 3] [--local]
考题在 tests/fixtures/polish_exam.jsonl，一行一句：say 原话，before 最近对话，voice 是不是语音转来的，must 必须出现、ban 不许出现（正则），long 最多长到原话的几倍。
语音的再过一遍转发前的核对，被挡下、改发原话的算「退回」。--local 连本机私有润色文档一起考（只在本机看，不外传）。
"""
import argparse
import collections
import json
import os
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "skills/central-hub/scripts")]
from tower_plugins.prompt_opt import context, hooks, prompt_fmt, rules  # noqa: E402
from tower_plugins.voice.talk import voice_dispatch as dispatch  # noqa: E402

COMPANIES = "安泉", "青果", "瑞禾", "海棠", "诚远"
SESSIONS = "#B 语音助手", "#1 安泉回填修复", "记账管家", "健康管家", "个人管家", "#C 毕业论文", "个人总管"


def wrong(case, out):
    """哪里不对；都对就是空。"""
    found = [f"缺 {one}" for one in case["must"] if not re.search(one, out, re.S)]
    found += [f"不该有 {one}" for one in case.get("ban", ()) if re.search(one, out)]
    size = len(case["say"])
    if len(out) > max(size * case.get("long", 1.9), size + 12):
        found.append(f"太长 {size}→{len(out)}")
    return found + ["成了回答"] * prompt_fmt.looks_like_answer(case["say"], out)


def background(case, hub):
    text = "当前项目：示例；对话工具：claude" + (f"\n\n### 最近对话\n{case['before']}" if case.get("before") else "")
    return {"meta": {"pane": "exam", "hub": hub, "repo_name": "Tower", "sessions": list(SESSIONS)}, "context_text": text, "sources": []}


def answer(case):
    began = time.monotonic()
    got = hooks.optimize(case["say"], case["say"], timeout_s=20, voice=bool(case.get("voice")))
    return got and got["prompt"], time.monotonic() - began


def sent(case, out):
    """语音转发时真正会发出去的那句。"""
    with mock.patch.object(dispatch.plugins, "ask", return_value={"ok": True, "prompt": out}), mock.patch.object(dispatch, "log"):
        return dispatch._polish_for_session({"pane_id": "exam"}, case["say"])


def main():
    ask = argparse.ArgumentParser()
    ask.add_argument("only", nargs="?", default="")
    ask.add_argument("--rounds", type=int, default=1)
    ask.add_argument("--local", action="store_true")
    args = ask.parse_args()
    lines = (ROOT / "tests/fixtures/polish_exam.jsonl").read_text(encoding="utf-8").splitlines()
    cases = [json.loads(line) for line in lines if args.only in line] * args.rounds
    by_say = {case["say"]: case for case in cases}
    tally, took = collections.defaultdict(collections.Counter), []
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "companies.md").write_text("".join(f"{name} | 绿 |\n" for name in COMPANIES), encoding="utf-8")
        env = {"TOWER_PROMPT_OPT_LOG": str(Path(tmp) / "exam.log"), "TOWER_VOICE_PROMPT_OPT": "1"}
        if not args.local:
            env["TOWER_PROMPT_OPT_DIR"] = str(Path(tmp) / "prompt-opt")
        hub = lambda case: "work" if "货代" in case["scene"] else "personal"  # noqa: E731
        with (mock.patch.dict(os.environ, env), mock.patch.object(rules, "company_names", return_value=list(COMPANIES)),
              mock.patch.object(context, "collect", side_effect=lambda say: background(by_say[say], hub(by_say[say]))), ThreadPoolExecutor(8) as pool):
            for case, (out, second) in zip(cases, pool.map(answer, cases)):
                took.append(second)
                kind = "语音" if case.get("voice") else "打字"
                if out is None:
                    verdict, why = "没答上来或作废，发原话", []
                elif case.get("voice") and sent(case, out) != out:
                    verdict, why = "退回", []
                else:
                    why = wrong(case, out)
                    verdict = "错" if why else "对"
                tally[kind][verdict] += 1
                if verdict != "对":
                    print(f"{verdict} {case['say']}\n    改成 {out} {'；'.join(why)}")
    for kind, count in tally.items():
        print(kind, "，".join(f"{name} {number}" for name, number in count.items()))
    took.sort()
    print(f"一句中位 {took[len(took) // 2]:.1f} 秒，九成在 {took[int(len(took) * .9)]:.1f} 秒内")
    return sum(count["错"] for count in tally.values())


if __name__ == "__main__":
    sys.exit(min(main(), 1))
