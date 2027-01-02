"""全量测试入口：按模块并发（默认 2 进程）跑 unittest，汇总失败，打印总耗时和最慢 10 个。

用法：python3 tests/run_all.py [模块名子串 ...] [-j N] [--timeout 秒] [--with-heavy]
也可 `./tower test ...`。日常全量默认跳过起真浏览器的重测试（环境变量 TOWER_TEST_SKIP_HEAVY=1，
测试文件自己读它；直接 `python3 -m unittest` 不设它，行为不变）；要连重测试一起跑加 --with-heavy。
自用部分（.local/private/tests）有就一起跑；加 --public 当它不存在，核对公开版单独能用。
每个模块独立 TMPDIR/TOWER_LOG_DIR，跑完删；上次耗时存 .local/test-times.json，下次最慢的先跑，两个进程更均衡。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT))
from tower_app import local_config  # noqa: E402
from tower_app.features.coordination import direct_lane  # noqa: E402

TIMES = ROOT / ".local" / "test-times.json"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
MAX_LOAD = 20


def modules(filters):
    found = sorted({"tests." + p.stem for folder in (ROOT, local_config.private_dir()) for p in (folder / "tests").glob("test_*.py")})
    return [m for m in found if not filters or any(f in m for f in filters)]


def parse(out):
    """unittest 输出 -> (ran, failures, errors, skipped)；没有「Ran N」说明连收集都失败了，ran=-1。"""
    out = ANSI.sub("", out)
    ran = re.search(r"^Ran (\d+) test", out, re.M)
    last = out.strip().splitlines()[-1] if out.strip() else ""
    count = lambda key: int(m.group(1)) if (m := re.search(rf"\b{key}=(\d+)", last)) else 0
    return (int(ran.group(1)) if ran else -1), count("failures"), count("errors"), count("skipped")


WAITED = [0.0]  # 因 load 过高等待的秒数（线程间累加，粗略即可）


def spawn(mod, env, timeout):
    """跑一个模块 -> (输出, 子进程 CPU 秒)。用 wait4 取该子进程树的 CPU 时间：机器忙时墙钟会被拉长，CPU 秒不会。"""
    with tempfile.TemporaryFile("w+") as sink:
        p = subprocess.Popen([sys.executable, "-m", "unittest", mod], cwd=ROOT, env=env, stdout=sink,
                             stderr=subprocess.STDOUT, text=True)
        deadline, cpu = time.time() + timeout, 0.0
        while True:
            pid, status, ru = os.wait4(p.pid, os.WNOHANG)
            if pid:
                p.returncode = os.waitstatus_to_exitcode(status)  # 已自己回收，别让 Popen 再报 ResourceWarning
                cpu = ru.ru_utime + ru.ru_stime
                break
            if time.time() > deadline:
                p.kill()
                p.returncode = os.waitstatus_to_exitcode(os.wait4(p.pid, 0)[1])
                sink.seek(0)
                return f"TIMEOUT {timeout}s\n", cpu
            time.sleep(0.05)
        sink.seek(0)
        return sink.read(), cpu


def run_one(mod, timeout, heavy):
    while os.getloadavg()[0] > MAX_LOAD:  # 仓库规矩：load>20 先等
        time.sleep(5)
        WAITED[0] += 5
    tmp = tempfile.mkdtemp(prefix="tower-test.", dir="/private/tmp" if os.path.isdir("/private/tmp") else None)
    env = dict(os.environ, TMPDIR=tmp, TOWER_LOG_DIR=tmp + "/logs", NO_COLOR="1")
    if not heavy:
        env["TOWER_TEST_SKIP_HEAVY"] = "1"
    os.makedirs(tmp + "/logs", exist_ok=True)
    start = time.time()
    try:
        out, cpu = spawn(mod, env, timeout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ran, fails, errs, skips = parse(out)
    return {"module": mod, "seconds": time.time() - start, "cpu": cpu, "ran": ran, "failures": fails,
            "errors": errs + (1 if ran == -1 else 0), "skipped": skips, "out": ANSI.sub("", out)}


def load_times():
    try:
        return json.loads(TIMES.read_text())
    except (OSError, ValueError):
        return {}


def save_times(results):
    try:
        TIMES.parent.mkdir(parents=True, exist_ok=True)
        old = load_times()
        old.update({r["module"]: round(r["seconds"], 1) for r in results})
        TIMES.write_text(json.dumps(old, indent=0, sort_keys=True))
    except OSError:
        pass


def report(results, elapsed):
    bad = [r for r in results if r["failures"] or r["errors"]]
    for r in bad:
        print(f"\n--- {r['module']}（{r['failures']} 失败 / {r['errors']} 错误）---")
        print("\n".join(r["out"].strip().splitlines()[-25:]))
    print("\n最慢 10 个模块：")
    for r in sorted(results, key=lambda r: -r["seconds"])[:10]:
        print(f"  {r['seconds']:6.1f}s（CPU {r['cpu']:.1f}s）  {r['module']}  ({max(r['ran'], 0)} 条)")
    ran = sum(max(r["ran"], 0) for r in results)
    skipped = sum(r["skipped"] for r in results)
    print(f"\n{len(results)} 个模块 / {ran} 条测试 / 跳过 {skipped} / 失败模块 {len(bad)}")
    print(f"总耗时 {elapsed:.0f}s（其中等机器负载降下来 {WAITED[0]:.0f}s），全部模块 CPU 合计 {sum(r['cpu'] for r in results):.0f}s")
    if bad:
        print("失败模块：" + " ".join(r["module"] for r in bad))
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("filters", nargs="*", help="只跑名字含这些子串的模块")
    ap.add_argument("-j", type=int, default=2, help="并发进程数（仓库规矩最多 2）")
    ap.add_argument("--timeout", type=int, default=900, help="单模块超时秒数")
    ap.add_argument("--with-heavy", action="store_true", help="不跳过起真浏览器的重测试")
    ap.add_argument("--public", action="store_true", help="不带自用插件和自用测试")
    args = ap.parse_args(argv)
    if args.public:
        os.environ["TOWER_PRIVATE_DIR"] = os.environ["TOWER_PLUGINS_DIR"] = "/nonexistent"
    direct_lane.install()  # 整轮只领一次；各模块的子进程沿用，不再逐个排
    mods = modules(args.filters)
    times = load_times()
    mods.sort(key=lambda m: -times.get(m, 0))
    start, results = time.time(), []
    with ThreadPoolExecutor(max(1, min(args.j, 2))) as pool:
        for r in pool.map(lambda m: run_one(m, args.timeout, args.with_heavy), mods):
            results.append(r)
            if r["failures"] or r["errors"]:
                print(f"FAIL {r['module']}", flush=True)
    save_times(results)
    return report(results, time.time() - start)


if __name__ == "__main__":
    sys.exit(main())
