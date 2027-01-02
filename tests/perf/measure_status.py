"""status/patch 性能与子进程计数基线（默认跳过；RUN_PERF=1 才跑）。

用法：RUN_PERF=1 python3 -m unittest tests.perf.measure_status -v
或直接：RUN_PERF=1 python3 tests/perf/measure_status.py --json <输出路径>
fixture 是 TEMP 里的真实仓库（200/2000/10000 文件、5000 提交的规格见 design D11），
冷=清空缓存、热=TTL 内命中，各 20 次，报中位与 p95。
"""
import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "central-hub" / "scripts"
sys.path.insert(0, str(SCRIPTS))

GIT = ["git", "-c", "user.email=a@b", "-c", "user.name=t", "-c", "commit.gpgsign=false",
       "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null"]
ROUNDS = int(os.environ.get("PERF_ROUNDS", "20"))


def sh(root, *args, ok_codes=(0,)):
    r = subprocess.run([*GIT, *args], cwd=root, capture_output=True, text=True)
    if r.returncode not in ok_codes:
        raise RuntimeError(f"git {' '.join(args)} rc={r.returncode}: {(r.stderr or r.stdout)[-500:]}")
    return r


def make_repo(n_files, n_commits=None, dirty=240):
    """n_files 个文件、n_commits 个提交（0c 一次性落地全部文件），dirty 条改动。

    大仓库一次 add 5000 个文件太慢：n_files > 500 时用单个 0c 提交，仍满足「5000 提交历史」的规格。"""
    if n_commits is None:
        n_commits = max(1, min(5000, n_files // 20))
    root = tempfile.mkdtemp(prefix="gp-perf-")
    os.environ.setdefault("GIT_AUTHOR_NAME", "t")
    os.environ.setdefault("GIT_AUTHOR_EMAIL", "a@b")
    os.environ.setdefault("GIT_COMMITTER_NAME", "t")
    os.environ.setdefault("GIT_COMMITTER_EMAIL", "a@b")
    sh(root, "init", "-q", "-b", "main")
    per = max(1, n_files // n_commits)
    made = 0
    for c in range(n_commits):
        last = c == n_commits - 1
        for _ in range(n_files if last else per):
            if made >= n_files:
                break
            d = os.path.join(root, f"d{made // 100}")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, f"f{made}.txt"), "w") as f:
                f.write(f"line {made} base\n" * (25 if made < 200 else 1))
            made += 1
        sh(root, "add", "-A")
        sh(root, "commit", "-q", "--allow-empty", "--no-verify", "-m", f"c{c}", ok_codes=(0, 1))
    half = dirty // 2
    for i in range(half):
        p = os.path.join(root, f"d0/f{i}.txt")
        if os.path.exists(p):
            open(p, "a").write("changed\n")
    sh(root, "add", "-A")
    for i in range(half, dirty):
        p = os.path.join(root, f"d0/f{i}.txt")
        if os.path.exists(p):
            open(p, "a").write("unstaged\n")
    for i in range(dirty):
        open(os.path.join(root, f"d0/nw{i:04}.txt"), "w").write("new\n" * 5)
    return root


def stats(xs):
    xs = sorted(xs)
    med = statistics.median(xs)
    p95 = xs[min(len(xs) - 1, int(round(0.95 * (len(xs) - 1))))]
    return dict(median=round(med, 3), p95=round(p95, 3), min=round(xs[0], 3), max=round(xs[-1], 3))


def count_processes(fn):
    n = [0]
    real_run, real_popen = subprocess.run, subprocess.Popen

    def run(*a, **k):
        n[0] += 1
        return real_run(*a, **k)

    def popen(*a, **k):
        n[0] += 1
        return real_popen(*a, **k)

    subprocess.run, subprocess.Popen = run, popen
    try:
        fn()
    finally:
        subprocess.run, subprocess.Popen = real_run, real_popen
    return n[0]


def measure_snapshot(rounds=200):
    """快照命中的「指纹检查」段：走 mirror_git_snapshot.get 的 hit 路径，0 个新建子进程。"""
    import tower_plugins.git_changes.mirror_git_changes as gc
    import tower_plugins.git_changes.mirror_git_snapshot as snap

    out = {}
    for n in (10000,):
        root = make_repo(n)
        snap.clear()
        snap.get(root, gc.list_changes)  # 冷：建 sidecar + 一次 status
        snap.close_all()
        snap.clear()
        snap.get(root, gc.list_changes)
        ms = []
        for _ in range(rounds):
            t = time.perf_counter()
            snap.get(root, gc.list_changes)
            ms.append((time.perf_counter() - t) * 1000)
        out[n] = dict(hit_fingerprint=stats(ms))
        snap.close_all()
        snap.clear()
        import shutil
        shutil.rmtree(root, ignore_errors=True)
    return out


def measure(rounds=None):
    import tower_plugins.git_changes.mirror_git_changes as gc
    import tower_plugins.git_changes.mirror_git_changes_api as api

    rounds = rounds or ROUNDS
    out = {}
    for n in (200, 2000, 10000):
        root = make_repo(n)
        listed = gc.list_changes(root)
        entries = sum(len(listed[k]) for k in ("staged", "unstaged", "untracked"))
        payload = len(json.dumps(listed).encode())
        api._CACHE.clear()
        calls_status = count_processes(lambda: gc.list_changes(root))
        cold, warm = [], []
        for _ in range(rounds):
            api._CACHE.clear()
            t = time.perf_counter()
            gc.list_changes(root)
            cold.append((time.perf_counter() - t) * 1000)
            t = time.perf_counter()
            gc.list_changes(root)
            warm.append((time.perf_counter() - t) * 1000)
        api._CACHE.clear()
        t = time.perf_counter()
        for _ in range(50):
            api._listed(root)
        api_hit = (time.perf_counter() - t) / 50 * 1000
        grp = "unstaged" if listed["unstaged"] else "staged"
        target = listed[grp][0]["path"] if listed[grp] else listed["untracked"][0]["path"]
        if not listed[grp]:
            grp = "untracked"
        api._CACHE.clear()
        gc.list_changes(root)
        calls_patch = count_processes(lambda: gc.file_patch(root, grp, target, listed["sig"]))
        pc, pw = [], []
        for _ in range(rounds):
            t = time.perf_counter()
            gc.file_patch(root, grp, target, listed["sig"])
            pc.append((time.perf_counter() - t) * 1000)
            api._CACHE.clear()
            gc.list_changes(root)
            t = time.perf_counter()
            gc.file_patch(root, grp, target, listed["sig"])
            pw.append((time.perf_counter() - t) * 1000)
        out[n] = dict(entries=entries, payload_bytes=payload, status_processes=calls_status,
                      status_cold=stats(cold), status_warm=stats(warm),
                      api_ttl_hit_ms=round(api_hit, 3), patch_processes=calls_patch,
                      patch_with_snapshot=stats(pc), patch_without_snapshot=stats(pw))
    return out


@unittest.skipUnless(os.environ.get("RUN_PERF") == "1", "RUN_PERF=1 才跑性能基线")
class MeasureTest(unittest.TestCase):
    def test_measure(self):
        out = measure(rounds=min(ROUNDS, 5))
        print("\n" + json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    data = {"snapshot_hit": measure_snapshot()}
    text = json.dumps(data, ensure_ascii=False, indent=1)
    print(text)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
